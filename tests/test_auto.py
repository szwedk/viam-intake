"""Run the real staging/verification logic against temporary files and fake system services."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import intake
import receive_auto as auto

H2 = dict(hostname="unitree-H2-pc2", arch="x86_64", cpu="Intel(R) Core(TM) i7-1355U",
          device_id="123456abcdef", nm_version="1.36.6", has_viam=False,
          wifi=[dict(interface="wlan0", ap=True, state="disconnected")])
G1 = {**H2, "hostname": "ubuntu", "arch": "aarch64", "cpu": "ARM", "pc2_ethernet": True,
      "board_model": "NVIDIA Jetson Orin NX Developer Kit", "identity_source": "jetson-serial"}
COMPANION = {**H2, "hostname": "companion", "pc2_ethernet": False}


class AutoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.root = Path(tmp.name)
        state = root / "state"
        self.replace(patch.multiple(
            intake, STATE=state, RECEIPT=state / "receipt.json", CARD=state / "customer-card.html",
            VIAM=root / "viam", DEFAULTS=root / "defaults.json", SERVICE=root / "service",
            DROPIN=root / "dropin", CLOUD=root / "claim"))
        self.inventory = self.replace(patch.object(intake, "inventory", return_value=H2))
        self.replace(patch.object(intake, "obstacles", side_effect=lambda: intake.CLOUD.exists()))
        self.replace(patch.object(intake, "check_network"))
        self.replace(patch.object(intake, "prop", side_effect=lambda _, key: {
            "FragmentPath": str(intake.SERVICE), "DropInPaths": str(intake.DROPIN / "50-robostore.conf"),
            "ExecStart": "viam-agent --enable-networking", "ActiveState": "inactive"}[key]))
        self.commands = self.replace(patch.object(intake, "run", return_value="enabled"))
        self.replace(patch("subprocess.run", side_effect=AssertionError("No external commands")))
        self.replace(patch("release.fetch", side_effect=AssertionError("No network")))
        self.replace(patch("builtins.input", side_effect=AssertionError("No interactive prompt")))
        self.bad_owner = None
        # Simulate root-owned files on a developer account. All paths remain under the fixture.
        original_stat = Path.stat
        def fixture_stat(path, **kwargs):
            result = original_stat(path, **kwargs)
            if path.is_relative_to(root) and "RoboStore-Cards" not in path.parts:
                result = os.stat_result((*result[:4], 999 if self.bad_owner == path else 0, *result[5:]))
            return result
        self.replace(patch.object(Path, "stat", fixture_stat))
        self.replace(patch.dict(intake.SHA, {arch: intake.digest(b"agent") for arch in intake.SHA}))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for arch in intake.SHA:
                z.writestr(f"viam-agent-v{intake.VERSION}-{arch}", b"agent")
            for item in ("guard.py", "viam-agent.LICENSE", "viam-agent-source.tar.gz"):
                z.writestr(item, b"fixture")
        self.bundle = zipfile.ZipFile(buf)
        self.addCleanup(self.bundle.close)

    def replace(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def test_one_launch_then_read_only_recovery(self):
        status, job, data = auto.receive(intake, self.bundle)
        self.assertEqual((status, job["model"], job["serial"]), ("staged", "H2 Plus", "ID-123456ABCDEF"))
        self.assertEqual(data, intake.CARD.read_bytes())
        self.assertTrue(all("start" not in str(call) and "--now" not in str(call)
                            for call in self.commands.call_args_list))
        self.commands.reset_mock()
        self.inventory.return_value = {**H2, "has_viam": True}
        before = intake.RECEIPT.read_bytes()
        with patch("intake.stage", side_effect=AssertionError("Do not restage")):
            self.assertEqual(auto.receive(intake, self.bundle), ("already-staged", job, data))
        self.commands.assert_called_once_with("systemctl", "is-enabled", "viam-agent.service")
        self.assertEqual(intake.RECEIPT.read_bytes(), before)

    def test_explicit_selection_requires_both_fields_and_excludes_shortcut(self):
        self.assertIsNone(auto.arguments([]).profile)
        self.assertTrue(auto.arguments(["--g1-d"]).g1_d)
        args = auto.arguments(["--save-card", "--profile", "agibot-companion", "--model", "X2 Ultra"])
        self.assertEqual((args.profile, args.model, args.save_card), ("agibot-companion", "X2 Ultra", True))
        for flags in (["--profile", "unitree-dev"], ["--model", "G2"],
                      ["--profile", "agibot-companion", "--model", " "],
                      ["--g1-d", "--profile", "unitree-dev", "--model", "G1-D"]):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                auto.arguments(flags)
        self.inventory.return_value = COMPANION
        with self.assertRaises(ValueError):
            auto.receive(intake, self.bundle)
        self.assertFalse(intake.STATE.exists())

    def test_agibot_companion_stages_once_with_guard_and_viam_card(self):
        options = dict(profile="agibot-companion", model="X2 Ultra")
        self.inventory.return_value = {**COMPANION, "wifi": [dict(interface="wlan1", ap=True, state="connected")]}
        with patch("guard.active_uuid", return_value="12345678-1234-1234-1234-123456789012"):
            status, job, data = auto.receive(intake, self.bundle, **options)
        self.assertEqual(status, "staged")
        self.assertEqual(job, dict(**options, serial="ID-123456ABCDEF", device_id=COMPANION["device_id"],
                                   interface="wlan1"))
        before = intake.RECEIPT.read_bytes()
        record = json.loads(before)
        self.assertTrue(record["factory_wifi_guard"])
        self.assertEqual(record["mode"], "viam")
        self.assertTrue(record["ssid"].startswith("viam-setup-"))
        self.assertIn(record["ssid"].encode(), data)
        self.assertNotIn(b"RoboStore", data)
        self.assertTrue(all("start" not in str(call) and "--now" not in str(call)
                            for call in self.commands.call_args_list))
        self.inventory.return_value["has_viam"] = True
        with patch("intake.stage", side_effect=AssertionError("Do not restage")):
            self.assertEqual(auto.receive(intake, self.bundle, **options), ("already-staged", job, data))
            with self.assertRaisesRegex(ValueError, "model differs"):
                auto.receive(intake, self.bundle, profile="agibot-companion", model="X2")
            with self.assertRaisesRegex(ValueError, "different unit"):
                auto.receive(intake, self.bundle, profile="unitree-companion", model="G1")
        self.assertEqual(intake.RECEIPT.read_bytes(), before)

    def test_generic_unitree_developer_recovers_original_operator_serial_and_card(self):
        self.inventory.return_value = {**COMPANION, "hostname": "unitree-h1-pc2"}
        options = dict(profile="unitree-dev", model="H1")
        existing = {**auto.identify(self.inventory.return_value, **options), "serial": "H1-01"}
        intake.stage(existing, self.inventory.return_value, self.bundle)
        original = intake.CARD.read_bytes()
        self.inventory.return_value["has_viam"] = True
        self.assertEqual(auto.receive(intake, self.bundle, **options), ("already-staged", existing, original))
        with self.assertRaisesRegex(ValueError, "model differs"):
            auto.receive(intake, self.bundle, profile="unitree-dev", model="H1-2")
        self.assertEqual(original, intake.CARD.read_bytes())

    def test_explicit_profiles_still_use_station_checks(self):
        for profile, model, info in (("agibot-dev", "G2", COMPANION), ("unitree-companion", "G1", COMPANION),
                                     ("h2-plus-pc2", "H2 Plus", H2), ("unitree-dev", "G1 EDU", G1)):
            with self.subTest(profile=profile):
                job = auto.identify(info, profile=profile, model=model)
                self.assertEqual(intake.validate(job, info)["interface"], "wlan0")
        for profile, model, info in (
                ("unknown", "G2", COMPANION), ("agibot-dev", "X2 Ultra", COMPANION),
                ("agibot-dev", "A3", COMPANION), ("unitree-dev", "G1", COMPANION),
                ("unitree-companion", "G1", G1), ("unitree-dev", "G1-D", COMPANION),
                ("unitree-dev", "H1", {**COMPANION, "hostname": "unitree-h1-pc1"}),
                ("agibot-dev", "G2", {**COMPANION, "hostname": "motion-controller"}),
                ("agibot-dev", "G2", {**COMPANION, "nm_version": "1.22.10"}),
                ("unitree-companion", "G1", {**COMPANION, "wifi": COMPANION["wifi"] * 2}),
                ("unitree-dev", "H1", {**COMPANION, "arch": "armv7l"}),
                ("agibot-dev", "Unitree H1", COMPANION), ("unitree-dev", "Motion Controller", COMPANION),
                ("unitree-dev", "H1", {**COMPANION, "wifi": [{**H2["wifi"][0], "driver": "8852bu"}]}),
                ("h2-plus-pc2", "H2 Plus", {**H2, "cpu": "Intel i5-0123U"})):
            self.inventory.return_value = info
            with self.subTest(profile=profile, model=model, info=info), self.assertRaises(ValueError):
                auto.receive(intake, self.bundle, profile=profile, model=model)
            self.assertFalse(intake.STATE.exists())
        self.commands.assert_not_called()

    def test_g1_keeps_operator_entered_serial_and_original_card(self):
        existing = {**auto.identify(G1), "serial": "DEMO-001"}
        intake.stage(existing, G1, self.bundle)
        original = intake.CARD.read_bytes()
        self.inventory.return_value = {**G1, "has_viam": True}
        self.assertEqual(auto.receive(intake, self.bundle), ("already-staged", existing, original))
        with self.assertRaisesRegex(ValueError, "model differs"):
            auto.receive(intake, self.bundle, g1_d=True)
        self.assertEqual(intake.CARD.read_bytes(), original)

    def test_g1_d_selection_by_label_or_hostname_never_recovers_as_edu(self):
        self.assertEqual(auto.identify({**G1, "hostname": "unitree-g1-d-pc2"})["model"], "G1-D")
        for wrong in (H2, {**G1, "hostname": "unitree-g1-edu-pc2"},
                      {**G1, "identity_source": "machine-id"}, {**G1, "pc2_ethernet": False}):
            with self.assertRaises(ValueError):
                auto.identify(wrong, g1_d=True)
        self.inventory.return_value = G1
        status, job, card = auto.receive(intake, self.bundle, g1_d=True)
        self.assertEqual((status, job["model"], job["profile"]), ("staged", "G1-D", "unitree-dev"))
        receipt = intake.RECEIPT.read_bytes()
        self.inventory.return_value = {**G1, "has_viam": True}
        with self.assertRaisesRegex(ValueError, "model differs"):
            auto.receive(intake, self.bundle)
        self.assertEqual(intake.RECEIPT.read_bytes(), receipt)
        self.assertEqual(auto.receive(intake, self.bundle, g1_d=True), ("already-staged", job, card))

    def test_wrong_board_uncertain_state_or_ambiguous_radios_do_not_install(self):
        for bad in ({**H2, "hostname": "unitree-H2-pc1"}, {**H2, "cpu": "Intel i5-0123U"},
                    {**G1, "board_model": "Jetson Nano"}, {**G1, "pc2_ethernet": False},
                    {**G1, "hostname": "unitree-h1-pc2"}, {**H2, "has_viam": True},
                    {**G1, "has_viam": None}, {**H2, "wifi": []}, {**G1, "wifi": G1["wifi"] * 2}):
            self.inventory.return_value = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                auto.receive(intake, self.bundle)
            self.assertFalse(intake.STATE.exists())
        self.commands.assert_not_called()

    def test_unchanged_claim_and_mismatched_receipt_or_files_cannot_export(self):
        auto.receive(intake, self.bundle)
        self.inventory.return_value = {**H2, "has_viam": True}
        original = intake.RECEIPT.read_bytes()
        intake.CLOUD.write_bytes(b"existing")
        with self.assertRaises(ValueError):
            auto.receive(intake, self.bundle)
        self.assertEqual(intake.CLOUD.read_bytes(), b"existing")
        intake.CLOUD.unlink()
        for path in (intake.RECEIPT, intake.STATE, intake.CARD, intake.DEFAULTS):
            self.bad_owner = path
            with self.assertRaises(ValueError):
                auto.receive(intake, self.bundle)
        self.bad_owner = None
        for corrupt in ("missing", "device", "adapter", "hash"):
            receipt = json.loads(original)
            if corrupt == "missing":
                receipt["files"].pop(str(intake.CARD))
            elif corrupt == "hash":
                receipt["files"][str(intake.CARD)]["sha256"] = "0" * 64
            elif corrupt == "adapter":
                receipt["job"]["interface"] = "wifi2"
            else:
                receipt["job"]["device_id"] = "000000000000"
            intake.RECEIPT.write_text(json.dumps(receipt))
            with self.assertRaises(ValueError):
                auto.receive(intake, self.bundle)
        intake.RECEIPT.write_bytes(original)
        intake.CARD.write_bytes(b"altered")
        with self.assertRaises(ValueError):
            auto.receive(intake, self.bundle)
        self.assertEqual(intake.CARD.read_bytes(), b"altered")

    def test_private_print_copy_no_overwrite_or_link_following(self):
        home = self.root
        auto.save_card(home, "DEMO", b"card")
        dest = home / "RoboStore-Cards/DEMO.html"
        self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
        self.assertEqual(dest.parent.stat().st_mode & 0o777, 0o700)
        auto.save_card(home, "DEMO", b"card")
        with self.assertRaises(ValueError):
            auto.save_card(home, "DEMO", b"different")
        self.assertEqual(dest.read_bytes(), b"card")
        dest.unlink()
        dest.symlink_to(home / "elsewhere")
        with self.assertRaises(ValueError):
            auto.save_card(home, "DEMO", b"card")
        self.assertFalse((home / "elsewhere").exists())


if __name__ == "__main__":
    unittest.main()
