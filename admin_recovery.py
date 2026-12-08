import getpass
import sqlite3
import re
import secrets
import socket
import time
from security import generate_password_hash
import storage


def list_admins():
    if not storage.DB_PATH.is_file():
        return []
    with storage.session() as db:
        return [dict(row) for row in db.execute(
            "SELECT email, name, active FROM users WHERE role='admin' ORDER BY id"
        )]


def reset_admin_password(email, password):
    if not storage.DB_PATH.is_file():
        raise ValueError("Database not found")
    if not 10 <= len(password) <= 256:
        raise ValueError("Password must contain 10-256 characters")
    hashed = generate_password_hash(password)
    with storage.session() as db:
        result = db.execute(
            "UPDATE users SET password_hash=? WHERE email=? AND role='admin' AND active=1",
            (hashed, email.strip().lower()),
        )
        if result.rowcount != 1:
            raise ValueError("Admin account not found")


def _backup_database(backup):
    target = sqlite3.connect(str(backup))
    try:
        source = sqlite3.connect(str(storage.DB_PATH))
        try:
            source.backup(target)
        finally:
            source.close()
    finally:
        target.close()


def _retire_admins(db):
    old_ids = [row["id"] for row in db.execute(
        "SELECT id FROM users WHERE role='admin' AND "
        "(active!=0 OR email NOT LIKE 'retired-admin-%@archive.invalid')"
    )]
    deleted = archived = 0
    for uid in old_ids:
        try:
            db.execute("DELETE FROM users WHERE id=?", (uid,))
            deleted += 1
        except sqlite3.IntegrityError:
            db.execute(
                "UPDATE users SET active=0, email=?, password_hash=? WHERE id=?",
                (f"retired-admin-{uid}-{secrets.token_hex(8)}@archive.invalid",
                 generate_password_hash(secrets.token_urlsafe(32)), uid),
            )
            archived += 1
    return deleted, archived


def clear_admins():
    storage.init_db()
    with storage.session() as db:
        db.execute("BEGIN IMMEDIATE")
        if not storage.has_admin(db):
            return 0, 0, None
        backup = storage.DB_PATH.with_name(f"admin-backup-{time.time_ns()}.sqlite3")
        _backup_database(backup)
        deleted, archived = _retire_admins(db)
        if storage.has_admin(db):
            raise RuntimeError("Admin reset incomplete")
    return deleted, archived, backup


def reset_once():
    marker = storage.ROOT / "data" / "RESET_ADMIN_ONCE"
    if not marker.is_file():
        return 0
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(1)
            if probe.connect_ex(("127.0.0.1", 5000)) == 0:
                print("Close the running StreamGuard server (or restart Windows), then run START_ALL again.")
                return 1
        if storage.DB_PATH.is_file():
            with storage.session() as db:
                if storage.has_admin(db):
                    if input("Remove old Admin accounts and reopen setup? Type RESET: ").strip() != "RESET":
                        print("Cancelled. No account changed.")
                        return 1
        deleted, archived, backup = clear_admins()
        marker.unlink()
        print(f"Old Admins removed: {deleted}; disabled for history: {archived}")
        if backup:
            print(f"Local backup: {backup}")
        print("Create your new Admin on the website.")
        return 0
    except (ValueError, sqlite3.Error, OSError, RuntimeError, EOFError, KeyboardInterrupt) as exc:
        print("Admin reset cancelled or failed:", exc)
        return 1


def replace_admin(email, password, name):
    email = email.strip().lower()
    name = name.strip()
    if len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise ValueError("Invalid email")
    if not 1 <= len(name) <= 100:
        raise ValueError("Name must contain 1-100 characters")
    if not 10 <= len(password) <= 256:
        raise ValueError("Password must contain 10-256 characters")
    storage.init_db()
    new_hash = generate_password_hash(password)
    backup = storage.DB_PATH.with_name(f"admin-backup-{time.time_ns()}.sqlite3")
    with storage.session() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM users WHERE email=? AND role!='admin'", (email,)).fetchone():
            raise ValueError("Email belongs to a Customer or Seller")
        _backup_database(backup)
        deleted, archived = _retire_admins(db)
        uid = db.execute(
            "INSERT INTO users(email,password_hash,name,role,created_at) VALUES(?,?,?,'admin',?)",
            (email, new_hash, name, time.time_ns()),
        ).lastrowid
    return uid, deleted, archived, backup


def replace_main():
    try:
        print("Stop any running StreamGuard website before replacing the Admin.")
        if input("Replace old Admin accounts? Type REPLACE to confirm: ").strip() != "REPLACE":
            print("Cancelled. No account changed.")
            return 0
        name = input("New Admin name: ")
        email = input("New Admin email: ")
        password = getpass.getpass("New password (10-256 characters): ")
        if password != getpass.getpass("Confirm new password: "):
            raise ValueError("Passwords do not match")
        _, deleted, archived, backup = replace_admin(email, password, name)
        print(f"New Admin created: {email.strip().lower()}")
        print(f"Old Admins deleted: {deleted}; disabled for history: {archived}")
        print(f"Local backup: {backup}")
        print("Run START_ALL.bat normally and sign in with the new Admin.")
        return 0
    except (ValueError, sqlite3.Error, OSError, EOFError, KeyboardInterrupt) as exc:
        print("Replacement cancelled or failed:", exc)
        return 1


def main():
    try:
        admins = list_admins()
        if not admins:
            print("No Admin found. Run START_ALL.bat and open /setup.")
            return 0
        print("Admin accounts:")
        for admin in admins:
            print(admin["email"], "- active" if admin["active"] else "- inactive")
        if input("Reset an Admin password? [y/N]: ").strip().lower() != "y":
            return 0
        email = input("Admin email: ").strip()
        password = getpass.getpass("New password (10-256 characters): ")
        if password != getpass.getpass("Confirm new password: "):
            raise ValueError("Passwords do not match")
        reset_admin_password(email, password)
        print("Password updated. Sign in again with the new password.")
        return 0
    except (ValueError, sqlite3.Error, OSError, EOFError, KeyboardInterrupt) as exc:
        print("Recovery cancelled or failed:", exc)
        return 1


if __name__ == "__main__":
    import sys
    raise SystemExit(reset_once() if sys.argv[1:] == ["--reset-once"] else replace_main() if sys.argv[1:] == ["--replace"] else main())
