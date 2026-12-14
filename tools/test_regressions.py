"""Regression tests for GhostWire's configuration, setup, updater and shutdown."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import random
import threading
import time
import unittest
import urllib.error
from contextlib import ExitStack, closing, nullcontext
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from config.lab import LabProfile
from config.manager import ConfigManager
from config.settings import Settings
from core import update_trust, updates, windows_tools
from core.controller import Controller
from core import install_files
from core.install_files import APP_EXE, HELPER_EXE, HELPER_RUNTIME, MANIFEST, RUNTIME_DIRS, UNINSTALL_EXE, installation_lock
from core.loopback import run_loopback
from core.models import Mode
from core.network import udp_table
from core.network.base import NetworkError
from core.network.null_module import NullNetworkModule
from core.network.packet_profile import PacketSizeProfile, PacketSizeSampler
from core.network.process_module import ProcessUdpNetworkModule
from core.traffic_lab import TrafficLab
from core.windows_shell import APP_USER_MODEL_ID
from core import uninstall
from installer import installer
from hotkeys.listener import HotkeyEngine


class TemporaryFiles(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()


class ConfigTests(TemporaryFiles):
    def test_valid_json_with_invalid_root_is_preserved(self):
        path = self.directory / "config.json"
        manager = ConfigManager(path)
        for value in ("[]", "false"):
            path.write_text(value, encoding="utf-8")
            manager.load()
            self.assertIsNotNone(manager.last_error)
        self.assertEqual({file.read_text() for file in self.directory.glob("*.broken")}, {"[]", "false"})
        self.assertTrue(Settings.from_dict({"auto_update": "ture"}).auto_update)

    def test_bad_encoding_recovers(self):
        path = self.directory / "config.json"
        path.write_bytes(b"\xff")
        manager = ConfigManager(path)
        self.assertEqual(manager.load().language, Settings().language)
        self.assertIsNotNone(manager.last_error)
        self.assertEqual(path.with_suffix(".json.broken").read_bytes(), b"\xff")

    def test_nonfinite_number_uses_default(self):
        path = self.directory / "config.json"
        path.write_text('{"theme":"light","auto_shutdown_seconds":1e999}', encoding="utf-8")
        loaded = ConfigManager(path).load()
        self.assertEqual(loaded.theme, "light")
        self.assertEqual(loaded.auto_shutdown_seconds, Settings().auto_shutdown_seconds)


class UpdateTests(TemporaryFiles):
    def setUp(self):
        super().setUp()
        self.body = b"fixture for download verification"
        self.info = updates.UpdateInfo(
            "1.5.4", "v1.5.4", "GhostWire-Setup-1.5.4.exe", "https://example.invalid",
            "sha256:" + hashlib.sha256(self.body).hexdigest(),
            len(self.body), "",
        )

    def download(self, info, body, content_length=None):
        response = io.BytesIO(body)
        response.headers = {}
        if content_length is not None:
            response.headers["Content-Length"] = str(content_length)
        with patch.object(updates, "_request", return_value=response):
            return updates.download_update(info, self.directory)

    def test_download_requires_digest_size_and_matching_body(self):
        for info, body, header in (
            (replace(self.info, digest=""), self.body, None),
            (replace(self.info, size=0), self.body, None),
            (self.info, self.body[:-1], None),
            (self.info, self.body + b"extra", None),
            (self.info, self.body, self.info.size + 1),
            (self.info, b"\x00" * self.info.size, None),
        ):
            with self.subTest(info=info, body=body, header=header):
                with self.assertRaises(updates.UpdateError):
                    self.download(info, body, header)
                self.assertEqual(list(self.directory.iterdir()), [])
        path = self.download(self.info, self.body, self.info.size)
        self.assertEqual(path.read_bytes(), self.body)

    def test_wrong_version_and_prerelease_are_excluded(self):
        self.assertIsNone(updates.select_asset([{"name": "GhostWire-1.5.0.exe"}], "1.5.4"))
        self.assertFalse(updates.is_newer("v1.5.3-rc.1", "1.5.3"))

    def test_publisher_verification_fails_closed(self):
        with patch.object(update_trust, "run_powershell", return_value=""):
            with self.assertRaises(updates.UpdateError):
                update_trust.verify_publisher(Path("installed.exe"), Path("new.exe"))
        with patch.object(update_trust, "run_powershell", return_value="VERIFIED"):
            update_trust.verify_publisher(Path("installed.exe"), Path("new.exe"))

    def test_verified_installer_starts_only_after_size_hash_and_signature(self):
        source = self.directory / self.info.name
        source.write_bytes(self.body)
        executable = self.directory / 'installed' / APP_EXE
        kernel = Mock()
        kernel.CreateFileW.return_value = 41
        with patch.object(updates, 'update_dir', return_value=self.directory), patch.object(
            updates.sys, 'frozen', True, create=True
        ), patch.object(
            updates.sys, 'executable', str(executable)
        ), patch.object(updates.ctypes, 'WinDLL', return_value=kernel), patch.object(
            updates, 'run_as_admin'
        ) as launch, patch.object(updates, 'verify_publisher') as verify:
            with self.assertRaises(updates.UpdateError):
                updates.launch_installer(source, replace(self.info, size=1))
            verify.assert_not_called()
            verify.side_effect = updates.UpdateError('Invalid signature')
            with self.assertRaises(updates.UpdateError):
                updates.launch_installer(source, self.info)
            launch.assert_not_called()
            verify.side_effect = None
            updates.launch_installer(source, self.info)
            self.assertEqual(launch.call_args.args[0], source)
            arguments = launch.call_args.args[1]
            self.assertIn('--upgrade', arguments)
            self.assertIn(str(executable.parent), arguments)
            self.assertIn('--wait-pid', arguments)
            self.assertEqual(kernel.CloseHandle.call_count, 3)

    def test_vpn_rate_limit_uses_release_metadata_and_backs_off(self):
        api_error = urllib.error.HTTPError(updates.API_LATEST, 403, 'rate limit exceeded',
                                           {'Retry-After': '60'}, None)
        public_url = f'{updates.RELEASES}/tag/v1.5.4'
        queries = []

        def request(url, _timeout):
            queries.append(url)
            if url == updates.API_LATEST:
                raise api_error
            if url.endswith('/latest'):
                response = io.BytesIO()
                response.geturl = lambda: public_url
                return response
            self.assertTrue(url.endswith('/v1.5.4/GhostWire-Update.json'))
            return io.BytesIO(json.dumps({
                'version': self.info.version, 'name': self.info.name, 'digest': self.info.digest,
                'size': self.info.size, 'notes': 'installer package',
            }).encode())

        with patch.object(updates, '_request', side_effect=request), patch.object(updates, '_retry_api_at', 0):
            info = updates.check_for_update('1.5.3')
            self.assertTrue(info.has_package)
            self.assertEqual(info.release_url, public_url)
            self.assertTrue(info.url.endswith('/v1.5.4/GhostWire-Setup-1.5.4.exe'))
            self.assertIsNone(updates.check_for_update('1.5.4'))
        self.assertEqual(queries.count(updates.API_LATEST), 1)

    def test_public_release_without_metadata_offers_manual_update(self):
        public = io.BytesIO()
        public.geturl = lambda: f'{updates.RELEASES}/tag/v1.5.4'
        missing = urllib.error.HTTPError('https://github.com', 404, 'missing metadata', {}, None)
        with patch.object(updates, '_request', side_effect=[public, missing]):
            info = updates._public_release('1.5.3', 1)
        self.assertEqual(info.version, '1.5.4')
        self.assertFalse(info.has_package)


class InstallerTests(TemporaryFiles):
    def setUp(self):
        super().setUp()
        self.payload = self.directory / "payload"
        self.payload.mkdir()
        (self.payload / APP_EXE).write_bytes(b"new")
        (self.payload / HELPER_EXE).write_bytes(b"new helper")
        for name in RUNTIME_DIRS:
            (self.payload / name).mkdir()
            (self.payload / name / "runtime.dll").write_bytes(b"old")
        for name in ("_socket.pyd", "base_library.zip"):
            (self.payload / HELPER_RUNTIME / name).touch()
        self.installation = self.directory / "installed"
        self.installation.mkdir()
        self.unrelated = self.installation / "user-file.txt"
        self.unrelated.write_bytes(b"keep")
        self.enterContext(patch.object(installer, "payload_dir", return_value=self.payload))
        self.enterContext(patch.object(installer, "desktop_dir", return_value=self.directory / "desktop"))
        self.enterContext(patch.object(installer, "start_menu_dir", return_value=self.directory / "start"))
        self.remove_task = self.enterContext(patch.object(installer, "remove_legacy_task"))
        self.enterContext(patch.object(uninstall, "remove_legacy_task"))
        self.enterContext(patch.object(uninstall, "remove_registration"))

    def install(self):
        installer.install(self.installation, desktop=False, start_menu=False, launch=False)

    def test_published_files_runtime_and_shortcuts_inherit_destination_permissions(self):
        def dacl(path):
            value = windows_tools.run_powershell(f"""
