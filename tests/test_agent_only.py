"""Simulate agent-only CLI staging with an offline zip and temporary system paths."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import intake


JOB = dict(profile="unitree-dev", model="G1-D", serial="DEMO-01", device_id="012345abcdef", interface="wlan0")
INFO = dict(device_id=JOB["device_id"], identity_source="jetson-serial", arch="aarch64",
            hostname="unitree-g1-d-pc2", board_model="NVIDIA Jetson Orin NX", pc2_ethernet=True,
            nm_version="1.22.10", hotspot_port_busy=True, wifi=[], configured=False, has_viam=False,
            agent_state="inactive")


class AgentOnlyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = self.root = Path(temp.name)
        state = root / "state"
        self.enable(patch.multiple(intake, STATE=state, RECEIPT=state / "receipt.json",
                                   CARD=state / "customer-card.html", CLOUD=root / "claim",
                                   VIAM=root / "viam", DROPIN=root / "overrides", SERVICE=root / "lib/agent.service",
                                   DEFAULTS=root / "defaults", SOURCE_SHA=intake.digest(b"original source"),
                                   LICENSE_SHA=intake.digest(b"original license")))
        self.enable(patch.dict(intake.SHA, {"aarch64": intake.digest(b"pinned agent")}))
        self.enable(patch("intake.obstacles", side_effect=lambda: intake.CLOUD.exists()))
        self.enable(patch("intake.check_network", side_effect=AssertionError("No hotspot checks")))
        self.enable(patch("intake.subprocess.run", side_effect=AssertionError("No subprocess")))
        self.enable(patch("release.fetch", side_effect=AssertionError("No network")))
        self.props = {"LoadState": "not-found", "ActiveState": "inactive",
                      "FragmentPath": str(intake.SERVICE),
                      "ExecStart": "argv[]=/opt/viam/bin/viam-agent --config /etc/viam.json ;"}
        self.guard = intake.DROPIN / intake.AGENT_ONLY
        def prop(service, name):
            self.assertEqual(service, "viam-agent.service")
            if name == "DropInPaths":
                return str(self.guard) if self.guard.exists() else ""
            return self.props[name]
        self.enable(patch("intake.prop", side_effect=prop))
        self.run = self.enable(patch("intake.run", return_value="enabled"))
        self.archive = root / "fixture.pyz"
        with zipfile.ZipFile(self.archive, "w") as z:
            z.writestr("viam-agent-v" + intake.VERSION + "-aarch64", b"pinned agent")
            z.writestr("claim_local.py", b"customer helper")
            z.writestr("viam-agent.LICENSE", b"original license")
            z.writestr("viam-agent-source.tar.gz", b"original source")
        self.bundle = zipfile.ZipFile(self.archive)
        self.addCleanup(self.bundle.close)

    def enable(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def test_cli_waits_without_hotspot_card_start_reboot_or_claim(self):
        argv = [str(self.archive), "agent-only"]
        for field, value in JOB.items():
            argv.extend(["--" + field.replace("_", "-"), value])
        stdout = io.StringIO()
        with patch.dict(os.environ), patch("intake.sys.argv", argv), patch("intake.os.geteuid", return_value=0), \
                patch("intake.inventory", return_value=INFO), tempfile.TemporaryFile(dir=self.root) as lock, \
                patch("intake.open", create=True, return_value=lock), redirect_stdout(stdout):
            intake.main()
        self.assertEqual(json.loads(stdout.getvalue()), dict(status="agent-staged", agent=intake.VERSION,
                                                            device_id=JOB["device_id"]))
        self.assertEqual([c.args for c in self.run.call_args_list], [
            ("systemctl", "daemon-reload"), ("systemctl", "enable", "viam-agent.service"),
            ("systemctl", "is-enabled", "viam-agent.service")])
        for path in (intake.DEFAULTS, intake.CARD, intake.CLOUD, intake.RECEIPT):
            self.assertFalse(path.exists())
        self.assertIn(b"ConditionFileNotEmpty=/etc/viam.json", self.guard.read_bytes())
        self.assertNotIn(b"--enable-", self.guard.read_bytes() + intake.SERVICE.read_bytes())
        self.assertEqual((intake.STATE / "claim_local.py").read_bytes(), b"customer helper")
        self.assertEqual((intake.STATE / "viam-agent.LICENSE").read_bytes(), b"original license")
        self.assertEqual((intake.STATE / "viam-agent-source.tar.gz").read_bytes(), b"original source")
        self.assertTrue(intake.active_dropin([str(self.guard)], intake.AGENT_ONLY))
        self.assertEqual(intake.installed_version("aarch64"), intake.VERSION)
        self.run.reset_mock()
        with self.assertRaises(ValueError):
            intake.stage_agent(JOB, INFO, self.bundle)
        self.run.assert_not_called()
        self.guard.write_bytes(b"modified")
        (intake.VIAM / "bin/viam-agent").write_bytes(b"changed")
        self.assertFalse(intake.active_dropin([str(self.guard)], intake.AGENT_ONLY))
        self.assertEqual(intake.installed_version("aarch64"), "")
        with patch("intake.sys.argv", argv + ["--export-card"]), redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit):
            intake.main()

    def test_previous_or_ambiguous_state_is_never_touched(self):
        for change in (dict(configured=True), dict(has_viam=True), dict(has_viam=None),
                       dict(agent_state="active"), dict(pc2_ethernet=False), dict(device_id="000000000000")):
            with self.assertRaises(ValueError):
                intake.stage_agent(JOB, {**INFO, **change}, self.bundle)
        for path in (intake.CLOUD, intake.VIAM, intake.STATE, intake.DEFAULTS, intake.DROPIN):
            path.write_bytes(b"keep")
            with self.assertRaises(ValueError):
                intake.stage_agent(JOB, INFO, self.bundle)
            self.assertEqual(path.read_bytes(), b"keep")
            path.unlink()
        self.run.assert_not_called()

    def test_failed_verification_reverts_new_staging(self):
        self.props["ExecStart"] += " --enable-networking"
        with self.assertRaisesRegex(ValueError, "guard"):
            intake.stage_agent(JOB, INFO, self.bundle)
        self.run.assert_any_call("systemctl", "disable", "viam-agent.service")
        for path in (intake.DROPIN, intake.SERVICE, intake.VIAM, intake.STATE):
            self.assertFalse(path.exists())

    def test_bad_source_or_license_refused_before_staging(self):
        for name in ("LICENSE_SHA", "SOURCE_SHA"):
            with patch.object(intake, name, "0" * 64), self.assertRaisesRegex(ValueError, "source"):
                intake.stage_agent(JOB, INFO, self.bundle)
        self.assertFalse(intake.STATE.exists())
        self.run.assert_not_called()

    def test_real_hotspot_dropin_only(self):
        intake.DROPIN.mkdir()
        path = intake.DROPIN / "50-robostore.conf"
        path.write_bytes(intake.dropin("wlan0", "a" * 64))
        self.assertTrue(intake.active_dropin([str(path)], path.name))
        self.assertFalse(intake.active_dropin([], path.name))
        path.unlink()
        path.symlink_to(self.archive)
        self.assertFalse(intake.active_dropin([str(path)], path.name))


if __name__ == "__main__":
    unittest.main()
