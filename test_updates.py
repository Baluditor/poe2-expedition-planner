import hashlib
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from expedition import catalog as c, updates as u
from expedition.preferences import Preferences
from expedition.planner import Profit


def archive(compress, contents=b"planner"):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=compress) as bundle:
        bundle.writestr("lib/app/planner.exe", contents)
    return stream.getvalue()


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.catalog = c.create_catalog(c.ROOT, 3)
        self.payload = archive(zipfile.ZIP_STORED)
        self.asset = SimpleNamespace(Version="9.8.7", FileName="ExpeditionPlanner-9.8.7-full.nupkg",
                                     SHA256=hashlib.sha256(self.payload).hexdigest(),
                                     Size=len(self.payload), Type="Full", PackageId=u.APP_ID)
        self.package = self.directory / self.asset.FileName
        self.index = {"channel": "stable", "schema": 1, "app": u.metadata(self.asset),
                      "catalog": {"revision": 3, "sha256": hashlib.sha256(self.catalog).hexdigest()}}
        self.engine = Mock()
        self.engine.get_update_pending_restart.return_value = None
        self.update = SimpleNamespace(IsDowngrade=False, TargetFullRelease=self.asset, DeltasToTarget=[])
        self.engine.check_for_updates.return_value = self.update
        self.engine.download_updates.side_effect = lambda _: self.package.write_bytes(self.payload)

    def check(self):
        def fetch(name, limit):
            return {"index.json": c.encode(self.index), c.CATALOG: self.catalog}[name]
        return u.check(self.directory, fetch, lambda: self.engine, self.directory)

    def test_independent_refresh_preserves_preferences(self):
        personal = Preferences("Private league", False, Profit(regular=4, cost=7))
        personal.save(self.directory)
        self.index["app"] = {"version": u.VERSION}
        result = self.check()
        self.assertTrue(result["app_ok"] and result["data_ok"])
        self.assertEqual(c.active_catalog(c.BUNDLED, self.directory)["revision"], 3)
        self.assertEqual(Preferences.load(self.directory), personal)
        self.engine.check_for_updates.assert_not_called()

    def test_invalid_or_stale_catalog_keeps_last_good_copy(self):
        c.stage_catalog(self.catalog, self.directory, c.ACTIVE)
        self.assertEqual(c.stage_catalog(c.create_catalog(c.ROOT, 2), self.directory, c.ACTIVE), 3)
        self.catalog += b"broken"
        self.assertFalse(self.check()["data_ok"])
        self.assertEqual(c.active_catalog(c.BUNDLED, self.directory)["revision"], 3)
        (self.directory / c.CATALOG).write_bytes(b"partial")
        self.assertEqual(c.active_catalog(c.BUNDLED, self.directory), c.BUNDLED)

    def test_valid_hash_is_insufficient_for_invalid_catalog(self):
        for key in ("features", "recipes", "defaults"):
            doc = c.parse_catalog(self.catalog)
            doc["payload"][key] = []
            doc["sha256"] = hashlib.sha256(c.encode(doc)).hexdigest()
            with self.assertRaises(ValueError):
                c.parse_catalog(c.encode(doc))

    def test_offline_start(self):
        result = u.check(self.directory, Mock(side_effect=TimeoutError()))
        self.assertFalse(result["data_ok"] or result["app_ok"])
        self.assertFalse(u.apply_on_close(self.directory))

    def test_downgrade_and_path_traversal(self):
        for overrides in ({"version": "0.0.0"}, {"file": "../malicious.zip"}, {"id": "Other"},
                          {"sha256": "z" * 64}, {"size": -1}):
            with self.assertRaises(ValueError):
                u.validate_package(dict(self.index["app"], **overrides))

    def test_release_mismatch_allows_data_only(self):
        self.asset.SHA256 = "0" * 64
        result = self.check()
        self.assertTrue(result["data_ok"])
        self.assertFalse(result["app_ok"])
        self.engine.download_updates.assert_not_called()

    def test_full_update_on_exit_only(self):
        self.assertTrue(self.check()["app_ok"])
        self.engine.wait_exit_then_apply_updates.assert_not_called()
        self.engine.get_update_pending_restart.return_value = self.asset
        self.assertTrue(u.apply_on_close(self.directory, self.directory, lambda: self.engine))
        self.engine.wait_exit_then_apply_updates.assert_called_once_with(self.asset, silent=True, restart=False)

    def test_explicit_restart_checks_the_confirmed_version_and_package_again(self):
        self.assertTrue(self.check()["app_ok"])
        self.engine.get_update_pending_restart.return_value = self.asset
        args = ["--resume", "951ee72f0bc44be3a98dd57a201392c6"]
        def apply(release):
            return u.apply_on_close(self.directory, self.directory, lambda: self.engine,
                                    restart_version=release, restart_args=args)
        self.assertFalse(apply("9.8.6"))
        self.package.write_bytes(b"X"*len(self.payload))
        self.assertFalse(apply("9.8.7"))
        self.package.write_bytes(self.payload)
        self.engine.wait_exit_then_apply_updates.assert_not_called()
        self.assertTrue(apply("9.8.7"))
        self.engine.wait_exit_then_apply_updates.assert_called_once_with(
            self.asset, silent=True, restart=True, restart_args=args)

    def test_restart_for_data_requires_valid_new_catalog_and_idle_checker(self):
        self.index["app"] = {"version": u.VERSION}
        status = self.check()
        with patch.object(u, "ENABLED", True), patch.object(u, "DATA", self.directory), \
                patch.object(u, "launch") as launch:
            updates = u.Updates()
            updates.status = status
            updates.worker = Mock()
            self.assertFalse(updates.restart(None, []))
            updates.worker = None
            self.assertTrue(updates.restart(None, ["--resume", "test"]))
            launch.assert_called_once_with("--resume", "test")
            (self.directory / c.CATALOG).write_bytes(b"damaged")
            self.assertFalse(updates.restart(None, []))
            launch.assert_called_once()

    def test_missing_package_does_not_offer_restart(self):
        self.assertTrue(self.check()["app_ok"])
        with patch.object(u, "ENABLED", True), patch.object(u, "DATA", self.directory), \
                patch.object(u, "INSTALL", self.directory):
            updates = u.Updates()
            self.assertIsNone(updates.new_version())
            (self.directory / "packages").mkdir()
            self.package.rename(self.directory / "packages" / self.asset.FileName)
            self.assertEqual(updates.new_version(), "9.8.7")

    def test_reconstructed_delta_requires_identical_contents(self):
        self.package.write_bytes(self.payload)
        self.index["app"]["contents"] = u.content_digest(self.package)
        self.update.DeltasToTarget = [SimpleNamespace(Version="9.8.7", Type="Delta", PackageId=u.APP_ID,
                                                      FileName="ExpeditionPlanner-9.8.7-delta.nupkg")]
        self.payload = archive(zipfile.ZIP_DEFLATED, b"tampered")
        self.assertFalse(self.check()["app_ok"])
        self.payload = archive(zipfile.ZIP_DEFLATED)
        self.assertTrue(self.check()["app_ok"])
        self.engine.get_update_pending_restart.return_value = self.asset
        self.assertTrue(u.apply_on_close(self.directory, self.directory, lambda: self.engine))

    def test_damaged_download_rejected_at_exit_and_retried(self):
        self.assertTrue(self.check()["app_ok"])
        self.engine.get_update_pending_restart.return_value = self.asset
        self.package.write_bytes(b"broken")
        self.assertFalse(u.apply_on_close(self.directory, self.directory, lambda: self.engine))
        self.engine.wait_exit_then_apply_updates.assert_not_called()
        self.assertTrue(self.check()["app_ok"])
        self.assertEqual(self.engine.download_updates.call_count, 2)

    def test_manual_refresh_bypasses_interval(self):
        with patch.object(u, "ENABLED", True), patch.object(u, "DATA", self.directory), \
                patch.object(u.subprocess, "Popen") as start, \
                patch.object(u.subprocess, "CREATE_NO_WINDOW", 0, create=True):
            state = u.Updates()
            state.last = int(u.time.time())
            state.start()
            start.assert_not_called()
            state.start(manual=True)
            state.start(manual=True)
            start.assert_called_once()


