"""Regression tests for local failures found in the GhostWire 1.5.3 audit."""

from __future__ import annotations

import hashlib
import io
import json
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from config.manager import ConfigManager
from config.settings import Settings
from core import update_trust, updates
from core.controller import Controller
from core.install_files import APP_EXE, HELPER_EXE, MANIFEST, UNINSTALL_EXE
from core.models import Mode
from core.network.base import NetworkError
from core.network.null_module import NullNetworkModule
from core.network.process_module import ProcessUdpNetworkModule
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

    def test_uninstall_preserves_unrelated_files(self):
        with patch.object(installer, "write_uninstall_entry"):
            self.install()
        self.remove_task.assert_called_once_with(self.installation / APP_EXE)
        manifest = json.loads((self.installation / MANIFEST).read_text())
        self.assertFalse(manifest["always_admin"])
        helper.remove_owned_files(self.installation)
        self.assertEqual(list(self.installation.iterdir()), [self.unrelated])
        self.assertEqual(self.unrelated.read_bytes(), b"keep")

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
        with patch.object(installer, "write_uninstall_entry", side_effect=PermissionError("registry")):
            with self.assertRaises(PermissionError):
                self.install()
        for name in launchers:
            self.assertEqual((self.installation / name).read_bytes(), name.encode())
        self.assertEqual((self.installation / MANIFEST).read_bytes(), legacy)
        self.assertEqual(self.unrelated.read_bytes(), b"keep")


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
