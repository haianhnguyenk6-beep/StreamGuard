import sqlite3

import pytest

import admin_recovery
import storage
from security import check_password_hash


def test_replace_admin_preserves_other_accounts_and_backup(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "db.sqlite3")
    old = storage.create_first_admin("old@example.test", "OldPassword123", "Old")
    buyer = storage.create_user("buyer@example.test", "BuyerPassword123", "Buyer")
    storage.seed_demo("SellerPassword123")
    new, deleted, archived, backup = admin_recovery.replace_admin(
        "new@example.test", "NewPassword123", "New"
    )
    assert new != old and (deleted, archived) == (1, 0)
    with storage.session() as db:
        assert db.execute("SELECT * FROM users WHERE id=?", (old,)).fetchone() is None
        assert db.execute("SELECT * FROM users WHERE id=?", (buyer,)).fetchone()["role"] == "customer"
        row = db.execute("SELECT * FROM users WHERE id=?", (new,)).fetchone()
        assert row["role"] == "admin" and row["active"] == 1
        assert check_password_hash(row["password_hash"], "NewPassword123")
        assert db.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 8
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    with sqlite3.connect(backup) as db:
        assert db.execute("SELECT email FROM users WHERE id=?", (old,)).fetchone()[0] == "old@example.test"


def test_replace_referenced_admin_and_reuse_email(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "db.sqlite3")
    old = storage.create_first_admin("admin@example.test", "OldPassword123", "Old")
    with storage.session() as db:
        db.execute("CREATE TABLE test_history(actor INTEGER REFERENCES users(id))")
        db.execute("INSERT INTO test_history VALUES(?)", (old,))
    new, deleted, archived, _ = admin_recovery.replace_admin(
        "admin@example.test", "NewPassword123", "New"
    )
    assert new != old and (deleted, archived) == (0, 1)
    with storage.session() as db:
        row = db.execute("SELECT * FROM users WHERE id=?", (old,)).fetchone()
        assert not row["active"] and not check_password_hash(row["password_hash"], "OldPassword123")
        assert db.execute("SELECT actor FROM test_history").fetchone()[0] == old
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_replacement_conflict_is_non_destructive(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "db.sqlite3")
    old = storage.create_first_admin("old@example.test", "OldPassword123", "Old")
    storage.create_user("buyer@example.test", "BuyerPassword123", "Buyer")
    with pytest.raises(ValueError):
        admin_recovery.replace_admin("buyer@example.test", "NewPassword123", "New")
    with storage.session() as db:
        assert db.execute("SELECT active FROM users WHERE id=?", (old,)).fetchone()[0] == 1
    assert not list(tmp_path.glob("admin-backup-*.sqlite3"))