@unittest.skipUnless(sys.platform == "win32", "Windows desktop")
class WindowUpdateTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from expedition.app import Planner
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with patch.object(Preferences, "load", return_value=Preferences()), \
                patch("expedition.app.market_prices", return_value=({}, ())):
            self.app = Planner(root)
        data = patch.object(u, "DATA", self.directory)
        data.start()
        self.addCleanup(data.stop)

    def test_manual_check_shows_progress_and_reenables_the_button(self):
        app = self.app
        self.assertEqual(app.update_button["text"], "Check for updates")
        status = {"app_ok": True, "data_ok": True, "catalog": c.ACTIVE["revision"]}
        c.atomic_write(self.directory / u.STATUS, c.encode(status))
        with patch.object(u, "ENABLED", True), patch.object(u, "launch") as launch:
            worker = launch.return_value
            worker.returncode = 0
            worker.poll.return_value = 0
            app.update_button.invoke()
            launch.assert_called_once_with("--check-updates")
            self.assertIn("Checking", app.update_button["text"])
            self.assertEqual(str(app.update_button["state"]), "disabled")
            app.poll()
            self.assertEqual(str(app.update_button["state"]), "normal")
            self.assertIn("up to date", app.status["text"])
            app.updates.status["catalog"] += 1
            app.sync_update_button()
            self.assertIn("Restart", app.update_button["text"])

    def test_restart_reopens_map_with_walls_and_route_only_after_confirmation(self):
        import numpy as np
        from expedition.planner import Marker, CHESTS
        from expedition.scout import Survey
        app = self.app
        app.mode.set(CHESTS)
        pixels = np.full((125, 225, 3), 48, np.uint8)
        app.survey = Survey([Marker((98, 36), "Gold")], (15, 41), background=pixels)
        app.survey.scan_terrain()
        walls = (((70, 76), (150, 88)),)
        app.survey.set_walls(walls)
        app.change_positions([(96, 38)])
        route = app.route.centers
        with patch.object(app.updates, "new_version", return_value="9.8.7"), \
                patch.object(app.updates, "restart", return_value=True) as restart, \
                patch("expedition.app.messagebox.askokcancel", return_value=False) as confirm, \
                patch.object(app, "close") as close:
            app.set_busy("Calculating")
            self.assertEqual(str(app.update_button["state"]), "disabled")
            app.set_busy()
            self.assertIn("9.8.7", app.update_button["text"])
            app.update_button.invoke()
            restart.assert_not_called()
            close.assert_not_called()
            self.assertFalse(app.restarting)
            self.assertEqual(list(self.directory.iterdir()), [])
            confirm.return_value = True
            app.update_button.invoke()
            close.assert_called_once()
            release, args = restart.call_args.args
            self.assertEqual((release, args[0]), ("9.8.7", "--resume"))
            self.assertEqual(len(list(self.directory.glob("restart-*.json"))), 1)
            app.clear()
            app.resume_map(args[1])
            self.assertEqual(app.survey.walls, walls)
            self.assertEqual(app.route.centers, route)
            np.testing.assert_array_equal(app.survey.background, pixels)
            self.assertEqual(list(self.directory.iterdir()), [])

    def test_restart_failure_keeps_map_open(self):
        app = self.app
        app.survey.start = (17, 15)
        with patch.object(app.updates, "new_version", return_value="9.8.7"), \
                patch.object(app.updates, "restart", return_value=False) as restart, \
                patch("expedition.app.messagebox.askokcancel", return_value=True), \
                patch("expedition.app.messagebox.showerror") as error, patch.object(app, "close") as close:
            app.sync_update_button()
            with patch.object(app.survey, "save", side_effect=OSError("disk full")):
                app.update_button.invoke()
                restart.assert_not_called()
            app.update_button.invoke()
            restart.assert_called_once()
            self.assertFalse(app.restarting)
            close.assert_not_called()
            self.assertEqual(app.survey.start, (17, 15))
            self.assertEqual(list(self.directory.iterdir()), [])
            self.assertEqual(error.call_count, 2)
