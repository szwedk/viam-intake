"""Offline console fixtures only. No real network, devices, package installs or sudo."""
from contextlib import redirect_stdout
import hashlib
from io import StringIO
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

import intake
import receive_g1 as g1

INFO = dict(hostname="ubuntu", arch="aarch64", board_model="NVIDIA Jetson Orin NX Developer Kit",
            pc2_ethernet=True, nm_version="1.36.6", has_viam=False, device_id="123456abcdef",
            wifi=[dict(interface="wlan0", state="disconnected", ap=True)])
JOB = dict(profile="unitree-dev", model="G1 EDU", serial="DEMO-001", interface="wlan0",
           device_id=INFO["device_id"])


class G1Tests(unittest.TestCase):
    def test_probe_reads_device_tree_and_only_local_wired_address(self):
        run = Mock(return_value="10.10.10.2/24\n192.168.123.164/24")
        with patch.object(Path, "read_bytes", return_value=b"NVIDIA Jetson Orin NX\x00"):
            fields = g1.hardware_fields(["eth1"], run)
            self.assertEqual(fields, dict(board_model="NVIDIA Jetson Orin NX", pc2_ethernet=True))
            run.assert_called_once_with("nmcli", "-g", "IP4.ADDRESS", "device", "show", "eth1")
            self.assertFalse(g1.hardware_fields([], run)["pc2_ethernet"])
            run.return_value = "192.168.123.1640/24"
            self.assertFalse(g1.hardware_fields(["eth1"], run)["pc2_ethernet"])
            run.side_effect = ValueError
            self.assertFalse(g1.hardware_fields(["eth1"], run)["pc2_ethernet"])
        with patch.object(Path, "read_bytes", side_effect=FileNotFoundError):
            self.assertEqual(g1.hardware_fields([], run), dict(board_model="", pc2_ethernet=False))

    def test_g1_requires_edu_pc2_and_eligible_hardware(self):
        self.assertEqual(intake.validate(JOB, INFO)["interface"], "wlan0")
        for model in ("G1", "Unitree G1", "G1-Standard", "G1 Pro", "G1+", "G1 Dev"):
            with self.subTest(model=model), self.assertRaisesRegex(ValueError, "G1 EDU"):
                intake.validate({**JOB, "model": model}, INFO)
        for changes in (dict(arch="x86_64"), dict(board_model="Jetson AGX Orin"),
                        dict(pc2_ethernet=False), dict(hostname="unitree-g1-pc1"),
                        dict(hostname="motion"), dict(wifi=[]), dict(nm_version="1.28.0")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                intake.validate(JOB, {**INFO, **changes})
        # Other supported developer profiles and separate Linux companions still work.
        other = {**INFO, "board_model": "", "pc2_ethernet": False}
        for profile, model in (("unitree-dev", "H1"), ("agibot-dev", "G2"),
                               ("unitree-companion", "G1")):
            intake.validate({**JOB, "model": model, "profile": profile}, other)

    def test_g1_d_is_an_explicit_verified_development_role_only(self):
        job = {**JOB, "model": "G1-D"}
        info = {**INFO, "identity_source": "jetson-serial"}
        for host in ("ubuntu", "unitree-G1-D-pc2", "g1d-01", "unitree_g1_d_pc2"):
            intake.validate(job, {**info, "hostname": host})
        for model in ("G1-D", "G1 D", "Unitree G1-D"):
            with self.assertRaisesRegex(ValueError, "Jetson"):
                intake.validate({**JOB, "model": model}, INFO)
        for changes in (dict(identity_source="machine-id"), dict(arch="x86_64"),
                        dict(board_model="Orin Nano"), dict(pc2_ethernet=False),
                        dict(hostname="unitree-g1-d-pc1"), dict(hostname="controller"),
                        dict(hostname="unitree-g1-edu-pc2"), dict(hostname="unitree-h1-pc2"),
                        dict(wifi=[]), dict(nm_version="1.28.0")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                intake.validate(job, {**info, **changes})
        for profile in ("agibot-dev", "unitree-companion", "agibot-companion", "h2-plus-pc2"):
            with self.assertRaises(ValueError):
                intake.validate({**job, "profile": profile}, {**info, "pc2_ethernet": False})
        with self.assertRaisesRegex(ValueError, "G1-D"):
            intake.validate(JOB, {**info, "hostname": "unitree-g1d-pc2"})
        with patch.object(g1, "invoke", return_value={**info, "hostname": "g1-d"}), \
                patch("builtins.input", side_effect=AssertionError("Must not prompt as EDU")), \
                self.assertRaisesRegex(ValueError, "G1-D"):
            g1.receive("test.pyz")
        with patch.object(g1.sys, "argv", ["receive_g1.py", "--g1-d"]), \
                self.assertRaisesRegex(SystemExit, "Receive.sh --g1-d"):
            g1.main()

    def test_no_machine_id_fallback_for_an_unidentified_jetson_pc2(self):
        for serial in (b"", b"unknown", b"short", b"0000000000000", b"invalid 123", b"\xff"):
            with patch.object(Path, "read_bytes", return_value=serial), self.assertRaisesRegex(
                    ValueError, "Jetson serial"):
                g1.device_identity("aarch64", INFO)
        with patch.object(Path, "read_bytes", side_effect=[FileNotFoundError, b"1200000000001\x00"]):
            self.assertEqual(g1.device_identity("aarch64", INFO)["identity_source"], "jetson-serial")

    def test_cancel_or_preexisting_install_never_stages(self):
        for changes, answers, error in (({}, [""], EOFError), ({}, ["DEMO-001", "NO"], EOFError),
                                        ({}, ["../../bad"], ValueError),
                                        (dict(has_viam=True), [], ValueError),
                                        (dict(pc2_ethernet=False), [], ValueError)):
            with patch.object(g1, "invoke", return_value={**INFO, **changes}) as invoke, \
                    patch("builtins.input", side_effect=answers), redirect_stdout(StringIO()), \
                    self.assertRaises(error):
                try:
                    g1.receive("test.pyz")
                finally:
                    invoke.assert_called_once_with("test.pyz", "probe")

    def test_local_console_selects_adapter_and_stages_without_exporting_secrets(self):
        for many in (False, True):
            radio = dict(interface="wlan1", state="connected", ap=True)
            info = {**INFO, "wifi": [*INFO["wifi"], radio]} if many else INFO
            status = dict(status="staged", card_path=g1.CARD, secret="SENSITIVE")
            answers = (["2"] if many else []) + ["DEMO-001", "APPROVE"]
            output = StringIO()
            with patch.object(g1, "invoke", side_effect=[info, status]) as invoke, \
                    patch("builtins.input", side_effect=answers), redirect_stdout(output):
                g1.receive("test.pyz")
            invoke.assert_called_with("test.pyz", "install", "--profile", "unitree-dev",
                                      "--model", "G1 EDU", "--serial", "DEMO-001",
                                      "--interface", "wlan1" if many else "wlan0",
                                      "--device-id", INFO["device_id"])
            self.assertNotIn("SENSITIVE", output.getvalue())
            self.assertIn(g1.CARD, output.getvalue())

    def test_verified_snapshot_blocks_tamper_and_online_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "dist").mkdir()
            work = root / "work"
            work.mkdir()
            archive = root / "dist" / g1.BUNDLE
            def write_fixture(offline):
                with zipfile.ZipFile(archive, "w") as z:
                    z.writestr("release.py", "VERSION = '1.2.3'\n")
                    z.writestr("receive_g1.py", "pass")
                    if offline:
                        z.writestr("viam-agent-v1.2.3-aarch64", "fixture")
                archive.with_suffix(".pyz.sha256").write_text(
                    hashlib.sha256(archive.read_bytes()).hexdigest() + "  " + archive.name + "\n")
            write_fixture(False)
            with self.assertRaisesRegex(ValueError, "ARM64"):
                g1.verified_copy(root, work)
            (work / g1.BUNDLE).unlink()
            write_fixture(True)
            snapshot = g1.verified_copy(root, work)
            expected = archive.read_bytes()
            archive.write_bytes(b"broken")
            self.assertEqual(snapshot.read_bytes(), expected)
            with self.assertRaisesRegex(ValueError, "checksum"):
                g1.verified_copy(root, work)

    def test_untrusted_output_is_not_printed(self):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 1, b"SENSITIVE", b"Traceback\nSENSITIVE")):
            with self.assertRaisesRegex(ValueError, "Installer check failed"):
                g1.invoke("test.pyz", "probe")


if __name__ == "__main__":
    unittest.main()
