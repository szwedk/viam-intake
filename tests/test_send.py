"""Exercise node selection, staging, reverification and document rendering without devices."""
import hashlib
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from accounts import AccountError
import devices
from release import VERSION
import station


ID = "123456abcdef"
TOKEN = "test-session-token"
PRIVATE = "private-fixture-value"
INFO = dict(device_id=ID, hostname="unitree-g1-d-pc2", arch="aarch64",
            identity_source="jetson-serial", board_model="NVIDIA Jetson Orin NX", pc2_ethernet=True,
            configured=False, has_viam=False, agent_state="inactive", agent_version="",
            guarded=False, agent_only=False, staged_hotspot=False, hotspot_port_busy=False,
            nm_version="1.36.6", python_version="3.10", extra=PRIVATE,
            wifi=[dict(interface="wlan0", ap=True, state="connected")])
STAGED = dict(INFO, has_viam=True, staged_hotspot=True, agent_version=VERSION)
AGENT = dict(status="agent-staged", agent=VERSION, device_id=ID)
TOOL = "tool-" + "a" * 24


class SendTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.enable(patch.object(Path, "home", return_value=root))
        self.enable(patch("subprocess.run", side_effect=AssertionError("No subprocesses")))
        self.job = dict(device_id=ID, serial="DEMO-01", model="G1-D", profile="unitree-dev",
                        interface="wlan0", user="operator", host="pc2.example.invalid",
                        identity=str(root / "private-key"), host_key=PRIVATE)
        self.authorize = Mock()
        self.stage = Mock()
        self.console = SimpleNamespace(root=root, online=b"probe", offline=b"offline kit",
                                       accounts=SimpleNamespace(authorize=self.authorize, lock=threading.RLock()),
                                       stage_bundle=self.stage,
                                       import_jobs=Mock(side_effect=AssertionError("Must stage synchronously")))
        self.find = self.enable(patch.object(devices, "find"))
        self.lookup()
        self.remote = self.enable(patch.object(station, "run_remote", return_value=STAGED))
        self.document = self.enable(patch.object(station, "send_document", return_value="installed"))
        self.enable(patch.object(devices.catalog, "available", return_value={TOOL: "Install Sample"}))
        self.tool = self.enable(patch.object(devices.catalog, "install", return_value="Installed Sample"))
        self.timeline = Mock()
        for name, operation in (("stage", self.stage), ("remote", self.remote),
                                ("document", self.document), ("tool", self.tool)):
            self.timeline.attach_mock(operation, name)

    def enable(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def lookup(self, **changes):
        self.find.return_value = [(self.job, dict(INFO, **changes), "Ethernet", self.job["host"])]

    def send(self, *nodes):
        result = devices.send(self.console, dict(id=ID, nodes=list(nodes)), TOKEN)
        self.assertCountEqual([entry["id"] for entry in result["results"]], nodes)
        for value in (PRIVATE, self.job["identity"], TOKEN):
            self.assertNotIn(value, json.dumps(result))
        return {entry["id"]: entry["status"] for entry in result["results"]}, result["message"]

    def test_software_honors_dependencies_and_operator_permissions(self):
        def choices(info=INFO, user="operator", eligible=True):
            actions = {TOOL: "Install Sample"}
            if eligible:
                actions["viam"] = "Install Viam"
            return {n["id"]: n for n in devices.software(dict(self.job, user=user), info, actions)}
        fresh = choices()
        self.assertEqual(fresh["hotspot"]["requires"], ["agent"])
        self.assertTrue(all(node["enabled"] for node in fresh.values()))
        for info in (dict(INFO, hotspot_port_busy=True), dict(INFO, hotspot_port_busy=None)):
            self.assertFalse(choices(info)["hotspot"]["enabled"])
            self.assertTrue(choices(info)["agent"]["enabled"])
        self.assertFalse(choices(eligible=False)["hotspot"]["enabled"])
        self.assertTrue(choices(eligible=False)["agent"]["enabled"])
        for configured in (True, None):
            locked = choices(dict(INFO, configured=configured))
            self.assertFalse(any(item["enabled"] for item in locked.values()))
        for restricted in (choices(user="root"), choices(dict(INFO, identity_source="unknown"))):
            self.assertNotIn(TOOL, restricted)
            self.assertFalse(restricted["report"]["enabled"] or restricted["guide"]["enabled"])
        self.assertIn(VERSION, choices(STAGED)["agent"]["status"])
        self.assertFalse(choices(STAGED)["agent"]["enabled"])
        self.assertFalse(choices(STAGED)["hotspot"]["enabled"])
        self.assertEqual(choices(STAGED)["hotspot"]["status"], "Staged")

    def test_one_synchronous_install_then_fresh_snapshot_for_both_documents(self):
        # Even if the browser lists documents first, they must describe the completed installation.
        states, message = self.send("report", "hotspot", "guide", "agent")
        self.assertEqual(states, dict(agent="staged", hotspot="staged", report="verified", guide="verified"))
        self.assertNotIn("queued", message.lower())
        self.find.assert_called_once_with(self.console.root, self.console.online, ID)
        self.stage.assert_called_once_with(self.job, TOKEN)
        self.remote.assert_called_once_with(self.job, self.console.online, probe=True)
        self.assertEqual([c[0] for c in self.timeline.mock_calls], ["stage", "remote", "document", "document"])
        files = {}
        for operation in self.document.call_args_list:
            target, data, name, digest = operation.args
            self.assertEqual(target, dict(self.job, identity_source="jetson-serial"))
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            self.assertNotIn(PRIVATE.encode(), data)
            files[name] = data.decode()
        self.assertIn(VERSION, files["intake-report.txt"])
        self.assertIn("Hotspot staged  yes", files["intake-report.txt"])
        self.assertIn("viam.setup", files["setup-guide.txt"])

    def test_stale_or_incompatible_post_install_checks_skip_remaining_deliveries(self):
        for change in (dict(configured=True), dict(configured=None), dict(agent_version="0.0.0"),
                       dict(has_viam=False), dict(staged_hotspot="yes"), dict(arch="x86_64"),
                       dict(device_id="000000000000"), dict(staged_hotspot=False), dict(agent_state="active"),
                       dict(pc2_ethernet=False), dict(hostname="unitree-g1-pc1"), dict(identity_source="machine-id")):
            with self.subTest(change=change):
                self.remote.return_value = dict(STAGED, **change)
                states, message = self.send("agent", "hotspot", "report", "guide", TOOL)
                self.assertEqual(states, {"agent": "staged", "hotspot": "staged",
                                          "report": "skipped", "guide": "skipped", TOOL: "skipped"})
                self.assertEqual(message, "Review incomplete items.")
        self.remote.side_effect = station.Offline
        states, _ = self.send("agent", "hotspot", "guide")
        self.assertEqual(states, dict(agent="staged", hotspot="staged", guide="skipped"))
        self.document.assert_not_called()
        self.tool.assert_not_called()

    def test_unverified_install_only_is_never_reported_as_fully_verified(self):
        self.remote.side_effect = [station.Offline(), AGENT, dict(STAGED, agent_only=False)]
        for selected in (("agent", "hotspot"), ("agent",)):
            states, message = self.send(*selected)
            self.assertEqual(states, dict.fromkeys(selected, "staged"))
            self.assertEqual(message, "Review incomplete items.")
        self.document.assert_not_called()

    def test_agent_only_works_without_hotspot_and_requires_matching_receipt(self):
        self.lookup(nm_version="1.22.10", hotspot_port_busy=True, wifi=[])
        self.remote.side_effect = [AGENT, dict(STAGED, staged_hotspot=False, agent_only=True)]
        states, _ = self.send("agent", "guide")
        self.assertEqual(states, dict(agent="staged", guide="verified"))
        self.assertEqual(self.remote.call_args_list, [call(self.job, self.console.offline, agent_only=True),
                                                     call(self.job, self.console.online, probe=True)])
        self.assertIn(b"viam.json", self.document.call_args.args[1])
        self.assertNotIn(b"viam.setup", self.document.call_args.args[1])
        self.stage.assert_not_called()
        self.document.reset_mock()
        self.remote.side_effect = None
        for change in (dict(agent="wrong"), dict(device_id="000000000000"), dict(status="pending")):
            self.remote.return_value = dict(AGENT, **change)
            with self.assertRaises(station.Rejected):
                self.send("agent", "guide")
        self.document.assert_not_called()

    def test_blocked_selection_rejects_every_item_before_delivery(self):
        for change in (dict(configured=True), dict(configured=None), dict(agent_state="active"),
                       dict(has_viam=True), dict(hotspot_port_busy=True), dict(nm_version="1.20.0"), dict(wifi=[])):
            self.lookup(**change)
            with self.assertRaises(station.Rejected):
                self.send("guide", "agent", "hotspot")
        self.lookup()
        for nodes in ((), ("report", "report"), ("hotspot",), ("agent", "tool-spoof"),
                      ("report", {"action": "install"}), tuple(str(i) for i in range(21))):
            with self.assertRaises(station.Rejected):
                self.send(*nodes)
        for fields in (dict(id=ID, nodes=["report"], host="other.invalid"),
                       dict(id="../../invalid", nodes=["report"]), dict(id=ID, nodes="agent")):
            with self.assertRaises(station.Rejected):
                devices.send(self.console, fields, TOKEN)
        self.find.return_value = []
        with self.assertRaises(station.Rejected):
            self.send("report")
        self.assertEqual(self.timeline.mock_calls, [])

    def test_expired_session_blocks_start_and_subsequent_items(self):
        self.authorize.side_effect = AccountError("Expired", 403)
        with self.assertRaises(AccountError):
            self.send("agent", "hotspot", "guide")
        self.assertEqual(self.timeline.mock_calls, [])
        def expire_after_delivery(*args):
            self.authorize.side_effect = AccountError("Expired", 403)
            return "installed"
        self.authorize.side_effect = None
        self.document.side_effect = expire_after_delivery
        with self.assertRaises(AccountError):
            self.send("report", "guide")
        self.document.assert_called_once()
        self.authorize.assert_called_with(TOKEN)

    def test_partial_document_failure_preserves_staged_and_verified_results(self):
        self.document.side_effect = [station.Offline(PRIVATE), "already-installed"]
        states, message = self.send("agent", "hotspot", "report", "guide", TOOL)
        self.assertEqual(states, {"agent": "staged", "hotspot": "staged",
                                  "report": "failed", "guide": "verified", TOOL: "verified"})
        self.assertEqual(message, "Review incomplete items.")
        self.tool.assert_called_once_with(self.console.root, dict(self.job, identity_source="jetson-serial"),
                                          "aarch64", TOOL)

    def test_installer_refusal_never_sends_documents(self):
        self.stage.side_effect = station.Rejected("Staging failed")
        with self.assertRaises(station.Rejected):
            self.send("agent", "hotspot", "guide")
        self.remote.assert_not_called()
        self.document.assert_not_called()


if __name__ == "__main__":
    unittest.main()
