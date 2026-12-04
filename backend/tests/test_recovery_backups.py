import unittest, tempfile, sqlite3
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import app.models
from app.core.database import Base
from app.models.user import User
from app.core.security import hash_password, verify_password
from app.services import account_security, backup_service
from fastapi import HTTPException


class RecoveryBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.engine = create_engine("sqlite:///" + self.temp.name + "/db.sqlite3")
        Base.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.sessions = sessionmaker(bind=self.engine)
        self.db = self.sessions()
        self.addCleanup(self.db.close)
        from app.models.business import Business

        self.business = Business(name="Recovery shop")
        self.db.add(self.business)
        self.db.flush()
        self.owner = User(
            business_id=self.business.id,
            full_name="Owner",
            email="owner@example.com",
            role="owner",
            hashed_password=hash_password("OldPassword@123"),
        )
        self.db.add(self.owner)
        self.db.commit()

    def test_key_is_hashed_rotated_single_use_and_invalidates_sessions(self):
        first = account_security.generate(self.db, self.owner, "OldPassword@123")
        second = account_security.generate(self.db, self.owner, "OldPassword@123")
        self.db.commit()
        self.assertNotIn(
            second, account_security.state(self.db, self.owner.id).recovery_hash
        )
        with self.assertRaises(HTTPException):
            account_security.recover(
                self.db, self.owner.email, first, "NewPassword@123"
            )
        account_security.recover(self.db, self.owner.email, second, "NewPassword@123")
        self.db.commit()
        self.assertTrue(verify_password("NewPassword@123", self.owner.hashed_password))
        self.assertEqual(
            account_security.state(self.db, self.owner.id).session_version, 1
        )
        with self.assertRaises(HTTPException):
            account_security.recover(
                self.db, self.owner.email, second, "AnotherPassword@123"
            )

    def test_recovery_failure_limit_persists(self):
        key = account_security.generate(self.db, self.owner, "OldPassword@123")
        self.db.commit()
        for _ in range(10):
            with self.assertRaises(HTTPException):
                account_security.recover(
                    self.db, self.owner.email, "bad-key", "NewPassword@123"
                )
        with self.assertRaises(HTTPException) as failure:
            account_security.recover(self.db, self.owner.email, key, "NewPassword@123")
        self.assertEqual(failure.exception.status_code, 429)

    def test_verified_backup_retention_does_not_remove_other_files(self):
        folder = Path(self.temp.name) / "snapshots"
        folder.mkdir()
        (folder / "customer.sqlite3").write_text("keep")
        for _ in range(3):
            backup_service.snapshot(self.engine, folder, 2)
        self.assertEqual(len(list(folder.glob("billflow-auto-*.sqlite3"))), 2)
        self.assertTrue((folder / "customer.sqlite3").exists())
        path = next(folder.glob("billflow-auto-*.sqlite3"))
        with sqlite3.connect(path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM users").fetchone()[0], 1)

    def test_schedule_skips_recent_backup_and_records_errors(self):
        worker = backup_service.BackupWorker(self.engine, self.sessions, self.temp.name)
        self.db.close()
        self.assertTrue(worker.run())
        self.assertFalse(worker.run())
        with self.sessions() as db:
            data = backup_service.policy(db, self.temp.name)
            data["directory"] = str(Path(self.temp.name) / "db.sqlite3" / "invalid")
            backup_service.save(db, data)
            db.commit()
        with self.assertRaises(RuntimeError):
            worker.run(force=True)
        with self.sessions() as db:
            self.assertTrue(backup_service.policy(db, self.temp.name)["last_error"])
