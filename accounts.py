"""One local operator per private station. Browser sessions never go to disk."""
from collections import deque
import contextlib
import hashlib
import json
import os
import re
import secrets
import stat
import tempfile
import threading
import time
import unicodedata

import station


class AccountError(Exception):
    """A fixed user-facing message and HTTP status. Never include request values."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


PROFILE_FIELDS = {"name", "email", "station", "user", "key"}
SESSION_SECONDS = 8 * 60 * 60
LOGIN_WINDOW = 60
MAX_FAILURES = 5


def clean_profile(fields):
    if (not isinstance(fields, dict) or not {"name", "email", "station"} <= fields.keys()
            or not fields.keys() <= PROFILE_FIELDS or not all(isinstance(v, str) for v in fields.values())):
        raise AccountError("Enter your name, email and station name.")
    profile = {k: fields.get(k, "").strip() for k in PROFILE_FIELDS}
    for key in ("name", "station"):
        value = profile[key]
        if not 1 <= len(value) <= 80 or any(unicodedata.category(c).startswith("C") for c in value):
            raise AccountError("Name and station must each contain 1 to 80 printable characters.")
    email = profile["email"].lower()
    if (len(email) > 254 or not re.fullmatch(
            r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[a-z0-9-]+(?:\.[a-z0-9-]+)+", email)
            or any(label.startswith("-") or label.endswith("-") or len(label) > 63
                   for label in email.split("@")[1].split("."))):
        raise AccountError("Enter a valid email address.")
    profile["email"] = email
    if profile["user"] and not re.fullmatch(r"[a-z_][a-z0-9_.-]{0,31}", profile["user"]):
        raise AccountError("Enter a valid SSH username or leave it blank.")
    if profile["key"] and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,100}", profile["key"]):
        raise AccountError("Enter only the SSH key filename or leave it blank.")
    return profile


def password_hash(password, salt):
    # Record format 1 fixes the cost and output size. Limit concurrent work with the account lock.
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**17, r=8, p=1,
                          maxmem=256 * 1024**2, dklen=32).hex()


class Accounts:
    def __init__(self, root):
        station.private(root, directory=True)
        self.path = root / "operator.json"
        self.setup = root / "setup.html"
        self.lock = threading.RLock()
        self.failures = deque()
        self.session_hash = None
        self.expires = 0

    @property
    def registered(self):
        return os.path.lexists(self.path)

    def _read(self):
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                st = os.fstat(fd)
                if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid()
                        or stat.S_IMODE(st.st_mode) != 0o600 or st.st_nlink != 1 or st.st_size > 16384):
                    raise ValueError
                data = json.loads(stream.read(16385))
            if (not isinstance(data, dict) or data.get("version") != 1
                    or not re.fullmatch(r"[0-9a-f]{32}", data["salt"])
                    or not re.fullmatch(r"[0-9a-f]{64}", data["scrypt"])
                    or clean_profile(data["profile"]) != data["profile"]):
                raise ValueError
            return data
        except (KeyError, ValueError, TypeError, OSError, RecursionError, AccountError):
            raise AccountError("Check the local operator file and its private permissions.", 409) from None

    def _start_session(self, profile):
        token = secrets.token_urlsafe(32)
        self.session_hash = hashlib.sha256(token.encode()).digest()
        self.expires = time.monotonic() + SESSION_SECONDS
        self.failures.clear()
        return {"token": token, "profile": profile}

    def register(self, fields, presented, bootstrap):
        with self.lock:
            if self.registered:
                raise AccountError("This station already has an operator. Sign in instead.", 409)
            if not presented or not secrets.compare_digest(presented.encode(), bootstrap.encode()):
                raise AccountError("Open the setup link on this computer to create the first profile.", 403)
            password = fields.get("password")
            if not isinstance(password, str) or not 12 <= len(password) <= 256 or not password.strip():
                raise AccountError("Use a local password of 12 to 256 characters.")
            profile = clean_profile({k: v for k, v in fields.items() if k != "password"})
            salt = secrets.token_hex(16)
            record = {"version": 1, "profile": profile, "salt": salt, "scrypt": password_hash(password, salt)}
            try:
                station.publish(self.path, json.dumps(record) + "\n")
            except FileExistsError:
                raise AccountError("This station already has an operator. Sign in instead.", 409) from None
            # An old link cannot register another account even if the filesystem prevents cleanup.
            with contextlib.suppress(OSError):
                self.setup.unlink(missing_ok=True)
            return self._start_session(profile)

    def login(self, fields):
        with self.lock:
            now = time.monotonic()
            while self.failures and now - self.failures[0] >= LOGIN_WINDOW:
                self.failures.popleft()
            if len(self.failures) >= MAX_FAILURES:
                raise AccountError("Too many sign-in attempts. Wait one minute and try again.", 429)
            if (fields.keys() != {"email", "password"} or not all(isinstance(v, str) for v in fields.values())
                    or len(fields["email"]) > 254 or len(fields["password"]) > 256):
                raise AccountError("Enter your local email and password.")
            if not self.registered:
                raise AccountError("Open the setup link to register this station first.", 409)
            record = self._read()
            candidate = password_hash(fields["password"], record["salt"])
            if (not secrets.compare_digest(candidate, record["scrypt"])
                    or fields["email"].strip().lower() != record["profile"]["email"]):
                self.failures.append(now)
                raise AccountError("Email or local password is incorrect.", 401)
            return self._start_session(record["profile"])

    def authorize(self, token):
        """Return the session digest to bind a pending probe to the operator's current login."""
        with self.lock:
            if (not token or self.session_hash is None or time.monotonic() >= self.expires
                    or not secrets.compare_digest(hashlib.sha256(token.encode()).digest(), self.session_hash)):
                raise AccountError("Sign in to unlock this station.", 403)
            return self.session_hash

    def profile(self, token, fields=None):
        with self.lock:
            self.authorize(token)
            record = self._read()
            if fields is not None:
                if not {"name", "email", "station"} <= fields.keys():
                    raise AccountError("Enter your name, email and station name.")
                record["profile"] = clean_profile({**record["profile"], **fields})
                # Create a private file on the same filesystem for atomic replacement.
                with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as output:
                    temp = output.name
                    try:
                        os.fchmod(output.fileno(), 0o600)
                        output.write((json.dumps(record) + "\n").encode())
                        output.flush()
                        os.fsync(output.fileno())
                        os.replace(temp, self.path)
                    finally:
                        with contextlib.suppress(FileNotFoundError):
                            os.unlink(temp)
            return {"profile": record["profile"]}

    def logout(self, token):
        with self.lock:
            self.authorize(token)
            self.session_hash = None
            self.expires = 0
            return {"signed_out": True}
