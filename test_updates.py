import hashlib
import io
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
