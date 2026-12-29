"""Isolated stdlib tests for tools.db_backup; run: python -m unittest tools.test_db_backup"""
import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).with_name("db_backup.py")
spec = importlib.util.spec_from_file_location("smartpark_db_backup", MODULE_PATH)
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)


class SQLiteBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="smartpark-backup-test-")
        self.root = Path(self.temp.name)
        self.source = self.root / "source.sqlite3"
        self.archive = self.root / "smartpark_sqlite_20261215T120000Z.sqlite3"
        self.restored = self.root / "restore" / "restored.sqlite3"
        with sqlite3.connect(self.source) as db:
            db.execute("CREATE TABLE invoices (id INTEGER PRIMARY KEY, amount TEXT NOT NULL)")
            db.execute("INSERT INTO invoices(amount) VALUES ('123.45'), ('0.01')")

    def tearDown(self):
        self.temp.cleanup()

    def test_backup_and_restore_are_consistent(self):
        backup.backup_sqlite(self.source, self.archive)
        backup._sqlite_integrity(self.archive)
        backup.restore_sqlite(self.archive, self.restored)
        with sqlite3.connect(self.restored) as db:
            rows = db.execute("SELECT amount FROM invoices ORDER BY id").fetchall()
        self.assertEqual(rows, [("123.45",), ("0.01",)])

    def test_restore_refuses_existing_target_by_default(self):
        backup.backup_sqlite(self.source, self.archive)
        self.restored.parent.mkdir(parents=True)
        self.restored.write_bytes(b"do-not-overwrite")
        with self.assertRaises(FileExistsError):
            backup.restore_sqlite(self.archive, self.restored)
        self.assertEqual(self.restored.read_bytes(), b"do-not-overwrite")

    def test_manifest_detects_tampering(self):
        backup.backup_sqlite(self.source, self.archive)
        backup._write_manifest(self.archive, "sqlite", "isolated-test")
        backup._verify_manifest(self.archive)
        with self.archive.open("ab") as stream:
            stream.write(b"tamper")
        with self.assertRaises(RuntimeError):
            backup._verify_manifest(self.archive)

    def test_pruning_only_removes_old_recognized_backups(self):
        backup.backup_sqlite(self.source, self.archive)
        backup._write_manifest(self.archive, "sqlite", "isolated-test")
        arbitrary = self.root / "keep-me.sqlite3"
        arbitrary.write_text("keep")
        import os, time
        old = time.time() - 10 * 86400
        os.utime(self.archive, (old, old))
        removed = backup.prune_old_backups(self.root, retention_days=1)
        self.assertEqual(removed, [self.archive.name])
        self.assertTrue(arbitrary.exists())
        self.assertFalse(self.archive.with_suffix(self.archive.suffix + ".sha256.json").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
