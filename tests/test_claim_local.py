"""Synthetic customer input only. No hardware, systemd, cloud, or live keys."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import claim_local as app
import intake
import legacy_pc2


SECRET = "fixture-value-for-tests"
PART = "aabbccdd-1111-4222-8333-000000000001"
CLOUD = dict(id=PART, secret=SECRET, app_address="https://app.viam.com:443")
API = dict(id=PART, api_key=dict(id=PART, key=SECRET), app_address="https://app.viam.com")
RAW = json.dumps({"cloud": CLOUD}).encode()


class CustomerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enable(patch.object(app, "ROOT", Path(temp.name)))
        self.enable(patch.object(app.os, "geteuid", return_value=0))
        self.enable(patch.object(app.platform, "system", return_value="Linux"))
        self.arch = self.enable(patch.object(app.platform, "machine", return_value="aarch64"))
        self.host = self.enable(patch.object(app.platform, "node", return_value="unitree-g1-d-pc2"))
        self.enable(patch("subprocess.run", side_effect=AssertionError("No real commands")))
        self.original_run = app.run
        self.enable(patch.object(app, "run", side_effect=self.command))
        original = Path.lstat
        def fake_owner(path):
            st = original(path)
            return os.stat_result((*st[:4], 0, *st[5:]))
        self.enable(patch.object(Path, "lstat", fake_owner))
        self.starts = []
        self.props = {"LoadState": "loaded", "ActiveState": "inactive", "NeedDaemonReload": "no",
                      "ExecStart": "{ path=fixture ; argv[]=/opt/viam/bin/viam-agent --config /etc/viam.json ; }"}
        self.serial = b"1200000000001"
        self.expected = hashlib.sha256(self.serial).hexdigest()[:12]
        self.write("/proc/device-tree/model", b"NVIDIA Jetson Orin NX\x00")
        self.write("/proc/device-tree/serial-number", self.serial + b"\0")
        self.dest = app.local(app.CONFIG)
        self.enable(patch.dict(app.PINS))
        self.out = io.StringIO()
        self.enter(redirect_stdout(self.out))
        self.enter(redirect_stderr(self.out))

    def enter(self, context):
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def enable(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def write(self, path, data):
        target = app.local(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o644)
        return target

    def fixture(self, legacy=True):
        if legacy:
            unit = legacy_pc2.UNIT
            guard, contents = app.LEGACY, legacy_pc2.GUARD
            target = legacy_pc2.TARGET
            service = b"stock unit fixture"
            app.PINS[unit] = hashlib.sha256(service).hexdigest()
            app.local(app.CACHE + "part").mkdir(mode=0o755, parents=True)
            self.write(app.CACHE + "version_cache.json", json.dumps(dict(
                viam_agent={"current_version": "1.3.1"}, viam_server={"versions": {}, "current_version": ""}
            )).encode())
        else:
            self.arch.return_value = "x86_64"
            self.host.return_value = "unitree-H2-pc2"
            unit = str(intake.SERVICE)
            service, guard, contents = intake.AGENT_UNIT, app.STANDALONE, intake.AGENT_GUARD
            target = app.CACHE + "viam-agent-factory-x86_64"
            machine = b"abcdef0102030405abcdef0102030405\n"
            self.write("/etc/machine-id", machine)
            self.expected = hashlib.sha256(machine).hexdigest()[:12]
        self.props.update(FragmentPath=unit, DropInPaths=guard)
        self.write(unit, service)
        self.write(guard, contents)
        self.write(target, b"offline fixture")
        app.PINS[self.arch.return_value] = hashlib.sha256(b"offline fixture").hexdigest()
        app.local(app.AGENT).parent.mkdir(parents=True)
        app.local(app.AGENT).symlink_to(target)

    def command(self, *args):
        if args[0] == "nmcli":
            self.assertEqual(args[3:], ("device", "show", "eth0"))
            return {"GENERAL.TYPE": "ethernet", "IP4.ADDRESS": "192.168.123.164/24"}[args[2]]
        if args[:2] == ("systemctl", "show"):
            if args[2] == "viam-server.service":
                return "not-found"
            return self.props[args[3].split("=")[1]]
        self.assertEqual(args, ("systemctl", "start", "viam-agent.service"))
        self.assertTrue(self.dest.is_file())
        self.assertEqual(self.dest.stat().st_mode & 0o777, 0o600)
        self.starts.append(args)
        self.props["ActiveState"] = "active"
        return ""

    def test_customer_secrets_are_private_and_never_replaced(self):
        self.fixture()
        app.claim(self.expected, io.BytesIO(RAW))
        self.assertEqual(json.loads(self.dest.read_bytes()), {"cloud": CLOUD})
        self.assertIn("Live separately", self.out.getvalue())
        for private in (SECRET, PART, self.serial.decode()):
            self.assertNotIn(private, self.out.getvalue())
        again = io.BytesIO(json.dumps(API).encode())
        with self.assertRaises(app.Stop):
            app.claim(self.expected, again)
        self.assertEqual(again.tell(), 0)
        self.assertEqual(len(self.starts), 1)
        self.assertEqual(json.loads(self.dest.read_bytes()), {"cloud": CLOUD})

    def test_agent_only_machine_accepts_bare_api_key_credentials(self):
        self.fixture(legacy=False)
        app.claim(self.expected, io.BytesIO(json.dumps(API).encode()))
        self.assertEqual(json.loads(self.dest.read_bytes()), {"cloud": API})
        self.assertEqual(len(self.starts), 1)
        self.assertNotIn(SECRET, self.out.getvalue())

    def test_cloud_export_with_both_credentials_preserves_each_value_privately(self):
        self.fixture()
        both = dict(API, secret="distinct-legacy-fixture-value")
        payload = json.dumps({"cloud": both}, indent=2).encode()
        app.claim(self.expected, io.BytesIO(payload))
        self.assertEqual(json.loads(self.dest.read_bytes()), {"cloud": both})
        self.assertEqual(self.dest.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(self.starts), 1)
        for private in (both["secret"], both["api_key"]["key"], PART):
            self.assertNotIn(private, self.out.getvalue())

    def test_empty_optional_fields_require_a_complete_alternative(self):
        for supplied, expected in ((dict(API, secret=""), API), (dict(API, secret=None), API),
                                   (dict(CLOUD, api_key=None), CLOUD)):
            raw = json.dumps({"cloud": supplied}).encode()
            self.assertEqual(json.loads(app.credentials(raw)), {"cloud": expected})
        for supplied in (dict(CLOUD, secret="", api_key=None), dict(API, secret=None, api_key=None),
                         dict(CLOUD, api_key={}), dict(CLOUD, api_key=""),
                         dict(CLOUD, api_key=dict(id=PART, key="")),
                         dict(CLOUD, api_key=dict(id=PART, key=SECRET, extra=True)),
                         dict(API, secret=False), dict(API, secret="malformed\n"), dict(API, secret=SECRET, extra=1)):
            with self.assertRaises(app.Stop):
                app.credentials(json.dumps(supplied).encode())

    def test_invalid_or_ambiguous_credentials_never_print_raw_data(self):
        values = [dict(CLOUD, app_address=x) for x in
                  ("http://app.viam.com", "https://app.viam.com.invalid", "https://app.viam.com:8443",
                   "https://app.viam.com@other.invalid", "https://app.viam.com/path")]
        values += [dict(CLOUD, id="bad"), dict(CLOUD, secret=""), dict(CLOUD, secret=SECRET + "\n"),
                   dict(CLOUD, secret="X" * 1025), dict(CLOUD, api_key=dict(id=PART)),
                   dict(API, api_key={"id": PART}), dict(API, api_key=dict(API["api_key"], extra="bad")),
                   dict(cloud=CLOUD, modules=[{}]), dict(cloud=CLOUD, network={}), dict(CLOUD, processes=[])]
        invalid = [json.dumps(value).encode() for value in values]
        invalid += [b'{"cloud":{},"cloud":' + json.dumps(CLOUD).encode() + b'}',
                    SECRET.encode() + RAW, RAW + RAW, RAW + b" " * app.LIMIT, b"\xff"]
        for data in invalid:
            with self.assertRaises(app.Stop) as exc:
                app.credentials(data)
            self.assertNotIn(SECRET, str(exc.exception))

    def test_hardware_service_or_claim_uncertainty_stops_before_input(self):
        self.fixture()
        source = io.BytesIO(RAW)
        for field, value in (("ActiveState", "active"), ("NeedDaemonReload", "yes"),
                             ("DropInPaths", app.LEGACY + " other.conf"),
                             ("ExecStart", self.props["ExecStart"].replace(" ; }", " --enable-networking ; }"))):
            with patch.dict(self.props, {field: value}), self.assertRaises(app.Stop):
                app.claim(self.expected, source)
        for name in ("/etc/viam.json.old", "/etc/viam-defaults.json", "/root/.viam/cached_cloud_config",
                     app.CACHE + "config_cache.json", app.CACHE + "part/incomplete", "/opt/viam/bin/viam-server"):
            file = self.write(name, b"unchanged")
            with self.assertRaises(app.Stop):
                app.claim(self.expected, source)
            self.assertEqual(file.read_bytes(), b"unchanged")
            file.unlink()
        with self.assertRaises(app.Stop):
            app.claim("000000000000", source)
        self.host.return_value = "unitree-g1-pc1"
        with self.assertRaises(app.Stop):
            app.claim(self.expected, source)
        self.host.return_value = "ubuntu"
        self.write(legacy_pc2.TARGET, b"changed")
        with self.assertRaises(app.Stop):
            app.claim(self.expected, source)
        self.assertEqual(source.tell(), 0)
        self.assertFalse(self.dest.exists() or self.starts)

    def test_no_clobber_race_and_failed_start_keep_existing_data(self):
        self.fixture()
        def concurrent(*args):
            self.dest.write_bytes(b"another owner")
            raise FileExistsError
        with patch.object(app.os, "link", side_effect=concurrent), self.assertRaises(FileExistsError):
            app.claim(self.expected, io.BytesIO(RAW))
        self.assertFalse(self.starts)
        self.assertEqual(self.dest.read_bytes(), b"another owner")
        self.dest.unlink()
        def fail(*args):
            if args[:2] == ("systemctl", "start"):
                raise subprocess.TimeoutExpired([], 60)
            return self.command(*args)
        with patch.object(app, "run", side_effect=fail), self.assertRaisesRegex(app.Stop, "Credentials saved"):
            app.claim(self.expected, io.BytesIO(RAW))
        self.assertEqual(json.loads(self.dest.read_bytes()), {"cloud": CLOUD})

    def test_legacy_partial_cache_must_be_a_trusted_empty_directory(self):
        self.fixture()
        partials = app.local(app.CACHE + "part")
        partials.chmod(0o777)
        with self.assertRaises(app.Stop):
            app.preflight(self.expected)
        partials.rmdir()
        other = app.local("/empty")
        other.mkdir()
        partials.symlink_to(other)
        with self.assertRaises(app.Stop):
            app.preflight(self.expected)
        self.assertFalse(self.dest.exists() or self.starts)

    def test_private_pipe_is_never_passed_to_preflight_or_service_subprocesses(self):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "inactive\n")) as run:
            # Exercise the real run helper under a fake systemctl binary.
            original = self.original_run
            self.assertEqual(original("systemctl", "show", app.SERVICE), "inactive")
            self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(run.call_args.kwargs["stderr"], subprocess.DEVNULL)

    def test_hidden_paste_restores_terminal_without_echoing_any_input(self):
        terminal = Mock()
        terminal.isatty.return_value = True
        terminal.readline.side_effect = [b"{\n", b'"cloud":' + json.dumps(CLOUD).encode() + b"\n", b"}\n", b"\n"]
        saved = [0, 0, 0, app.termios.ECHO | app.termios.ECHONL]
        with patch.object(app.termios, "tcgetattr", return_value=saved), \
                patch.object(app.termios, "tcsetattr") as set_attrs:
            self.assertEqual(json.loads(app.read_private(terminal)), {"cloud": CLOUD})
            self.assertEqual(set_attrs.call_args_list[0].args[-1][3], 0)
            self.assertEqual(set_attrs.call_args_list[-1].args[-1], saved)
        self.assertNotIn(SECRET, self.out.getvalue())


if __name__ == "__main__":
    unittest.main()
