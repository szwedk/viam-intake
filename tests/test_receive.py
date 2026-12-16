"""Terminal wizard tests. No network, robot or real queue required."""
from contextlib import redirect_stdout
import base64
import importlib.machinery
import importlib.util
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import station

SCRIPT = Path(station.__file__).with_name("Receive Robot.command")
loader = importlib.machinery.SourceFileLoader("receive_robot", str(SCRIPT))
wizard = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(wizard)
PIN = "ssh-ed25519 " + base64.b64encode(
    b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"k" * 32
).decode()


class WizardTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.queue = root / "queue"
        self.identity = root / "station identity"
        self.identity.touch(mode=0o600)
        self.public = root / "trusted.pub"
        self.public.write_text(PIN + " verified\n")
        self.target = ["robot.invalid", "tech", str(self.identity).replace(" ", "\\ "),
                       str(self.public), "y"]
        self.report = dict(hostname="unitree-h2-pc2", arch="x86_64", cpu="Intel i7-1360P",
                           nm_version="1.44", device_id="0123456789ab", has_viam=False,
                           wifi=[dict(interface="wlan0", state="connected", ap=True)],
                           extra="UNTRUSTED_SSH_OUTPUT")
        self.log = StringIO()
        self.remote = self.start(patch.object(station, "run_remote", return_value=self.report))
        self.start(patch.object(station, "DEFAULT_ROOT", self.queue))
        self.start(patch.object(station, "load_bundle", return_value=b"test"))
        self.profile = self.start(patch.object(wizard, "check_profile"))

    def start(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def run_form(self, answers):
        with patch("builtins.input", side_effect=answers), redirect_stdout(self.log):
            code = wizard.main()
        self.assertNotIn("UNTRUSTED_SSH_OUTPUT", self.log.getvalue())
        self.assertNotIn(PIN, self.log.getvalue())
        self.assertNotIn(str(self.identity), self.log.getvalue())
        return code

    def test_approval_enqueues_only_and_auto_selects_adapter(self):
        self.assertEqual(self.run_form(self.target + ["1", "H2A123", "APPROVE"]), 0)
        self.remote.assert_called_once()
        self.assertTrue(self.remote.call_args.kwargs["probe"])
        job_path = self.queue / "inbox/H2A123.json"
        job = json.loads(job_path.read_text())
        self.assertEqual(job_path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(job["profile"], "h2-plus-pc2")
        self.assertEqual(job["model"], "H2 Plus")
        self.assertEqual(job["device_id"], "0123456789ab")
        self.assertEqual(job["interface"], "wlan0")
        self.assertEqual(job["host_key"], PIN)
        self.profile.assert_called_once_with(job, self.report)
        self.assertEqual(self.run_form(self.target + ["1", "H2A123"]), 1)

    def test_unverified_pin_or_declined_approval(self):
        self.assertEqual(self.run_form(self.target[:-1] + ["n"]), 130)
        self.remote.assert_not_called()
        self.assertEqual(self.run_form(self.target + ["1", "H2A123", "no"]), 130)
        self.assertFalse(self.queue.exists())

    def test_multiple_adapters_require_selection(self):
        self.report["wifi"].append(dict(interface="wlan1", state="disconnected", ap=True))
        self.assertEqual(self.run_form(self.target + ["2", "5", "X2", "X201", "APPROVE"]), 0)
        job = json.loads((self.queue / "inbox/X201.json").read_text())
        self.assertEqual((job["interface"], job["profile"]), ("wlan1", "agibot-companion"))

    def test_block_existing_install_invalid_role_and_unsupported_adapter(self):
        self.profile.side_effect = station.Rejected("Motion computer excluded")
        self.assertEqual(self.run_form(self.target + ["1", "H2A123"]), 1)
        self.report["has_viam"] = True
        self.assertEqual(self.run_form(self.target), 1)
        self.report["has_viam"] = False
        self.report["wifi"][0]["ap"] = False
        self.assertEqual(self.run_form(self.target), 1)
        self.assertFalse(self.queue.exists())


if __name__ == "__main__":
    unittest.main()
