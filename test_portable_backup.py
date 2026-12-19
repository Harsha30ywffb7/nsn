import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import desk_sales
import portable_backup as portable
PHRASE = "fictional backup passphrase for testing"

class PortableBackupTest(unittest.TestCase):
    def test_round_trip_and_failures(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.sqlite"
            backup = root / "backup.nsnbak"
            with closing(sqlite3.connect(source, isolation_level=None)) as db:
                db.row_factory = sqlite3.Row; desk_sales.init(db)
                db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('portable_test_marker','fictional-data')")
            portable.save_snapshot(source, backup, PHRASE)
            blob = backup.read_bytes()
            self.assertNotIn(b"fictional-data", blob)
            restored = portable.restore_snapshot(backup, root, "restored", False, PHRASE)
            with closing(sqlite3.connect(restored)) as db: self.assertEqual(db.execute("SELECT value FROM settings WHERE key='portable_test_marker'").fetchone()[0], "fictional-data")
            with self.assertRaises(FileExistsError): portable.save_snapshot(source, backup, PHRASE)
            self.assertEqual(backup.read_bytes(), blob)
            with self.assertRaises(FileExistsError): portable.restore_snapshot(backup, root, "restored", False, PHRASE)
            with self.assertRaises(Exception): portable.restore_snapshot(backup, root, "wrong", False, "wrong passphrase for testing")
            self.assertFalse((root / "wrong").exists())
            tampered = root / "damaged.nsnbak"
            tampered.write_bytes(blob[:-1] + bytes([blob[-1] ^ 1]))
            with self.assertRaises(Exception): portable.restore_snapshot(tampered, root, "damaged", False, PHRASE)
            self.assertFalse((root / "damaged").exists())
            failed = root / "failed.nsnbak"
            with patch("portable_backup.os.fsync", side_effect=OSError("test")), self.assertRaises(OSError): portable.save_snapshot(source, failed, PHRASE)
            self.assertFalse(failed.exists())
            