import pytest
import storage
import admin_recovery
from security import check_password_hash


def test_admin_recovery_only_changes_selected_admin(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "db.sqlite3")
    assert admin_recovery.list_admins() == []
    admin = storage.create_first_admin("admin@example.test", "InitialPass123", "Admin")
    buyer = storage.create_user("buyer@example.test", "InitialPass123", "Buyer")
    assert admin_recovery.list_admins() == [
        {"email": "admin@example.test", "name": "Admin", "active": 1}
    ]
    with pytest.raises(ValueError):
        admin_recovery.reset_admin_password("buyer@example.test", "NewPassword123")
    with pytest.raises(ValueError):
        admin_recovery.reset_admin_password("admin@example.test", "short")
    admin_recovery.reset_admin_password("ADMIN@example.test", "NewPassword123")
    with storage.session() as db:
        rows = {r["id"]: r for r in db.execute("SELECT * FROM users")}
    assert check_password_hash(rows[admin]["password_hash"], "NewPassword123")
    assert not check_password_hash(rows[admin]["password_hash"], "InitialPass123")
    assert check_password_hash(rows[buyer]["password_hash"], "InitialPass123")
    assert rows[admin]["role"] == "admin" and rows[admin]["active"] == 1
