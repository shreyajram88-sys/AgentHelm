"""Accounts and sign-in sessions, kept in the workspace folder.

A forgotten password can be replaced on the server: python -m app.accounts reset EMAIL
"""

import hashlib
import re
import secrets
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass
from functools import cache
from getpass import getpass
from pathlib import Path
from threading import BoundedSemaphore
from time import time
from typing import Any

COOKIE = "agenthelm_session"
SESSION_SECONDS = 30 * 86400
MAX_ACCOUNTS = 500  # Keeps a public server's disk from being filled by sign-ups.
_TABLES = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL UNIQUE, password TEXT NOT NULL,
    owner INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY, account INTEGER NOT NULL, expires REAL NOT NULL);
"""
# Each check needs 32 MB on purpose, to make guessing costly, so only two run at a time.
_hashing = BoundedSemaphore(2)


class EmailTaken(ValueError):
    """The email already has an account."""


class SignUpClosed(RuntimeError):
    """No more accounts may be made."""


@dataclass(frozen=True)
class Account:
    id: int
    email: str
    owner: bool


def _clean_email(email: str) -> str:
    return email.strip().casefold()


def _hash(password: str, salt: bytes) -> str:
    with _hashing:
        key = hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26)
    return f"{salt.hex()}${key.hex()}"


def _matches(password: str, stored: str) -> bool:
    salt = bytes.fromhex(stored.split("$")[0])
    return secrets.compare_digest(_hash(password, salt), stored)


@cache
def _nobody() -> str:
    """Checked when an email is unknown, so that the reply takes as long as for a known one."""
    return _hash(secrets.token_hex(), secrets.token_bytes(16))


def _check_password(password: str, email: str) -> None:
    if not 8 <= len(password) <= 200:
        raise ValueError("Use a password of 8 to 200 characters.")
    if password.casefold() == email:
        raise ValueError("Use a password that is not your email.")


def _token_key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Accounts:
    def __init__(self, folder: str | Path) -> None:
        self.path = Path(folder) / "accounts.db"

    def _database(self) -> Any:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        database = sqlite3.connect(self.path, isolation_level=None)
        database.row_factory = sqlite3.Row
        database.executescript(_TABLES)
        return closing(database)

    def _one(self, query: str, *values: Any) -> sqlite3.Row | None:
        if not self.path.is_file():
            return None  # Looking for an account creates nothing.
        with self._database() as database:
            return database.execute(query, values).fetchone()

    def _change(self, query: str, *values: Any) -> int:
        with self._database() as database:
            return database.execute(query, values).rowcount

    def count(self) -> int:
        row = self._one("SELECT COUNT(*) FROM accounts")
        return row[0] if row else 0

    def create(self, email: str, password: str) -> Account:
        email = _clean_email(email)
        if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s.]+", email):
            raise ValueError("Enter a full email address, such as name@example.com.")
        _check_password(password, email)
        if self.count() >= MAX_ACCOUNTS:
            raise SignUpClosed("This server has no room for more accounts.")
        stored = _hash(password, secrets.token_bytes(16))
        try:
            with self._database() as database:
                number = database.execute(
                    "INSERT INTO accounts (email, password, created) VALUES (?, ?, ?)",
                    (email, stored, time()),
                ).lastrowid
        except sqlite3.IntegrityError as exc:
            raise EmailTaken("That email already has an account. Sign in instead.") from exc
        return Account(number, email, owner=False)

    def check(self, email: str, password: str) -> Account | None:
        """Return the account if the password is right."""
        row = self._one("SELECT * FROM accounts WHERE email = ?", _clean_email(email))
        right = _matches(password[:1000], row["password"] if row else _nobody())
        return Account(row["id"], row["email"], bool(row["owner"])) if row and right else None

    def open_session(self, account: Account) -> str:
        token = secrets.token_urlsafe(32)
        self._change("DELETE FROM sessions WHERE expires < ?", time())
        self._change(
            "INSERT INTO sessions VALUES (?, ?, ?)",
            _token_key(token),
            account.id,
            time() + SESSION_SECONDS,
        )
        return token

    def signed_in(self, token: str | None) -> Account | None:
        row = token and self._one(
            "SELECT accounts.* FROM sessions JOIN accounts ON accounts.id = sessions.account "
            "WHERE token = ? AND expires > ?",
            _token_key(token),
            time(),
        )
        return Account(row["id"], row["email"], bool(row["owner"])) if row else None

    def close_session(self, token: str) -> None:
        self._change("DELETE FROM sessions WHERE token = ?", _token_key(token))

    def reset_password(self, email: str, password: str) -> bool:
        """Set a new password and end every session of the account."""
        email = _clean_email(email)
        _check_password(password, email)
        row = self._one("SELECT id FROM accounts WHERE email = ?", email)
        if row is None:
            return False
        stored = _hash(password, secrets.token_bytes(16))
        self._change("UPDATE accounts SET password = ? WHERE id = ?", stored, row["id"])
        self._change("DELETE FROM sessions WHERE account = ?", row["id"])
        return True

    def claim(self, account: Account) -> None:
        """Make this account the owner if the server has none yet."""
        self._change(
            "UPDATE accounts SET owner = 1 "
            "WHERE id = ? AND NOT EXISTS (SELECT 1 FROM accounts WHERE owner = 1)",
            account.id,
        )

    def make_owner(self, account: Account) -> None:
        self._change("UPDATE accounts SET owner = 1 WHERE id = ?", account.id)

    def delete(self, account: Account) -> None:
        self._change("DELETE FROM sessions WHERE account = ?", account.id)
        self._change("DELETE FROM accounts WHERE id = ?", account.id)


def main(arguments: list[str]) -> None:
    from app.config import get_settings

    if len(arguments) != 2 or arguments[0] != "reset":
        sys.exit(__doc__)
    try:
        found = Accounts(get_settings().workspace_dir).reset_password(
            arguments[1], getpass("New password: ")
        )
    except ValueError as exc:
        sys.exit(str(exc))
    print("The password was changed." if found else "No account has that email.")


if __name__ == "__main__":
    main(sys.argv[1:])