$acl = Get-Acl -LiteralPath {windows_tools.ps_literal(path)}
$acl.AreAccessRulesProtected
$acl.GetSecurityDescriptorSddlForm('Access')
""")
            protected, descriptor = value.splitlines()
            self.assertEqual(protected, "False", path)
            return descriptor.partition("(")[2]

        destinations = (self.installation, self.directory / "desktop", self.directory / "start")
        for folder in destinations:
            folder.mkdir(exist_ok=True)
            windows_tools.run_powershell(f"""
$folder = {windows_tools.ps_literal(folder)}
$acl = Get-Acl -LiteralPath $folder
$currentUser = [Security.Principal.WindowsIdentity]::GetCurrent().User
$rule = [Security.AccessControl.FileSystemAccessRule]::new(
    $currentUser, 'ReadAndExecute', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
$acl.AddAccessRule($rule)
Set-Acl -LiteralPath $folder -AclObject $acl
""")
        with patch.object(installer, "create_shortcut", side_effect=lambda path, _: path.write_bytes(b"shortcut")):
            installer.install(self.installation, desktop=True, start_menu=True, launch=False, registry=False)

        reference = self.installation / "ordinary"
        reference.write_bytes(b"reference")
        for name in (APP_EXE, HELPER_EXE, UNINSTALL_EXE, MANIFEST):
            self.assertEqual(dacl(self.installation / name), dacl(reference), name)

        ordinary_directory = self.installation / "ordinary-directory"
        ordinary_directory.mkdir()
        ordinary_runtime_file = ordinary_directory / "reference.dll"
        ordinary_runtime_file.touch()
        for name in RUNTIME_DIRS:
            runtime = self.installation / name
            self.assertEqual(dacl(runtime), dacl(ordinary_directory), name)
            self.assertEqual(dacl(runtime / "runtime.dll"), dacl(ordinary_runtime_file), name)

        for folder in destinations[1:]:
            ordinary_shortcut = folder / "ordinary.lnk"
            ordinary_shortcut.touch()
            self.assertEqual(dacl(folder / "GhostWire.lnk"), dacl(ordinary_shortcut), folder.name)

    def test_permission_failure_restores_the_original_file(self):
        target = self.installation / APP_EXE
        target.write_bytes(b"original")
        stage = self.directory / "stage"
        stage.mkdir()
        incoming = stage / APP_EXE
        incoming.write_bytes(b"new")

        with patch.object(installer, "inherit_destination_permissions", side_effect=OSError("ACL failure")):
            with ExitStack() as rollback, self.assertRaisesRegex(OSError, "ACL failure"):
                installer.replace_install_file(target, incoming, stage, rollback)
        self.assertEqual(target.read_bytes(), b"original")

    def test_setup_removes_previous_installation_without_a_cleanup_child(self):
        manifest = self.installation / MANIFEST
        installer.install(self.installation, desktop=False, start_menu=False, launch=False, registry=False)
        old = json.loads(manifest.read_text())
        old["version"] = "1.5.4"
        manifest.write_text(json.dumps(old))
        options = installer.parse_args(["--silent", "--remove", "--dir", str(self.installation)])
        with patch.object(installer, "is_admin", return_value=True), patch.object(
            install_files, "start_frozen_executable"
        ) as child:
            self.assertEqual(installer.silent_main(options), 0)
        child.assert_not_called()
        self.assertEqual(list(self.installation.iterdir()), [self.unrelated])

    def test_managed_reinstall_replaces_old_bundle_and_registers_launch(self):
        arguments = dict(desktop=False, start_menu=False, launch=False, registry=False)
        installer.install(self.installation, **arguments)
        destination = self.directory / "Program Files" / "GhostWire"
        with patch.object(installer, "managed_install_dir", return_value=destination), patch.object(
            installer, "pause_installed_launch", return_value=nullcontext()
        ), patch.object(installer, "prepare_managed_directory", side_effect=lambda path: path.mkdir(parents=True, exist_ok=True)), patch.object(
            installer, "secure_program_file_owners"
        ), patch.object(installer, "register_installed_launch", side_effect=OSError("task unavailable")) as register:
            with self.assertRaisesRegex(OSError, "task unavailable"):
                installer.install(self.installation, managed=True, **arguments)
            self.assertTrue((self.installation / APP_EXE).is_file())
            self.assertTrue((self.installation / RUNTIME_DIRS[0] / "runtime.dll").is_file())
            self.assertFalse((destination / MANIFEST).exists())

            register.side_effect = None
            installer.install(self.installation, managed=True, **arguments)
            self.assertEqual(register.call_args.args, (destination / APP_EXE,))

        manifest = install_files.read_install_manifest(destination)
        self.assertTrue(manifest["scheduled_launch"])
        self.assertNotIn("always_admin", manifest)
        self.assertEqual(list(self.installation.iterdir()), [self.unrelated])

    def test_incomplete_cleanup_bundle_is_rejected_before_launch(self):
        (self.payload / HELPER_RUNTIME / "_socket.pyd").unlink()
        with self.assertRaisesRegex(RuntimeError, "incomplete uninstaller runtime"):
            self.install()
        with patch.object(install_files, "start_frozen_executable") as launch:
            with self.assertRaisesRegex(OSError, "uninstaller runtime is incomplete"):
                install_files.launch_uninstall_cleanup(self.payload / HELPER_EXE, self.installation, True)
        launch.assert_not_called()

    def test_cleanup_child_has_a_complete_private_copy(self):
        with patch.object(install_files, "start_frozen_executable") as launch:
            install_files.launch_uninstall_cleanup(self.payload / HELPER_EXE, self.installation, True)
        arguments = launch.call_args.args[0]
        stage = Path(arguments[0]).parent
        self.assertEqual(stage.parent, self.installation.parent)
        self.assertTrue(install_files.helper_runtime_complete(stage / HELPER_RUNTIME))
        self.assertEqual(arguments[-1], "--silent")

    def test_bundled_runtime_is_installed_rolled_back_and_removed(self):
        with patch.object(installer, "write_uninstall_entry"):
            self.install()
        for name in RUNTIME_DIRS:
            (self.payload / name / "runtime.dll").write_bytes(b"new")
        with patch.object(installer, "write_uninstall_entry", side_effect=OSError("registry")):
            with self.assertRaises(OSError):
                self.install()
        for name in RUNTIME_DIRS:
            self.assertEqual((self.installation / name / "runtime.dll").read_bytes(), b"old")
        uninstall.remove_owned_files(self.installation)
        self.assertEqual(list(self.installation.iterdir()), [self.unrelated])

    def test_incomplete_payload_is_rejected(self):
        name = RUNTIME_DIRS[0]
        (self.payload / name / "runtime.dll").unlink()
        (self.payload / name).rmdir()
        with self.assertRaisesRegex(RuntimeError, "runtime folders"):
            self.install()
        self.assertEqual(list(self.installation.iterdir()), [self.unrelated])

    def test_denied_shortcut_is_reported_without_aborting_setup(self):
        with patch.object(installer, "write_uninstall_entry"), patch.object(
            installer, "create_shortcut", side_effect=PermissionError("desktop is read-only")
        ):
            warnings = installer.install(self.installation, desktop=True, start_menu=False, launch=False)
        self.assertEqual(len(warnings), 1)
        self.assertIn("desktop is read-only", warnings[0])
        self.assertTrue((self.installation / APP_EXE).is_file())
        self.assertTrue((self.installation / MANIFEST).is_file())

    def test_creates_and_rolls_back_new_uninstall_registry_entry(self):
        values = {}
        exists = False

        def open_key(*_args, **_kwargs):
            if not exists:
                raise FileNotFoundError
            return nullcontext()

        def create_key(*_args, **_kwargs):
            nonlocal exists
            exists = True
            return nullcontext()

        def read_value(_key, name):
            if name not in values:
                raise FileNotFoundError
            return values[name]

        def delete_key(*_args):
            nonlocal exists
            self.assertEqual(values, {})
            exists = False

        registry = installer.winreg
        with patch.multiple(registry, OpenKey=Mock(side_effect=open_key), CreateKeyEx=Mock(side_effect=create_key),
                            QueryValueEx=Mock(side_effect=read_value), DeleteKey=Mock(side_effect=delete_key),
                            SetValueEx=Mock(side_effect=lambda _, name, _reserved, kind, value:
                                            values.__setitem__(name, (value, kind))),
                            DeleteValue=Mock(side_effect=lambda _, name: values.pop(name))), ExitStack() as rollback:
            installer.write_uninstall_entry(self.installation, rollback)
            self.assertTrue(exists)
            self.assertEqual(Path(values["InstallLocation"][0]), self.installation)
            self.assertIn("uninstall.exe", values["UninstallString"][0])
        self.assertFalse(exists)

    def test_shortcut_uses_the_same_taskbar_identity_as_the_app(self):
        target = self.installation / APP_EXE
        target.write_bytes(b"fixture")
        link = self.directory / "GhostWire.lnk"
        installer.create_shortcut(link, target)
        identity = windows_tools.run_powershell(f"""
$shell = New-Object -ComObject Shell.Application
$folder = $shell.NameSpace({windows_tools.ps_literal(link.parent)})
$folder.ParseName({windows_tools.ps_literal(link.name)}).ExtendedProperty('System.AppUserModel.ID')
""")
        self.assertEqual(identity, APP_USER_MODEL_ID)

    def test_denied_registration_keeps_working_uninstall_executable(self):
        with patch.object(installer, "write_uninstall_entry", side_effect=PermissionError("registry blocked")):
            warnings = installer.install(self.installation, desktop=False, start_menu=False, launch=False)
        self.assertEqual(len(warnings), 1)
        self.assertIn("uninstall.exe", warnings[0])
        self.assertTrue((self.installation / APP_EXE).is_file())
        self.assertTrue((self.installation / UNINSTALL_EXE).is_file())

    def test_default_can_create_missing_parent(self):
        preferred = self.directory / "Programs" / "GhostWire"
        with patch.object(installer, "default_install_dir", return_value=preferred), patch.object(
            installer.winreg, "OpenKey", side_effect=FileNotFoundError
        ):
            self.assertEqual(installer.writable_install_default(), preferred)
        self.assertFalse(preferred.parent.exists())

    def test_invalid_args_do_not_fall_back_to_installing(self):
        for args in (["--silent", "--dir"], ["--silent", "--no-regist"]):
            with self.subTest(args=args), self.assertRaises(argparse.ArgumentError):
                installer.parse_args(args)

    def test_concurrent_setup_is_rejected(self):
        failures = []

        def try_install():
            try:
                self.install()
            except Exception as exc:
                failures.append(exc)

        with installation_lock():
            other = threading.Thread(target=try_install)
            other.start()
            other.join(timeout=3)
            self.assertFalse(other.is_alive())
        self.assertEqual(len(failures), 1)
        self.assertIsInstance(failures[0], RuntimeError)
        self.assertIn("is in progress", str(failures[0]))
        self.assertEqual(list(self.installation.iterdir()), [self.unrelated])

    def test_failed_runtime_removal_keeps_registration_for_retry(self):
        with patch.object(installer, "write_uninstall_entry"):
            self.install()
        with patch.object(uninstall.shutil, "rmtree", side_effect=PermissionError("runtime is locked")):
            with self.assertRaises(PermissionError):
                uninstall.remove_owned_files(self.installation)
        uninstall.remove_registration.assert_not_called()
        self.assertTrue((self.installation / UNINSTALL_EXE).is_file())
        uninstall.remove_owned_files(self.installation)
        self.assertEqual(list(self.installation.iterdir()), [self.unrelated])

    def test_existing_unowned_runtime_is_preserved(self):
        unowned = self.installation / RUNTIME_DIRS[0]
        unowned.mkdir()
        with self.assertRaises(ValueError):
            self.install()
        self.assertTrue(unowned.is_dir())
        self.assertFalse((self.installation / MANIFEST).exists())

    def test_uninstall_preserves_unrelated_files(self):
        with patch.object(installer, "write_uninstall_entry"):
            self.install()
        self.remove_task.assert_called_once_with(self.installation / APP_EXE, allow_elevation=True)
        manifest = json.loads((self.installation / MANIFEST).read_text())
        self.assertFalse(manifest["always_admin"])
        uninstall.remove_owned_files(self.installation)
        self.assertEqual(list(self.installation.iterdir()), [self.unrelated])
        self.assertEqual(self.unrelated.read_bytes(), b"keep")

    def test_denied_legacy_cleanup_leaves_existing_install_in_place(self):
        with patch.object(installer, "write_uninstall_entry"):
            self.install()
        app = self.installation / APP_EXE
        app.write_bytes(b"old")
        self.remove_task.side_effect = PermissionError("Administrator approval is required.")
        with patch.object(installer, "write_uninstall_entry"), self.assertRaises(PermissionError):
            self.install()
        with patch.object(uninstall, "remove_legacy_task", side_effect=self.remove_task.side_effect):
            with self.assertRaises(PermissionError):
                uninstall.remove_owned_files(self.installation)
        self.assertEqual(app.read_bytes(), b"old")
        self.assertTrue((self.installation / MANIFEST).is_file())

    def test_uninstall_refuses_a_directory_without_installation(self):
        same_name = self.installation / APP_EXE
        same_name.write_bytes(b"belongs to someone else")
        with self.assertRaises(ValueError):
            uninstall.remove_owned_files(self.installation)
        self.assertEqual(same_name.read_bytes(), b"belongs to someone else")

    def test_uninstall_locked_file_reports_failure_and_can_retry(self):
        with patch.object(installer, "write_uninstall_entry"):
            self.install()
        unlink = Path.unlink

        def reject_app_unlink(path, **kwargs):
            if path == self.installation / APP_EXE:
                raise PermissionError("locked")
            unlink(path, **kwargs)

        with patch.object(Path, "unlink", reject_app_unlink):
            with self.assertRaises(PermissionError):
                uninstall.remove_owned_files(self.installation)
        self.assertTrue((self.installation / UNINSTALL_EXE).is_file())
        uninstall.remove_owned_files(self.installation)
        self.assertTrue(self.unrelated.is_file())

    def test_upgrade_rolls_back_after_registry_failure(self):
        launchers = (APP_EXE, HELPER_EXE, UNINSTALL_EXE)
        for name in launchers:
            (self.installation / name).write_bytes(name.encode())
        legacy = b'{"version":"1.5.3","always_admin":true,"installed_at":"2026-01-01T10:00:00"}'
        (self.installation / MANIFEST).write_bytes(legacy)
        with patch.object(installer, "write_uninstall_entry", side_effect=OSError("registry")):
            with self.assertRaises(OSError):
                self.install()
        for name in launchers:
            self.assertEqual((self.installation / name).read_bytes(), name.encode())
        self.assertEqual((self.installation / MANIFEST).read_bytes(), legacy)
        self.assertEqual(self.unrelated.read_bytes(), b"keep")


class LegacyTaskTests(unittest.TestCase):
    def test_requests_elevation_only_after_access_denied(self):
        target = Path("C:/Program Files/GhostWire") / APP_EXE
        with patch.object(windows_tools, "run_powershell", side_effect=["NEEDS_ELEVATION", ""]) as run:
            windows_tools.remove_legacy_task(target)
        self.assertEqual(run.call_count, 2)
        self.assertIn(str(target), run.call_args_list[0].args[0])
        self.assertIn("Get-ScheduledTask -TaskName 'GhostWire'", run.call_args_list[0].args[0])
        self.assertIn("CmdletizationQuery_NotFound*,Get-ScheduledTask", run.call_args_list[0].args[0])
        self.assertIn("-Verb RunAs", run.call_args.args[0])

        with patch.object(windows_tools, "run_powershell", return_value="") as run:
            windows_tools.remove_legacy_task(target)
        run.assert_called_once()

    def test_silent_cleanup_does_not_request_elevation(self):
        with patch.object(windows_tools, "run_powershell", return_value="NEEDS_ELEVATION") as run:
            with self.assertRaises(PermissionError):
                windows_tools.remove_legacy_task(Path(APP_EXE), allow_elevation=False)
        run.assert_called_once()

    def test_powershell_error_uses_plain_text(self):
        with self.assertRaisesRegex(OSError, "GhostWire test failure") as error:
            windows_tools.run_powershell("throw 'GhostWire test failure'")
        self.assertNotIn("CLIXML", str(error.exception))

    def test_powershell_does_not_propagate_handled_native_exit_status(self):
        script = "& ([IO.Path]::Combine([Environment]::SystemDirectory, 'cmd.exe')) /d /c exit 1\nreturn"
        self.assertEqual(windows_tools.run_powershell(script), "")

    def test_path_with_ascii_and_unicode_quotes_round_trips(self):
        path = r"C:\Games\GhostWire's ‘test’ ‚folder‛"
        self.assertEqual(windows_tools.run_powershell(windows_tools.ps_literal(path)), path)


def udp_sample(size: int, *, inbound: bool = True, remote_port: int = 55000):
    return SimpleNamespace(
        payload=bytes(size), is_inbound=inbound,
        src_addr="192.0.2.1" if inbound else "192.0.2.2",
        dst_addr="192.0.2.2" if inbound else "192.0.2.1",
        src_port=remote_port if inbound else 9001,
        dst_port=9001 if inbound else remote_port,
    )


class PacketProfileTests(unittest.TestCase):
    def test_picks_the_regular_size_over_frequent_data(self):
        sampler = PacketSizeSampler(Mode.FREEZE)
        for index in range(80):
            sampler.observe(udp_sample(140), index * 0.05)
            sampler.observe(udp_sample(100, inbound=False), index * 0.05)
        for received_at in (0.25, 1.26, 2.24, 3.25):
            sampler.observe(udp_sample(32), received_at)
        sampler.observe(udp_sample(0), 3.95)
        result = sampler.result()
        self.assertEqual(result, PacketSizeProfile(85, 32, 4))

    def test_respects_direction_and_keeps_distinct_udp_flows_separate(self):
        sampler = PacketSizeSampler(Mode.TELEPORT)
        for index in range(4):
            sampler.observe(udp_sample(32), index)
            sampler.observe(udp_sample(48, inbound=False, remote_port=55000 + index), index)
        self.assertEqual(sampler.result(), PacketSizeProfile(8, 48, 8, fallback=True))

        for index in range(4):
            sampler.observe(udp_sample(48, inbound=False, remote_port=56000), index)
        for index in range(60):
            sampler.observe(udp_sample(120, inbound=False), index * 0.05)
        result = sampler.result()
        self.assertEqual(result, PacketSizeProfile(72, 48, 12))

    def test_keeps_the_regular_threshold_when_all_packets_would_pass(self):
        sampler = PacketSizeSampler(Mode.FREEZE)
        for index in range(4):
            sampler.observe(udp_sample(48), index)
        self.assertEqual(sampler.result(), PacketSizeProfile(4, 48, 4))

    def test_fallback_prefers_frequent_payloads_to_a_single_small_packet(self):
        sampler = PacketSizeSampler(Mode.FREEZE)
        sampler.observe(udp_sample(0), 0)
        sampler.observe(udp_sample(600), 0.1)
        self.assertEqual(sampler.result(), PacketSizeProfile(2))
        sampler.observe(udp_sample(16), 0.2)
        sampler.observe(udp_sample(128), 0.3)
        sampler.observe(udp_sample(128), 0.4)
        self.assertEqual(sampler.result(minimum_threshold=16), PacketSizeProfile(5, 128, 3, fallback=True))

    def test_a_small_periodic_size_cannot_lower_the_configured_threshold(self):
        sampler = PacketSizeSampler(Mode.FREEZE)
        for index in range(4):
            sampler.observe(udp_sample(16), index)
        for index in range(12):
            sampler.observe(udp_sample(128), index * 0.05)
        sampler.observe(udp_sample(600), 3.1)
        self.assertEqual(sampler.result(), PacketSizeProfile(17, 16, 4))
        self.assertEqual(sampler.result(minimum_threshold=144),
                         PacketSizeProfile(17, 144, 16, proposed_threshold=16, proposed_bypass_count=4))


class NetworkSafetyTests(unittest.TestCase):
    def test_shared_ports_are_excluded_across_address_families(self):
        selected = udp_table.UdpEndpoint("127.0.0.1", 5001, 123)
        shared = udp_table.UdpEndpoint("127.0.0.1", 5002, 123)
        other = udp_table.UdpEndpoint("::1", 5002, 456, udp_table.AF_INET6)
        with patch.object(udp_table, "list_udp_endpoints", return_value=[selected, shared, other]):
            self.assertEqual(udp_table.port_ownership({123}), ({5001, 5002}, {5001}))

    def test_profiler_forwards_every_packet_and_excludes_late_packets_from_the_estimate(self):
        backend = ProcessUdpNetworkModule("probe.exe")
        packets = [udp_sample(size) for size in (0, 0, 513, 513, 512, 512, 40, 40)]
        late_packet = udp_sample(512)
        shutdown = threading.Event()
        drained = False

        def recv():
            nonlocal drained
            packet = next(pending, None)
            if packet is not None:
                return packet
            if not shutdown.wait(2):
                raise TimeoutError("The profiler did not wake the idle read.")
            if not drained:
                drained = True
                return late_packet
            error = OSError("No data")
            error.winerror = 232
            raise error

        def close():
            handle.is_open = False

        def stop_recv(_handle):
            shutdown.set()
            return True

        def on_started(_deadline):
            with self.assertRaisesRegex(NetworkError, "profiling is running"):
                backend.activate(Mode.FREEZE)

        pending = iter(packets)
        handle = SimpleNamespace(is_open=True, recv=recv, send=Mock(), close=close)
        driver = SimpleNamespace(WinDivert=Mock(return_value=handle))
        with (
            patch.object(backend, "_load_driver", return_value=driver),
            patch.object(backend, "scan", return_value=({123}, {9000, 9001}, {9001})),
            patch.object(backend, "_shutdown_receive", side_effect=stop_recv),
            patch("core.network.process_module.PROFILE_SECONDS", 0.25),
        ):
            self.assertEqual(backend.profile_packet_size(Mode.FREEZE, on_started),
                             PacketSizeProfile(len(packets), 40, 2, fallback=True))
        spec = driver.WinDivert.call_args.args[0]
        self.assertIn("inbound and (udp.DstPort == 9001)", spec)
        self.assertIn("udp.SrcPort == 9001", spec)
        self.assertNotIn("9000", spec)
        self.assertEqual([call.args[0] for call in handle.send.call_args_list], [*packets, late_packet])
        self.assertFalse(handle.is_open)

    def test_profiler_skips_unavailable_targets_and_active_sessions(self):
        backend = ProcessUdpNetworkModule("probe.exe")
        driver = SimpleNamespace(WinDivert=Mock())
        with patch.object(backend, "_load_driver", return_value=driver):
            with patch.object(backend, "scan", return_value=(set(), set(), set())):
                with self.assertRaises(NetworkError) as error:
                    backend.profile_packet_size(Mode.FREEZE, Mock())
                self.assertEqual(error.exception.code, "process")
            with (
                patch.object(backend, "scan", return_value=({123}, {9000}, set())),
                patch("core.network.process_module.PROFILE_SECONDS", 0.01),
            ):
                self.assertEqual(backend.profile_packet_size(Mode.FREEZE, Mock()), PacketSizeProfile(0))
        driver.WinDivert.assert_not_called()
        active_backend, _ = self.make_backend()
        with self.assertRaises(NetworkError) as error:
            active_backend.profile_packet_size(Mode.FREEZE, Mock())
        self.assertEqual(error.exception.code, "profile_busy")

    def test_stopping_shuts_off_capture_before_releasing_filter(self):
        backend, closed = self.make_backend()
        drained = threading.Event()
        worker = threading.Thread(target=lambda: drained.wait(1), daemon=True)
        backend._worker = worker
        worker.start()

        def shutdown(handle):
            self.assertIs(handle, backend._handle)
            self.assertTrue(backend._stop.is_set())
            self.assertFalse(closed.is_set())
            drained.set()
            return True

        with patch.object(backend, "_shutdown_receive", side_effect=shutdown) as api:
            backend.deactivate()
        api.assert_called_once()
        self.assertTrue(closed.is_set())
        self.assertFalse(backend.is_active)

    def test_stop_returns_fresh_inbound_updates_without_replaying_outbound_actions(self):
        backend, closed = self.make_backend()
        backend.set_mode(Mode.TELEPORT)
        handle = backend._handle
        handle.send = Mock()
        stale = SimpleNamespace(is_inbound=True, dst_port=54321, payload=b"stale")
        fresh = SimpleNamespace(is_inbound=True, dst_port=54321, payload=b"fresh")
        outbound = SimpleNamespace(is_inbound=False, src_port=54321, payload=b"outbound")
        queued = SimpleNamespace(is_inbound=True, dst_port=54321, payload=b"queued")
        backend._process(handle, stale)
        backend._recent_inbound[0] = (time.monotonic() - 3, stale)
        backend._process(handle, outbound)
        backend._process(handle, fresh)
        handle.send.assert_not_called()

        receiving, shutdown = threading.Event(), threading.Event()

        def recv():
            if receiving.is_set():
                raise OSError("no more packets")
            receiving.set()
            if not shutdown.wait(1):
                raise TimeoutError("capture was not shut down")
            return queued

        def stop_capture(_handle):
            shutdown.set()
            return True

        handle.recv = recv
        worker = threading.Thread(target=backend._run, daemon=True)
        backend._worker = worker
        worker.start()
        self.addCleanup(worker.join, 1)
        self.addCleanup(shutdown.set)
        self.assertTrue(receiving.wait(1))
        with patch.object(backend, "_shutdown_receive", side_effect=stop_capture):
            backend.deactivate()
        self.assertEqual([call.args[0] for call in handle.send.call_args_list], [fresh, queued])
        self.assertTrue(closed.is_set())
        self.assertFalse(backend.is_active)

    def test_repeated_reinjection_errors_release_the_filter(self):
        backend, closed = self.make_backend()
        handle = backend._handle
        handle.send = Mock(side_effect=OSError("test send error"))
        backend._send(handle, object())
        backend._send(handle, object())
        self.assertFalse(closed.is_set())
        backend._send(handle, object())
        self.assertTrue(closed.is_set())
        self.assertEqual(backend.send_errors, 3)
        self.assertFalse(backend.is_active)
        self.assertEqual(backend.driver_state, "error")

    def test_local_echo_recovers_after_stop_and_timeout(self):
        result = run_loopback()
        self.assertTrue(result.reached_before and result.blocked_during and result.reached_after)
        self.assertTrue(result.timeout_restored)
        self.assertLess(result.stop_ms, 250)

    def make_backend(self):
        backend = ProcessUdpNetworkModule(refresh_interval=0.5)
        backend._active = True
        backend._pids = {123}
        backend._ports = {54321, 54322}
        closed = threading.Event()

        class Handle:
            is_open = True

            def close(self):
                self.is_open = False
                closed.set()

        backend._handle = Handle()
        self.addCleanup(backend.deactivate)
        return backend, closed

    def test_failed_stop_keeps_current_backend_and_has_no_success_event(self):
        class FailingStop(NullNetworkModule):
            def deactivate(self):
                raise NetworkError("driver did not close", code="driver")

        backend = FailingStop()
        events = []
        settings = Settings(sound_activation_enabled=False, sound_deactivation_enabled=False)
        controller = Controller(settings, backend, None, emit=events.append)
        self.assertTrue(controller.start())
        self.assertFalse(controller.stop())
        self.assertTrue(controller.is_active)
        self.assertFalse(controller.replace_network(NullNetworkModule()))
        self.assertIs(controller.network, backend)
        self.assertNotIn("deactivated", [name for name, _ in events])

    def test_deadline_closes_without_controller_tick(self):
        backend, closed = self.make_backend()
        backend.set_deadline(time.monotonic() + 0.02)
        self.assertTrue(closed.wait(2))
        self.assertTrue(backend.timed_out)
        with backend._lock:
            self.assertFalse(backend.is_active)

    def test_disappearing_process_or_all_ports_closes_handle(self):
        for snapshot in ((set(), set()), ({123}, set())):
            with self.subTest(snapshot=snapshot):
                backend, closed = self.make_backend()
                with patch.object(backend, "probe", return_value=snapshot):
                    monitor = threading.Thread(target=backend._monitor_loop, daemon=True)
                    backend._monitor = monitor
                    monitor.start()
                    self.assertTrue(closed.wait(2))
                    monitor.join(2)
                self.assertFalse(monitor.is_alive())
                self.assertFalse(backend.is_active)
                self.assertIn("Lost", backend.last_error)

    def test_disappearing_port_narrows_the_filter_without_stopping_the_session(self):
        backend, old_closed = self.make_backend()
        original_handle = backend._handle
        old_receiving = threading.Event()
        old_shutdown = threading.Event()
        new_receiving = threading.Event()
        new_shutdown = threading.Event()
        removed = SimpleNamespace(is_inbound=True, dst_port=54321, payload=b"removed")
        retained = SimpleNamespace(is_inbound=True, dst_port=54322, payload=b"retained")
        replacement = SimpleNamespace(is_open=False, send=Mock())
        original_handle.send = Mock()

        def no_data():
            error = OSError("No data")
            error.winerror = 232
            return error

        def recv_original():
            old_receiving.set()
            if not old_shutdown.wait(3):
                raise TimeoutError("Original handle was not shut down")
            if not original_handle.send.called:
                return removed
            raise no_data()

        def recv_replacement():
            if backend.packets_held == 0:
                return retained
            new_receiving.set()
            if not new_shutdown.wait(3):
                raise TimeoutError("Replacement handle was not shut down")
            raise no_data()

        def shutdown(handle):
            (old_shutdown if handle is original_handle else new_shutdown).set()
            return True

        original_handle.recv = recv_original
        replacement.recv = recv_replacement
        replacement.open = lambda: setattr(replacement, "is_open", True)
        replacement.close = lambda: setattr(replacement, "is_open", False)
        open_handle = Mock(return_value=replacement)
        backend.set_keepalive_size(1)
        backend.set_deadline(time.monotonic() + 10)
        timer = backend._deadline_timer
        backend._worker = threading.Thread(target=backend._run, daemon=True)
        backend._monitor = threading.Thread(target=backend._monitor_loop, daemon=True)

        with (
            patch.object(backend, "probe", return_value=({123}, {54322, 60000})),
            patch.object(backend, "_shutdown_receive", side_effect=shutdown),
            patch.dict("sys.modules", {"pydivert": SimpleNamespace(WinDivert=open_handle)}),
        ):
            backend._worker.start()
            try:
                self.assertTrue(old_receiving.wait(2))
                backend._monitor.start()
                self.assertTrue(new_receiving.wait(3))
                self.assertTrue(old_closed.is_set())
                original_handle.send.assert_called_once_with(removed)
                self.assertTrue(backend.is_active)
                self.assertEqual(backend.ports, {54322})
                self.assertEqual(backend.packets_held, 1)
                self.assertEqual(backend.packets_seen, 2)
                self.assertIs(backend._deadline_timer, timer)
                open_handle.assert_called_once_with(backend.filter_spec)
            finally:
                backend.deactivate()
        self.assertFalse(replacement.is_open)
        self.assertFalse(backend.is_active)

    def test_probe_excludes_sockets_of_a_matching_process_started_later(self):
        backend, _ = self.make_backend()
        with (
            patch.object(backend, "scan", return_value=({123, 456}, {54321, 54322}, {54321, 54322})),
            patch("core.network.process_module.port_ownership", return_value=({54322}, {54322})) as lookup,
        ):
            self.assertEqual(backend.probe(), ({123, 456}, {54322}))
        lookup.assert_called_once_with({123})

    def test_delayed_old_monitor_blocks_start_until_it_exits(self):
        backend, closed = self.make_backend()
        entered, release = threading.Event(), threading.Event()

        def probe():
            entered.set()
            release.wait(5)
            return set(), set()

        with patch.object(backend, "probe", side_effect=probe):
            monitor = threading.Thread(target=backend._monitor_loop, daemon=True)
            backend._monitor = monitor
            monitor.start()
            try:
                self.assertTrue(entered.wait(2))
                backend.deactivate()
                self.assertTrue(closed.is_set())
                self.assertTrue(monitor.is_alive())
                with self.assertRaisesRegex(NetworkError, "still stopping"):
                    backend.activate(Mode.FREEZE)
            finally:
                release.set()
                monitor.join(2)
        self.assertFalse(monitor.is_alive())


class TrafficLabTests(TemporaryFiles):
    def test_profile_round_trip_and_invalid_entries(self):
        manager = ConfigManager(self.directory / "config.json")
        self.assertEqual(manager.load().lab_profiles, {})
        profile = LabProfile(direction="inbound", loss=40, delay=250, jitter=80, key_mode="hold")
        settings = Settings.from_dict({"lab_profiles": {
            " Slow Wi-Fi ": profile.to_dict(),
            "Wrong direction": {"direction": "external"},
            "Negative delay": {"delay": -100},
            "Invalid name\nend": {},
        }})
        self.assertTrue(manager.save(settings))
        self.assertEqual(manager.load().lab_profiles, {"Slow Wi-Fi": profile.to_dict()})

    def test_total_loss_only_affects_the_selected_probe_direction(self):
        for selected, expected in (("inbound", (0, 1)), ("outbound", (1, 0)), ("both", (0, 0))):
            with self.subTest(direction=selected), closing(TrafficLab(LabProfile(direction=selected, loss=100), 0)) as lab:
                lab.tick(0)
                self.assertEqual((lab.stats.packets_in, lab.stats.packets_out), expected)
                self.assertEqual(lab.stats.lost, 2 - sum(expected))
                self.assertEqual((lab.stats.bytes_in, lab.stats.bytes_out), (expected[0] * 64, expected[1] * 96))

    def test_jittered_probes_queue_and_are_flushed_at_stop(self):
        profile = LabProfile(direction="inbound", delay=300, jitter=100, seconds=1)
        with closing(TrafficLab(profile, 0, randomizer=random.Random(9))) as lab:
            lab.tick(0)
            self.assertEqual((lab.stats.queued, lab.stats.packets_in, lab.stats.packets_out), (1, 0, 1))
            lab.tick(0.11)
            self.assertEqual((lab.stats.queued, lab.stats.released), (2, 0))
            lab.flush()
            self.assertEqual((lab.stats.queued, lab.stats.released), (0, 2))
            self.assertEqual((lab.stats.packets_in, lab.stats.packets_out), (2, 2))
            lab.tick(lab.deadline)
            self.assertEqual((lab.stats.packets_in, lab.stats.packets_out), (2, 2))

    def test_loss_percentage_produces_a_mix_of_drops_and_delivery(self):
        profile = LabProfile(direction="outbound", loss=25)
        with closing(TrafficLab(profile, 0, randomizer=random.Random(8))) as lab:
            for index in range(50):
                lab.tick(index * 0.11)
            self.assertEqual(lab.stats.packets_in, 50)
            self.assertGreater(lab.stats.lost, 0)
            self.assertGreater(lab.stats.packets_out, 0)
            self.assertEqual(lab.stats.packets_out + lab.stats.lost, 50)


class HotkeyRegressionTests(unittest.TestCase):
    def test_physical_modifiers_are_tracked_individually(self):
        for token, first, second in (("ctrl", 0xA2, 0xA3), ("shift", 0xA0, 0xA1), ("alt", 0xA4, 0xA5)):
            with self.subTest(modifier=token):
                toggle = Mock()
                engine = HotkeyEngine(toggle)
                engine.set_combo(f"{token}+g")
                engine._press(token, first)
                engine._press(token, second)
                engine._release(token, first)
                engine._press("g", 0x47)
                toggle.assert_called_once()

    def test_test_callback_and_stop_binding_never_toggle_session(self):
        toggle, stop, test = Mock(), Mock(), Mock()
        engine = HotkeyEngine(toggle)
        engine.set_combo("g")
        engine.set_stop_combo("h", stop)
        engine._press("h")
        engine._release("h")
        stop.assert_called_once()
        engine.set_test_callback(test)
        engine._press("g")
        test.assert_called_once()
        toggle.assert_not_called()


if __name__ == "__main__":
    unittest.main()
