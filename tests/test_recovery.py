import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from cryptography.fernet import Fernet

from research.archive import Archive
from research.manage import backup, restore
from research.release import check
from research.vault import Vault
from tests.test_models import SESSION, company
from tests.test_service import MONDAY


class Recovery(TestCase):
    def test_restore_and_reject_tampering(self):
        path = Path(self.enterContext(TemporaryDirectory()))
        key = lambda: Fernet.generate_key().decode()
        self.enterContext(
            patch.dict(os.environ, BACKUP_KEY=key(), ACCOUNT_INDEX_KEY=key(), ACCOUNT_KEYS=key())
        )
        archive = Archive(path / "original")
        archive.publish([company()], SESSION, MONDAY)
        v = Vault(archive)
        with v.tx() as t:
            t.put("journal", "one", "Private text", "entry")
            t.put("session", "one", {"id": "one"}, "handle")
        target = path / "backup"
        backup(archive, v, target)
        self.assertNotIn(b"Private text", (target / "0.backup").read_bytes())
        fresh = Archive(path / "recovered")
        other = Vault(fresh)
        restore(fresh, other, target)
        self.assertEqual(archive.read(1), fresh.read(1))
        with other.tx() as t:
            self.assertEqual(t.get("journal", "entry"), "Private text")
            self.assertIsNone(t.get("session", "handle"))
        with self.assertRaises(ValueError):
            restore(fresh, other, target)
        (target / "1.backup").write_bytes(b"damaged")
        empty = Archive(path / "empty")
        with self.assertRaises(ValueError):
            restore(empty, Vault(empty), target)
        self.assertEqual(empty.index(), [])

    def test_release_gate(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "LEGAL_REVIEW"):
                check()
