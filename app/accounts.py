"""Accounts: signing up, logging in and staying logged in.

Passwords are stored only as salted scrypt hashes. A logged-in browser holds a random
token in a cookie, and the database keeps only a hash of it.
"""
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from pathlib import Path

from .planner import PlannerError

SESSION_SECONDS = 30 * 24 * 3600
MIN_PASSWORD = 8
TRIES, WAIT_SECONDS = 5, 60  # wrong passwords allowed before a pause
SCRYPT = dict(n=2**15, r=8, p=3, maxmem=2**27)
_failures = {}  # email -> times of recent wrong passwords


def _hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, **SCRYPT).hex()


def hash_password(password):
    if len(password) < MIN_PASSWORD:
        raise PlannerError(f"Use at least {MIN_PASSWORD} characters for the password.")
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}:{_hash(password, salt)}"


def _matches(password, stored):
    salt, wanted = stored.split(":")
    return hmac.compare_digest(_hash(password, bytes.fromhex(salt)), wanted)


def _token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def clean_email(email):
    email = email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise PlannerError("Enter an email address like name@example.com.")
    return email


def create_user(con, email, password):
    email = clean_email(email)
    stored = hash_password(password)
    con.execute("BEGIN IMMEDIATE")  # so two sign-ups at once can't both be the first
    first = con.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    try:
        user = con.execute("INSERT INTO users (email, password_hash) VALUES (?,?)", (email, stored)).lastrowid
    except sqlite3.IntegrityError:
        raise PlannerError("There is already an account with that email. Log in instead.") from None
    if first:  # plans made before accounts existed belong to whoever was using the app
        con.execute("UPDATE meal_plans SET user_id = ? WHERE user_id IS NULL", (user,))
    return user


def check_password(con, email, password):
    email = email.strip().lower()
    now = time.monotonic()
    recent = [t for t in _failures.get(email, []) if now - t < WAIT_SECONDS]
    if len(recent) >= TRIES:
        raise PlannerError("Too many wrong passwords. Wait a minute, then try again.")
    row = con.execute("SELECT id, password_hash FROM users WHERE email = ?", (email,)).fetchone()
    # An unknown email takes as long as a wrong password, so the time taken gives nothing away.
    good = _matches(password, row["password_hash"] if row else f"{'00' * 16}:{'00' * 64}")
    if not (row and good):
        if len(_failures) > 10000:
            _failures.clear()
        _failures[email] = [*recent, now]
        raise PlannerError("That email and password don't match an account.")
    _failures.pop(email, None)
    return row["id"]


def set_password(con, email, password):
    """Change a password and log that account out everywhere."""
    row = con.execute("SELECT id FROM users WHERE email = ?", (clean_email(email),)).fetchone()
    if not row:
        raise PlannerError("There is no account with that email.")
    con.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(password), row["id"]))
    con.execute("DELETE FROM sessions WHERE user_id = ?", (row["id"],))


def start_session(con, user):
    token = secrets.token_urlsafe(32)
    con.execute("DELETE FROM sessions WHERE expires_at < ?", (int(time.time()),))
    con.execute("INSERT INTO sessions VALUES (?,?,?)", (_token_hash(token), user, int(time.time()) + SESSION_SECONDS))
    return token


def end_session(con, token):
    if token:
        con.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


def find_user(con, token):
    if not token:
        return None
    row = con.execute("SELECT user_id FROM sessions WHERE token_hash = ? AND expires_at > ?",
                      (_token_hash(token), int(time.time()))).fetchone()
    return row["user_id"] if row else None


def profile(con, user):
    return dict(con.execute("SELECT email, people FROM users WHERE id = ?", (user,)).fetchone())


def set_people(con, user, people):
    con.execute("UPDATE users SET people = ? WHERE id = ?", (people, user))


def upgrade_database(path):
    """Add accounts to a planner.db made by an older version. The old file is copied first."""
    path = Path(path)
    if not path.exists():
        return
    con = sqlite3.connect(path, isolation_level=None)
    try:
        columns = [r[1] for r in con.execute("PRAGMA table_info(meal_plans)")]
        if not columns or "user_id" in columns:
            return
        backup = sqlite3.connect(path.with_name("planner-before-accounts.db"))
        con.backup(backup)
        backup.close()
        schema = (Path(__file__).parent.parent / "schema.sql").read_text(encoding="utf-8")
        make = {name: re.search(rf"CREATE TABLE {name} \(.*?\n\);", schema, re.S)[0] for name in ("users", "sessions", "meal_plans")}
        con.execute("PRAGMA foreign_keys = OFF")  # or replacing meal_plans would delete the meals in it
        con.execute("BEGIN IMMEDIATE")
        try:
            con.execute(make["users"])
            con.execute(make["sessions"])
            con.execute(make["meal_plans"].replace("TABLE meal_plans", "TABLE new_plans"))
            con.execute("INSERT INTO new_plans (id, week_start, budget) SELECT id, week_start, budget FROM meal_plans")
            con.execute("DROP TABLE meal_plans")
            con.execute("ALTER TABLE new_plans RENAME TO meal_plans")
            if con.execute("PRAGMA foreign_key_check").fetchone():
                raise RuntimeError("The saved plans could not be upgraded. Nothing was changed.")
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
    finally:
        con.close()
