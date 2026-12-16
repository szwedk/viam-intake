"""Temporary loopback and account fixtures only. Never open the real station."""
from contextlib import redirect_stdout
import http.client
import io
import json
from pathlib import Path
import stat
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import accounts
import app
import station


PROFILE = {"name": "Test Operator", "station": "Demo station", "email": "operator@example.invalid",
           "user": "technician", "key": "receiving_key"}
PASSWORD = "An isolated test password."
REGISTRATION = {**PROFILE, "password": PASSWORD}
LOGIN = {"email": PROFILE["email"], "password": PASSWORD}


class AccountTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "local"
        station.init(self.root)
        self.account = self.root / "operator.json"
        self.server = app.Server(("127.0.0.1", 0), app.Handler)
        with patch.object(app, "checked", return_value=b"fixture"):
            self.console = self.server.console = app.Console(self.root)
        self.port = self.server.server_port
        self.bootstrap = self.console.token
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)
        mock = patch.object(station, "run_remote", side_effect=AssertionError("No SSH in account tests"))
        self.addCleanup(mock.stop)
        self.ssh = mock.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)

    def request(self, endpoint, data=None, token=None, status=200, *, port=None, origin=None):
        port = port or self.port
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        headers = {"Content-Type": "application/json", "Origin": origin or f"http://127.0.0.1:{port}"}
        if token is not None:
            headers["X-Intake-Session"] = token
        try:
            if data is None:
                connection.request("GET", endpoint, headers=headers)
            else:
                connection.request("POST", endpoint, json.dumps(data), headers)
            response = connection.getresponse()
            wire = response.read()
            self.assertEqual(response.status, status, endpoint)
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertNotIn(PASSWORD.encode(), wire)
            self.assertNotIn(self.bootstrap.encode(), wire)
            return json.loads(wire)
        finally:
            connection.close()

    def register(self):
        result = self.request("/api/register", REGISTRATION, self.bootstrap)
        self.assertEqual(set(result), {"token", "profile"})
        self.assertEqual(result["profile"], PROFILE)
        return result["token"]

    def test_quit_responds_before_stopping_the_server(self):
        token = self.register()
        events = []
        stopped = threading.Event()
        send = app.Handler.send_body

        def record_reply(handler, data, *args, **kwargs):
            send(handler, data, *args, **kwargs)
            events.append("sent")

        def record_shutdown():
            events.append("shutdown")
            stopped.set()

        with patch.object(self.server, "shutdown", side_effect=record_shutdown), patch.object(
                app.Handler, "send_body", record_reply):
            self.assertEqual(self.request("/api/quit", {}, token), {"closed": True})
            self.assertTrue(stopped.wait(3))
        self.assertEqual(events, ["sent", "shutdown"])

    def test_loopback_startup_never_waits_for_network_name_resolution(self):
        with patch('socket.getfqdn', side_effect=AssertionError('Unexpected DNS lookup')):
            with app.Server(('127.0.0.1', 0), app.Handler) as server:
                self.assertEqual(server.server_name, '127.0.0.1')
                self.assertGreater(server.server_port, 0)
            with self.assertRaisesRegex(ValueError, 'local connections'):
                app.Server(('0.0.0.0', 0), app.Handler)

    def test_bootstrap_is_required_and_never_authorizes_a_job(self):
        self.assertFalse(self.request("/health")["registered"])
        for token in (None, "wrong", self.bootstrap):
            for path in ("me", "profile", "queue", "probe", "approve", "card", "quit", "logout"):
                self.request("/api/" + path, {}, token, 403)
        self.request("/api/register", REGISTRATION, status=403)
        self.request("/api/register", REGISTRATION, "wrong", 403)
        self.request("/api/register", REGISTRATION, self.bootstrap, 403, origin="https://elsewhere.invalid")
        self.assertFalse(self.account.exists())
        token = self.register()
        self.assertNotEqual(token, self.bootstrap)
        self.request("/api/register", REGISTRATION, self.bootstrap, 409)
        self.request("/api/queue", {}, self.bootstrap, 403)
        self.request("/api/login", LOGIN, status=403, origin="https://elsewhere.invalid")
        health = self.request("/health")
        self.assertTrue(health["registered"])
        self.assertEqual(set(health), {"challenge", "version", "registered", "station"})
        for value in [*PROFILE.values(), token]:
            self.assertNotIn(value, json.dumps(health))
        for path in ("/operator.json", "/setup.html", "/dashboard.json"):
            self.request(path, status=404)
        self.ssh.assert_not_called()

    def test_private_salted_storage_and_atomic_profile_edit(self):
        token = self.register()
        self.assertEqual(stat.S_IMODE(self.account.stat().st_mode), 0o600)
        text = self.account.read_text()
        self.assertNotIn(PASSWORD, text)
        self.assertNotIn(token, text)
        stored = json.loads(text)
        self.assertEqual(len(bytes.fromhex(stored["salt"])), 16)
        self.assertEqual(len(bytes.fromhex(stored["scrypt"])), 32)
        another = self.root.parent / "other"
        station.init(another)
        accounts.Accounts(another).register(REGISTRATION, "boot", "boot")
        second = json.loads((another / "operator.json").read_text())
        self.assertNotEqual(stored["salt"], second["salt"])
        self.assertNotEqual(stored["scrypt"], second["scrypt"])
        changed = dict(PROFILE, name="New Operator", station="Bench B", email="new@example.invalid",
                       key="key_b", user="tech2")
        self.assertEqual(self.request("/api/profile", changed, token), {"profile": changed})
        self.assertEqual(self.request("/api/me", {}, token), {"profile": changed})
        self.assertEqual(stat.S_IMODE(self.account.stat().st_mode), 0o600)
        self.assertEqual(json.loads(self.account.read_text())["scrypt"], stored["scrypt"])
        self.request("/api/logout", {}, token)
        self.request("/api/login", LOGIN, status=401)
        signed_in = self.request("/api/login", dict(LOGIN, email=changed["email"].upper()))
        self.assertEqual(signed_in["profile"], changed)
        self.assertNotEqual(token, signed_in["token"])
        with self.assertRaises(accounts.AccountError):
            accounts.Accounts(self.root).authorize(signed_in["token"])

    def test_new_login_logout_expiry_and_pending_probe_binding(self):
        token = self.register()
        self.console.pending["stale"] = (time.monotonic() + 30, {}, [], self.console.accounts.authorize(token))
        next_token = self.request("/api/login", LOGIN)["token"]
        self.request("/api/me", {}, token, 403)
        self.request("/api/approve", {"probe": "stale"}, next_token, 409)
        self.console.pending["test"] = (0, {}, [], b"")
        self.assertTrue(self.request("/api/logout", {}, next_token)["signed_out"])
        self.assertFalse(self.console.pending)
        self.request("/api/queue", {}, next_token, 403)
        fresh = self.request("/api/login", LOGIN)["token"]
        self.console.accounts.expires = time.monotonic() - 1
        self.request("/api/me", {}, fresh, 403)
        self.request("/api/approve", {}, fresh, 403)
        self.assertFalse(list((self.root / "inbox").iterdir()))

    def test_rejection_and_rolling_throttle(self):
        self.register()
        wrong = {**LOGIN, "password": "this is not the password"}
        for _ in range(accounts.MAX_FAILURES):
            self.request("/api/login", wrong, status=401)
        with patch.object(accounts, "password_hash", side_effect=AssertionError("throttle before scrypt")):
            self.request("/api/login", LOGIN, status=429)
        failures = self.console.accounts.failures
        for index in range(len(failures)):
            failures[index] -= accounts.LOGIN_WINDOW + 1
        self.assertIn("token", self.request("/api/login", LOGIN))
        self.assertFalse(failures)

    def test_profile_shape_and_unsafe_file_handling(self):
        for change in ({"name": ""}, {"station": "bad\nvalue"}, {"email": "no-domain"},
                       {"key": "../outside"}, {"key": "/id"}, {"user": "not@ssh"},
                       {"password": "short"}, {"password": " " * 20}, {"password": []},
                       {"extra": "unknown"}):
            self.request("/api/register", {**REGISTRATION, **change}, self.bootstrap, 400)
        minimal = {k: v for k, v in REGISTRATION.items() if k not in ("user", "key")}
        result = self.request("/api/register", minimal, self.bootstrap)
        self.assertEqual((result["profile"]["user"], result["profile"]["key"]), ("", ""))
        token = result["token"]
        self.request("/api/profile", REGISTRATION, token, 400)
        self.request("/api/profile", dict(PROFILE, key="dir/key"), token, 400)
        self.account.chmod(0o644)
        self.request("/api/login", LOGIN, status=409)
        self.request("/api/profile", PROFILE, token, 409)
        self.account.unlink()
        target = self.root / "unrelated"
        station.publish(target, "unchanged")
        self.account.symlink_to(target)
        self.request("/api/register", REGISTRATION, self.bootstrap, 409)
        self.request("/api/login", LOGIN, status=409)
        self.request("/api/profile", PROFILE, token, 409)
        self.assertEqual(target.read_text(), "unchanged")

    def test_private_first_use_link_and_returning_launch(self):
        root = self.root.parent / "ephemeral"
        launch_record = root / "dashboard.json"
        setup = root / "setup.html"
        for first_use in (True, False):
            with (patch.object(app, "checked", return_value=b"fixture"),
                  patch.object(app.webbrowser, "open") as browser,
                  redirect_stdout(io.StringIO()) as logs):
                runner = threading.Thread(target=app.start, args=(root, 0, False), daemon=True)
                runner.start()
                deadline = time.monotonic() + 5
                while not launch_record.exists() and runner.is_alive() and time.monotonic() < deadline:
                    time.sleep(.01)
                record = json.loads(launch_record.read_text())
                self.assertEqual(stat.S_IMODE(launch_record.stat().st_mode), 0o600)
                port = urlsplit(record["url"]).port
                if first_use:
                    self.assertEqual(stat.S_IMODE(setup.stat().st_mode), 0o600)
                    self.assertIn(record["url"] + "#" + record["session"], setup.read_text())
                    auth = self.request("/api/register", REGISTRATION, record["session"], port=port)
                else:
                    self.assertFalse(setup.exists())
                    auth = self.request("/api/login", LOGIN, port=port)
                self.assertFalse(setup.exists())
                self.assertNotIn(auth["token"], launch_record.read_text())
                self.request("/api/quit", {}, auth["token"], port=port)
                runner.join(5)
                self.assertFalse(runner.is_alive())
                self.assertFalse(launch_record.exists())
                browser.assert_not_called()
                self.assertNotIn(record["session"], logs.getvalue())
                self.assertNotIn(auth["token"], logs.getvalue())


if __name__ == "__main__":
    unittest.main()
