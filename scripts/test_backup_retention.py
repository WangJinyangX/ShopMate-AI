import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from retain_latest_backup import choose_backups, record_run
from windows_recycle import checked_path


class RetentionSafetyTests(unittest.TestCase):
    def test_repeated_diagnostics_are_bounded_and_recycle_receipts_survive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            log = root / "events.jsonl"
            for attempt in range(3):
                record_run(log, root, {"at": attempt, "error": "invalid pair"})
                record_run(log, root / "other", {"retainedUnverified": ["pending"]})
            self.assertFalse(log.exists())
            latest = list(root.glob("latest-*.json"))
            self.assertEqual(len(latest), 2)
            self.assertIn(
                {"at": 2, "error": "invalid pair"},
                [json.loads(p.read_bytes()) for p in latest],
            )
            receipts = [{"recycled": [name]} for name in ("old", "older")]
            for result in receipts:
                record_run(log, root, result)
            record_run(log, root, {"retainedUnverified": []})
            self.assertEqual(
                [json.loads(line) for line in log.read_bytes().splitlines()], receipts
            )
            self.assertIn(
                {"retainedUnverified": []}, [json.loads(p.read_bytes()) for p in latest]
            )
            self.assertFalse(list(root.glob("*.tmp")))

    def test_missing_or_invalid_latest_pair_preserves_previous_valid_recovery_point(
        self,
    ):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            old = directory / "shopmate-current-old.sqlite"
            incomplete = directory / "shopmate-daily-new.sqlite"
            old.write_bytes(b"synthetic old")
            Path(str(old) + ".manifest.json").write_text("{}")
            incomplete.write_bytes(b"incomplete new")
            result = SimpleNamespace(
                returncode=0,
                stdout=json.dumps(
                    {
                        "reason": "manual",
                        "createdAt": "2026-01-01T00:00:00Z",
                        "sha256": "synthetic",
                        "counts": {},
                    }
                ),
            )
            with patch("retain_latest_backup.subprocess.run", return_value=result):
                valid, retained = choose_backups(directory, directory, "node")
            self.assertEqual([item["path"] for item in valid], [str(old.resolve())])
            self.assertEqual(
                [item["path"] for item in retained], [str(incomplete.resolve())]
            )
            self.assertTrue(old.exists())
            self.assertTrue(incomplete.exists())

    def test_only_standalone_database_pairs_can_replace_a_recovery_point(self):
        for case in ("pair", "copy-pending", "assets", "replica"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                older = directory / "shopmate-old.sqlite"
                newer = directory / "shopmate-new.sqlite"
                for path in (older, newer):
                    path.write_bytes(b"synthetic")
                    Path(str(path) + ".manifest.json").write_text("{}")
                if case == "assets":
                    Path(str(older) + ".assets").mkdir()
                if case == "replica":
                    (directory / "snapshot.sqlite.recovery-point.json").write_text("{}")

                def inspect(args, **kwargs):
                    latest = Path(args[-1]) == newer
                    pending = latest and case == "copy-pending"
                    return SimpleNamespace(
                        returncode=0,
                        stdout=json.dumps(
                            {
                                "reason": "daily",
                                "createdAt": (
                                    "2026-01-02T00:00:00Z"
                                    if latest
                                    else "2026-01-01T00:00:00Z"
                                ),
                                "sha256": "synthetic",
                                "counts": {"external_assets": int(pending)},
                            }
                        ),
                    )

                with patch("retain_latest_backup.subprocess.run", side_effect=inspect):
                    if case == "pair":
                        valid, retained = choose_backups(directory, directory, "node")
                        self.assertEqual(
                            [v["path"] for v in valid], [str(newer), str(older)]
                        )
                        self.assertEqual(retained, [])
                    else:
                        with self.assertRaisesRegex(RuntimeError, "recovery set"):
                            choose_backups(directory, directory, "node")

    def test_failed_verification_never_selects_a_recovery_point(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            backup = directory / "shopmate-current.sqlite"
            backup.write_bytes(b"invalid")
            Path(str(backup) + ".manifest.json").write_text("{}")
            with patch(
                "retain_latest_backup.subprocess.run",
                return_value=SimpleNamespace(returncode=1),
            ):
                with self.assertRaisesRegex(ValueError, "No fully verified backup"):
                    choose_backups(directory, directory, "node")
            self.assertTrue(backup.exists())

    def test_unknown_backup_reasons_remain_untouched(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            backup = directory / "shopmate-foreign.sqlite"
            backup.write_bytes(b"unrecognized")
            Path(str(backup) + ".manifest.json").write_text("{}")
            result = SimpleNamespace(
                returncode=0,
                stdout=json.dumps(
                    {
                        "reason": "unknown",
                        "createdAt": "2026-01-01T00:00:00Z",
                        "sha256": "synthetic",
                        "counts": {"external_assets": 0},
                    }
                ),
            )
            with patch("retain_latest_backup.subprocess.run", return_value=result):
                with self.assertRaises(ValueError):
                    choose_backups(directory, directory, "node")
            self.assertTrue(backup.exists())

    def test_root_and_paths_outside_the_allowed_directory_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            allowed = directory / "backups"
            allowed.mkdir()
            outside = directory / "not-a-backup"
            outside.write_bytes(b"protected")
            for path in [outside, allowed]:
                with self.assertRaises(ValueError):
                    checked_path(path, allowed)
            self.assertTrue(outside.exists())


if __name__ == "__main__":
    unittest.main()
