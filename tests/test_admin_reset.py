import sqlite3
import pytest
import admin_recovery
import storage
import start_all
from security import check_password_hash


def test_reset_then_setup(tmp_path, monkeypatch):
    path = tmp_path / "db.sqlite3"
    monkeypatch.setattr(storage, "DB_PATH", path)
    monkeypatch.setenv("STREAMGUARD_DB", str(path))
    old = storage.create_first_admin("old@example.test", "OldPassword123", "Old")
    buyer = storage.create_user("buyer@example.test", "BuyerPassword123", "Buyer")
    storage.seed_demo("SellerPassword123")
    assert start_all.first_setup_url().endswith("/login")
    deleted, archived, backup = admin_recovery.clear_admins()
    assert (deleted, archived) == (1, 0)
    assert start_all.first_setup_url().endswith("/setup")
    with storage.session() as db:
        assert db.execute("SELECT 1 FROM users WHERE id=?", (old,)).fetchone() is None
        assert db.execute("SELECT 1 FROM users WHERE id=?", (buyer,)).fetchone()
        assert db.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 8
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    with sqlite3.connect(backup) as db:
        assert db.execute("SELECT email FROM users WHERE id=?", (old,)).fetchone()[0] == "old@example.test"
    new = storage.create_first_admin("old@example.test", "NewPassword123", "New")
    assert new != old
    assert start_all.first_setup_url().endswith("/login")
    with pytest.raises(storage.AdminAlreadyExists):
        storage.create_first_admin("extra@example.test", "ExtraPassword123", "Extra")


def test_reset_referenced_admin(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "db.sqlite3")
    old = storage.create_first_admin("old@example.test", "OldPassword123", "Old")
    with storage.session() as db:
        db.execute("CREATE TABLE history(actor INTEGER REFERENCES users(id))")
        db.execute("INSERT INTO history VALUES(?)", (old,))
    assert admin_recovery.clear_admins()[:2] == (0, 1)
    with storage.session() as db:
        row = db.execute("SELECT * FROM users WHERE id=?", (old,)).fetchone()
        assert not row["active"]
        assert not check_password_hash(row["password_hash"], "OldPassword123")
        assert not storage.has_admin(db)
        assert db.execute("SELECT actor FROM history").fetchone()[0] == old
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    assert storage.create_first_admin("old@example.test", "NewPassword123", "New") != old


def test_reset_once_consumes_marker(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "ROOT", tmp_path)
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "data" / "db.sqlite3")
    old = storage.create_first_admin("old@example.test", "OldPassword123", "Old")
    marker = tmp_path / "data" / "RESET_ADMIN_ONCE"
    marker.touch()
    monkeypatch.setattr("builtins.input", lambda _: "RESET")
    class Probe:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def settimeout(self, value): pass
        def connect_ex(self, addr): return 1
    monkeypatch.setattr(admin_recovery.socket, "socket", lambda *a: Probe())
    assert admin_recovery.reset_once() == 0
    assert not marker.exists()
    new = storage.create_first_admin("new@example.test", "NewPassword123", "New")
    assert admin_recovery.reset_once() == 0
    with storage.session() as db:
        assert db.execute("SELECT active FROM users WHERE id=?", (new,)).fetchone()[0] == 1
