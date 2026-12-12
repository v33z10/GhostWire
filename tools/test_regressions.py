"""Regression tests for GhostWire's configuration, setup, updater and shutdown."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import threading
import time
import unittest
import uuid
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from config.manager import ConfigManager
from config.settings import Settings
from core import update_trust, updates, windows_tools
from core.controller import Controller
from core.install_files import APP_EXE, HELPER_EXE, MANIFEST, RUNTIME_DIRS, UNINSTALL_EXE, installation_lock
from core.models import Mode
from core.network.base import NetworkError
from core.network.null_module import NullNetworkModule
from core.network.process_module import ProcessUdpNetworkModule
from core.windows_shell import APP_USER_MODEL_ID
from helper import helper
from installer import installer


class TemporaryFiles(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()


class ConfigTests(TemporaryFiles):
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
            "1.5.4", "v1.5.4", "GhostWire-1.5.4.exe", "https://example.invalid",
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

    def test_update_failure_preserves_previous_binary(self):
        source = self.directory / "source.exe"
        source.write_bytes(self.body)
        installed = self.directory / "installed"
        installed.mkdir()
        target = installed / APP_EXE
        target.write_bytes(b"old")
        with patch.object(helper, "verify_publisher", side_effect=updates.UpdateError("invalid signature")):
            with self.assertRaises(updates.UpdateError):
                helper.replace_file(source, target, self.info.digest, self.info.size)
        self.assertEqual(target.read_bytes(), b"old")
        with patch.object(helper, "verify_publisher"), patch.object(
            helper.os, "replace", side_effect=PermissionError("locked")
        ), patch.object(helper.time, "sleep"):
            with self.assertRaises(PermissionError):
                helper.replace_file(source, target, self.info.digest, self.info.size)
        self.assertEqual(target.read_bytes(), b"old")
        with patch.object(helper, "verify_publisher") as verify:
            helper.replace_file(source, target, self.info.digest, self.info.size)
        self.assertEqual(verify.call_args.args[1].parent.parent, target.parent)
        self.assertEqual(target.read_bytes(), self.body)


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
        self.installation = self.directory / "installed"
        self.installation.mkdir()
        self.unrelated = self.installation / "user-file.txt"
        self.unrelated.write_bytes(b"keep")
        self.enterContext(patch.object(installer, "payload_dir", return_value=self.payload))
        self.enterContext(patch.object(installer, "desktop_dir", return_value=self.directory / "desktop"))
        self.enterContext(patch.object(installer, "start_menu_dir", return_value=self.directory / "start"))
        self.remove_task = self.enterContext(patch.object(installer, "remove_legacy_task"))
        self.enterContext(patch.object(helper, "remove_legacy_task"))
        self.enterContext(patch.object(helper, "remove_registration"))

    def install(self):
        installer.install(self.installation, desktop=False, start_menu=False, launch=False)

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
        helper.remove_owned_files(self.installation)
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
        key_path = rf"Software\GhostWireTest-{uuid.uuid4().hex}"
        registry = installer.winreg.HKEY_CURRENT_USER
        with patch.object(installer, "UNINSTALL_KEY", key_path), ExitStack() as rollback:
            installer.write_uninstall_entry(self.installation, rollback)
            with installer.winreg.OpenKey(registry, key_path) as key:
                location, _ = installer.winreg.QueryValueEx(key, "InstallLocation")
                self.assertEqual(Path(location), self.installation)
        with self.assertRaises(FileNotFoundError):
            installer.winreg.OpenKey(registry, key_path)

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
        with patch.object(helper.shutil, "rmtree", side_effect=PermissionError("runtime is locked")):
            with self.assertRaises(PermissionError):
                helper.remove_owned_files(self.installation)
        helper.remove_registration.assert_not_called()
        self.assertTrue((self.installation / UNINSTALL_EXE).is_file())
        helper.remove_owned_files(self.installation)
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
        helper.remove_owned_files(self.installation)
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
        with patch.object(helper, "remove_legacy_task", side_effect=self.remove_task.side_effect):
            with self.assertRaises(PermissionError):
                helper.remove_owned_files(self.installation)
        self.assertEqual(app.read_bytes(), b"old")
        self.assertTrue((self.installation / MANIFEST).is_file())

    def test_uninstall_refuses_a_directory_without_installation(self):
        same_name = self.installation / APP_EXE
        same_name.write_bytes(b"belongs to someone else")
        with self.assertRaises(ValueError):
            helper.remove_owned_files(self.installation)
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
                helper.remove_owned_files(self.installation)
        self.assertTrue((self.installation / UNINSTALL_EXE).is_file())
        helper.remove_owned_files(self.installation)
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


class NetworkSafetyTests(unittest.TestCase):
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

    def test_disappearing_process_or_port_closes_handle(self):
        for snapshot in ((set(), set()), ({123}, set()), ({123}, {54322})):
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


if __name__ == "__main__":
    unittest.main()
