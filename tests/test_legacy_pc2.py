"""Run legacy service checks against a disposable filesystem and simulated systemd."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import legacy_pc2 as legacy


class LegacyPC2Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enable(patch.object(legacy, "ROOT", self.root))
        self.enable(patch("legacy_pc2.platform.system", return_value="Linux"))
        self.enable(patch("legacy_pc2.platform.machine", return_value="aarch64"))
        self.enable(patch("legacy_pc2.platform.node", return_value="g1-d-pc2"))
        self.enable(patch("legacy_pc2.os.geteuid", return_value=0))
        original = Path.lstat
        def fake_owner(path):
            st = original(path)
            return os.stat_result((*st[:4], 0, *st[5:]))
        self.enable(patch.object(Path, "lstat", fake_owner))
        self.enable(patch("legacy_pc2.subprocess.run", side_effect=AssertionError("No subprocess")))
        self.enable(patch.object(legacy, "run", side_effect=self.command))
        self.active, self.drops = "activating", ""
        self.nm = {"GENERAL.TYPE": "ethernet", "IP4.ADDRESS": "192.168.123.164/24", "VERSION": "1.22.10"}
        self.props = {"FragmentPath": legacy.UNIT, "LoadState": "loaded"}
        self.actions = []
        serial = b"1200000000001"
        self.device = hashlib.sha256(serial).hexdigest()[:12]
        self.write("/proc/device-tree/model", b"NVIDIA Jetson Orin NX\0")
        self.write("/proc/device-tree/serial-number", serial + b"\0")
        self.write(legacy.UNIT, b"stock unit")
        self.write(legacy.TARGET, b"stock agent")
        self.enable(patch.object(legacy, "UNIT_SHA", hashlib.sha256(b"stock unit").hexdigest()))
        self.enable(patch.object(legacy, "AGENT_SHA", hashlib.sha256(b"stock agent").hexdigest()))
        legacy.local(legacy.AGENT).parent.mkdir()
        legacy.local(legacy.AGENT).symlink_to(legacy.TARGET)
        self.dest = legacy.local(legacy.WAIT)

    def enable(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def write(self, path, data):
        target = legacy.local(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o644)
        return target

    def command(self, *args):
        if args[0] == "nmcli":
            self.assertEqual(args[3:], ("general",) if args[2] == "VERSION" else ("device", "show", "eth0"))
            return self.nm[args[2]]
        if args[:2] == ("systemctl", "show"):
            if args[2] == "viam-server.service":
                return "not-found"
            self.assertEqual(args[2], legacy.NAME)
            command = legacy.COMMAND if self.drops else legacy.STOCK
            fields = {"ActiveState": self.active, "DropInPaths": self.drops,
                      "ExecStart": "{ path=fixture ; argv[]=" + command + " ; ignore_errors=no ; }",
                      **self.props}
            return fields[args[3].split("=")[1]]
        self.actions.append(args)
        if args == ("systemctl", "stop", "viam-agent.service"):
            self.assertEqual(self.dest.read_bytes(), legacy.GUARD)
            self.active = "inactive"
        elif args == ("systemctl", "daemon-reload"):
            self.drops = legacy.WAIT
        else:
            self.fail("Unexpected system operation")
        return ""

    def test_only_guard_is_created_and_only_agent_stops_once(self):
        self.assertEqual(legacy.guard(self.device), "guarded")
        self.assertEqual(self.dest.read_text(),
                         "[Unit]\nConditionFileNotEmpty=/etc/viam.json\n\n[Service]\nExecStart=\n"
                         "ExecStart=/opt/viam/bin/viam-agent --config /etc/viam.json\n")
        self.assertEqual(self.dest.stat().st_mode & 0o777, 0o644)
        self.assertEqual(list(self.dest.parent.iterdir()), [self.dest])
        self.assertEqual(legacy.guard(self.device), "already-guarded")
        self.assertEqual(self.actions, [("systemctl", "stop", "viam-agent.service"),
                                        ("systemctl", "daemon-reload")])
        self.assertEqual(legacy.local(legacy.UNIT).read_bytes(), b"stock unit")
        self.assertEqual(legacy.local(legacy.TARGET).read_bytes(), b"stock agent")
        self.assertEqual(os.readlink(legacy.local(legacy.AGENT)), legacy.TARGET)

    def test_wrong_computer_or_supported_network_manager_never_writes(self):
        with self.assertRaises(ValueError):
            legacy.guard("000000000000")
        for changes in ({"VERSION": "1.30.0"}, {"VERSION": "unknown"}, {"GENERAL.TYPE": "wifi"},
                        {"IP4.ADDRESS": "192.168.123.1640/24"}):
            with patch.dict(self.nm, changes), self.assertRaises(ValueError):
                legacy.guard(self.device)
        for attr, value in (("machine", "x86_64"), ("node", "unitree-g1-pc1"), ("system", "Darwin")):
            with patch.object(legacy.platform, attr, return_value=value), self.assertRaises(ValueError):
                legacy.guard(self.device)
        self.write("/proc/device-tree/model", b"Orin Nano")
        with self.assertRaises(ValueError):
            legacy.guard(self.device)
        self.assertFalse(self.dest.parent.exists())
        self.assertFalse(self.actions)

    def test_no_claim_override_or_tampered_install_is_touched(self):
        for path in (*legacy.CONFLICTS, legacy.WAIT, legacy.UNIT + ".d/local.conf"):
            claim = self.write(path, b"keep this")
            with self.subTest(path=path), self.assertRaises(ValueError):
                legacy.guard(self.device)
            self.assertEqual(claim.read_bytes(), b"keep this")
            claim.unlink()
            if claim.parent == self.dest.parent:
                claim.parent.rmdir()
        for changes in ({"FragmentPath": "/other"}, {"DropInPaths": "/other.conf"},
                        {"ExecStart": "other command"}):
            with patch.dict(self.props, changes), self.assertRaises(ValueError):
                legacy.guard(self.device)
        for path in (legacy.UNIT, legacy.TARGET):
            original = legacy.local(path).read_bytes()
            self.write(path, b"changed")
            with self.assertRaises(ValueError):
                legacy.guard(self.device)
            self.write(path, original)
        self.dest.parent.symlink_to(self.root)
        with self.assertRaises(ValueError):
            legacy.guard(self.device)
        self.assertFalse(self.actions)
        self.assertFalse(self.dest.exists())

    def test_atomic_write_failure_and_retry_of_an_interrupted_reload(self):
        with patch("legacy_pc2.os.link", side_effect=FileExistsError), self.assertRaises(FileExistsError):
            legacy.guard(self.device)
        self.assertFalse(self.dest.parent.exists())
        self.assertFalse(self.actions)
        self.write(legacy.WAIT, legacy.GUARD)
        inode = self.dest.stat().st_ino
        self.assertEqual(legacy.guard(self.device), "guarded")
        self.assertEqual(self.dest.stat().st_ino, inode)
        self.write("/etc/viam.json", b"new owner")
        with self.assertRaises(ValueError):
            legacy.guard(self.device)
        self.assertEqual(legacy.local("/etc/viam.json").read_bytes(), b"new owner")
        self.assertEqual(len(self.actions), 2)


if __name__ == "__main__":
    unittest.main()
