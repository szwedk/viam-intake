"""Document rendering at the transfer boundary, with no real devices or file transfers."""
import hashlib
import unittest
from unittest.mock import Mock, patch

import deliverables
import devices
from receive_g1 import MODEL_PRESETS
import station


class DeliverableTests(unittest.TestCase):
    def setUp(self):
        self.job = dict(model="G1-D", identity_source="jetson-serial", device_id="f1e2d3c4b5a6",
                        serial="UNPUBLISHED", host_key="sensitive-pin", user="private-user",
                        host="192.0.2.3", identity="local-file")
        self.info = dict(identity_source="jetson-serial", device_id=self.job["device_id"],
                         hostname="private-host", links=[dict(mac="aa:bb:cc:dd:ee:ff")],
                         wifi=[dict(ssid="private-radio", credentials="private-value")],
                         python_version="3.8.10", nm_version="1.22.10", agent_version="1.3.1",
                         configured=False, guarded=True, agent_only=False, staged_hotspot=False,
                         has_viam=True, agent_state="inactive", arch="aarch64",
                         hotspot_port_busy=True)
        mock = patch.object(station, "send_document", create=True, return_value="installed")
        self.transfer = mock.start()
        self.addCleanup(mock.stop)

    def send(self, selected):
        self.transfer.reset_mock()
        response = deliverables.send(self.job, self.info, selected)
        self.transfer.assert_called_once()
        job, data, basename, digest = self.transfer.call_args.args
        self.assertIs(job, self.job)
        self.assertIsInstance(data, bytes)
        self.assertLessEqual(len(data), 32768)
        self.assertEqual(digest, hashlib.sha256(data).hexdigest())
        self.assertEqual(basename, "setup-guide.txt" if selected == "guide" else "intake-report.txt")
        self.assertIn(f"~/RoboStore/{digest[:12]}/{basename}", response)
        body = data.decode("utf-8")
        for private in ("UNPUBLISHED", "sensitive-pin", "private-", "192.0.2.3", "aa:bb:cc:dd:ee:ff", "local-file"):
            self.assertNotIn(private, body + response)
        if selected == "guide":
            self.assertNotIn(self.job["device_id"], body.lower())
        return body, response

    def test_legacy_and_agent_only_guides(self):
        for guarded in (True, False):
            self.info.update(guarded=guarded, agent_only=not guarded)
            body, _ = self.send("guide")
            self.assertIn("G1-D", body)
            self.assertIn("existing network", body)
            self.assertIn("/etc/viam.json", body)
            self.assertIn("0600", body)
            self.assertNotIn("viam.setup", body)
            if guarded:
                self.assertIn("Copying the file alone does not start the service", body)
            else:
                self.assertIn("claim_local.py --device-id YOUR_ID", body)
            report, _ = self.send("report")
            self.assertIn("Credential startup guard  yes", report)
            self.assertIn("Legacy PC2 guard  " + ("yes" if guarded else "no"), report)
            self.assertIn("Agent only  " + ("no" if guarded else "yes"), report)
            self.assertIn("Agent service  inactive", report)
            self.assertIn("Use the existing network", report)
            self.assertNotIn("Review required", report)

    def test_native_and_uncertain_guides(self):
        self.job["model"] = "H2 Plus"
        self.info.update(guarded=False, staged_hotspot=True, hotspot_port_busy=False,
                         python_version="3.10", nm_version="1.36.6")
        body, response = self.send("guide")
        for text in ("H2 Plus", "http://viam.setup/", "Device Config", "Live"):
            self.assertIn(text, body)
        self.transfer.return_value = "already-installed"
        again, second = self.send("guide")
        self.assertEqual(body, again)
        self.assertIn("Already saved", second)
        self.assertEqual(response.split("~/")[1], second.split("~/")[1])
        for change in (dict(configured=True), dict(configured=None), dict(hotspot_port_busy=True),
                       dict(customer_staged=True, customer_ready=False), dict(customer_staged=True),
                       dict(staged_hotspot=False), dict(hotspot_port_busy=None),
                       dict(python_version="3.8.10"), dict(nm_version="1.22.10"),
                       dict(nm_version="unknown"), dict(agent_only=True), dict(guarded=True)):
            with patch.dict(self.info, change):
                text, _ = self.send("guide")
                self.assertNotIn("viam.setup", text)
                self.assertNotIn("Device Config", text)
                self.assertIn("Pause setup", text)
                self.assertIn("Review required", self.send("report")[0])

    def test_model_labels_follow_approved_presets_and_keep_companion_guides_generic(self):
        self.info.update(guarded=False, agent_only=True)
        for row in MODEL_PRESETS:
            for profile in row["profiles"]:
                with self.subTest(model=row["model"], profile=profile):
                    label = row["brand"] + " " + row["model"]
                    self.job.update(model=label.lower(), profile=profile)
                    guide, _ = self.send("guide")
                    self.assertTrue(guide.startswith(label + " — Viam setup"))
                    if profile.endswith("-companion"):
                        self.assertNotIn("PC2", guide)
        for model in ("private-host", "Unitree Go2", "private-G2"):
            self.job.update(model=model, profile="agibot-companion")
            self.assertTrue(self.send("guide")[0].startswith("Development computer —"))

    def test_invalid_or_unstaged_agent_gets_review_instructions(self):
        for change in (dict(guarded=False), dict(guarded=1), dict(agent_only=True),
                       dict(agent_version=""), dict(agent_version="3.2.1"), dict(has_viam=False),
                       dict(has_viam=None), dict(agent_state="failed"), dict(agent_state="active"),
                       dict(agent_state="private-state"), dict(agent_state=None)):
            with self.subTest(change=change), patch.dict(self.info, change):
                guide, response = self.send("guide")
                report, _ = self.send("report")
                self.assertIn("Pause setup", guide)
                self.assertIn("Setup on hold", response)
                self.assertIn("Review required", report)
                self.assertNotIn("/etc/viam.json", guide)
                self.assertNotIn("app.viam.com", guide)
                if "agent_version" in change:
                    self.assertNotIn("SHA-256 matched", report)

    def test_one_click_uses_fresh_post_install_snapshot_for_both_documents(self):
        console = Mock()
        device_id = self.job["device_id"]
        fresh = dict(self.info, has_viam=False, agent_version="", guarded=False,
                     python_version="3.10", nm_version="1.36.6", hotspot_port_busy=False)
        for hotspot in (True, False):
            after = dict(fresh, has_viam=True, agent_version="1.3.1",
                         staged_hotspot=hotspot, agent_only=not hotspot)
            staged = dict(device_id=device_id, agent="1.3.1", status="agent-staged")
            nodes = ["report", "agent", "guide"] + (["hotspot"] if hotspot else [])
            available = [dict(id=name, enabled=True, requires=[]) for name in nodes]
            self.transfer.reset_mock()
            with self.subTest(hotspot=hotspot), patch.object(devices, "find", return_value=[(self.job, fresh)]), \
                    patch.object(devices, "describe", return_value={"nodes": available}), \
                    patch("intake.validate_hardware"), \
                    patch.object(station, "run_remote", side_effect=[after] if hotspot else [staged, after]):
                devices.send(console, {"id": device_id, "nodes": nodes}, "fixture")
            documents = {args[2]: args[1].decode() for args, _ in self.transfer.call_args_list}
            self.assertEqual(set(documents), {"intake-report.txt", "setup-guide.txt"})
            self.assertIn("1.3.1", documents["intake-report.txt"])
            self.assertIn("Hotspot staged  " + ("yes" if hotspot else "no"), documents["intake-report.txt"])
            self.assertIn("viam.setup" if hotspot else "/etc/viam.json", documents["setup-guide.txt"])
            self.assertNotIn(device_id, documents["setup-guide.txt"])

    def test_report_uses_current_values_and_content_address(self):
        body, path = self.send("report")
        for value in ("G1-D", self.job["device_id"], "3.8.10", "1.22.10", "1.3.1",
                      "official SHA-256 matched", "below minimum", "Credential startup guard  yes",
                      "Agent only  no", "Hotspot staged  no", "Machine configuration present  no",
                      "Hotspot port busy  yes"):
            self.assertIn(value, body)
        self.info.update(python_version="3.10", nm_version="1.30.0", hotspot_port_busy=None)
        body, other = self.send("report")
        self.assertNotEqual(path, other)
        self.assertIn("meets minimum", body)
        self.assertIn("Hotspot port busy  unknown", body)

    def test_unsafe_strings_never_echoed(self):
        self.job["model"] = "private-host"
        self.info.update(nm_version="192.0.2.3", agent_version="private-agent",
                         python_version="3.11\nprivate-value", guarded="private-state")
        body, _ = self.send("report")
        self.assertNotIn("official SHA-256 matched", body)
        self.assertIn("unknown", body)
        self.send("guide")

    def test_unknown_action_and_stale_id_rejected_without_transfer(self):
        for selected in ("setup-guide.txt", "../report", [], None):
            with self.assertRaises(station.Rejected):
                deliverables.send(self.job, self.info, selected)
        for change in (dict(device_id="000000000000"), dict(identity_source="machine-id")):
            with self.assertRaises(station.Rejected):
                deliverables.send(self.job, dict(self.info, **change), "guide")
        self.transfer.assert_not_called()

    def test_no_success_on_refusal_or_unconfirmed_status(self):
        self.transfer.side_effect = [station.Rejected("Existing file differs."), station.Offline(), "unexpected"]
        for _ in range(3):
            with self.assertRaises(station.Rejected):
                deliverables.send(self.job, self.info, "report")
