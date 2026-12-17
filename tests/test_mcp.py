"""Exercise the exact stdio wire protocol against a temporary, private queue."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import intake_mcp as mcp
import receive_g1
import station

ROOT = Path(__file__).resolve().parents[1]
CANARY = "EXAMPLE-NEVER-DISCLOSE"
META = {mcp.META + "protocolVersion": mcp.MODERN, mcp.META + "clientCapabilities": {}}
SAMPLE = dict(profile="unitree-dev", model="G1 EDU", serial="DEMO-01",
              interface="wlan0", device_id="012345abcdef")


def rpc(method, number=1, **params):
    return {"jsonrpc": "2.0", "method": method, "id": number, "params": params}


def invoke(name, number=1, **args):
    return rpc("tools/call", number, name=name, arguments=args, _meta=META)


class IntakeMCPTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name) / "queue"
        station.init(self.root)

    def exchange(self, *messages):
        data = "\n".join(x if isinstance(x, str) else json.dumps(x) for x in messages) + "\n"
        result = subprocess.run([
            sys.executable, "-B", "app.py", "--mcp", "--root", str(self.root)
        ], cwd=ROOT, input=data, text=True, capture_output=True, timeout=10, check=True)
        self.assertEqual(result.stderr, "")
        self.assertNotIn(CANARY, result.stdout)
        return [json.loads(line) for line in result.stdout.splitlines()]

    def test_extracted_cli_uses_only_local_files_and_stdlib(self):
        home = self.root.parent
        kit = home / "RoboStore Viam Intake"
        kit.mkdir()
        for filename in ("app.py", "intake_mcp.py", "station.py", "receive_g1.py"):
            shutil.copyfile(ROOT / filename, kit / filename)
        self.root.rename(home / ".robostore-viam")
        queue = home / ".robostore-viam"
        station.publish(queue / "done" / "DEMO-01.json", CANARY)
        station.publish(queue / "cards" / "DEMO-01.html", CANARY)
        # A client may launch from a directory outside the trusted release.
        (home / "receive_g1.py").write_text("raise RuntimeError('untrusted module')\n")
        messages = [invoke("operator_handoff", serial="DEMO-01"), invoke("intake_profiles", 2),
                    invoke("validate_manifest", 3, **dict(SAMPLE, serial="DEMO-02", model="G2", profile="agibot-dev"))]
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-S", str(kit / "app.py"), "--mcp"],
            input="".join(json.dumps(message) + "\n" for message in messages),
            cwd=home, env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
            text=True, capture_output=True, check=True, timeout=10,
        )
        handoff, guidance, validation = [json.loads(line)["result"]["structuredContent"]
                                         for line in result.stdout.splitlines()]
        self.assertTrue(validation["valid"])
        self.assertEqual(set(guidance["roles"]), set(station.PROFILES))
        self.assertEqual(set(handoff), {"state", "card_present", "next_step", "handoff"})
        self.assertEqual(handoff["state"], "staged")
        self.assertTrue(handoff["card_present"])
        self.assertNotIn(CANARY, result.stdout + result.stderr)
        self.assertFalse((queue / "dashboard.json").exists())

    def test_legacy_handshake_ping_and_notifications(self):
        responses = self.exchange(
            rpc("tools/list", 0),
            rpc("initialize", 1, protocolVersion="2025-11-25", capabilities={},
                clientInfo={"name": "test", "version": "1"}),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            rpc("ping", "p"), rpc("tools/list", 2),
            rpc("tools/call", 3, name="station_status"),
            {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 9}},
        )
        self.assertEqual([r["id"] for r in responses], [0, 1, "p", 2, 3])
        self.assertEqual(responses[0]["error"]["code"], -32002)
        self.assertEqual(responses[1]["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(responses[2]["result"], {})
        self.assertEqual(responses[1]["result"]["serverInfo"]["version"], "1.5.0")
        self.assertEqual({t["name"] for t in responses[3]["result"]["tools"]},
                         {"station_status", "serial_status", "intake_profiles", "g1_intake",
                          "validate_manifest", "operator_handoff"})
        self.assertEqual(responses[4]["result"]["structuredContent"]["counts"]["held"], 0)

    def test_discovery_and_read_only_contract(self):
        discovery, listing, guide, unsupported = self.exchange(
            rpc("server/discover", _meta=META), rpc("tools/list", _meta=META),
            invoke("g1_intake"), rpc("tools/list", _meta={**META, mcp.META + "protocolVersion": "2099-01-01"}))
        self.assertIn(mcp.MODERN, discovery["result"]["supportedVersions"])
        for result in (discovery["result"], listing["result"]):
            self.assertEqual((result["ttlMs"], result["cacheScope"], result["resultType"]), (0, "private", "complete"))
        self.assertEqual(unsupported["error"]["code"], -32022)
        for item in listing["result"]["tools"]:
            self.assertTrue(item["annotations"]["readOnlyHint"])
            self.assertFalse(item["inputSchema"]["additionalProperties"])
            self.assertFalse(set(item["inputSchema"]["properties"]) & set(station.TARGET))
        self.assertIn("unitree-companion", guide["result"]["structuredContent"]["G1"])
        self.assertIn("receive_g1.py", guide["result"]["structuredContent"]["G1 EDU"])

    def test_profile_guidance_is_local_and_matches_manifest_policy(self):
        # Neither a queue nor a live robot is needed to determine supported roles.
        guidance, extra = self.exchange(invoke("intake_profiles"), invoke("intake_profiles", host=CANARY))
        self.assertTrue(extra["result"]["isError"])
        data = guidance["result"]["structuredContent"]
        self.assertEqual(data["presets"], list(receive_g1.MODEL_PRESETS))
        self.assertEqual(set(data["roles"]), set(station.PROFILES))
        self.assertEqual({row["brand"] for row in data["presets"]}, {"Unitree", "AgiBot"})
        pairs = [(row, profile) for row in data["presets"] for profile in station.PROFILES]
        # Both brands have an A2 preset, so include its manufacturer explicitly.
        messages = [invoke("validate_manifest", i, **dict(SAMPLE, model=row["brand"] + " " + row["model"],
                                                            profile=profile))
                    for i, (row, profile) in enumerate(pairs)]
        replies = self.exchange(*messages)
        self.assertEqual(len(replies), len(pairs))
        for (row, profile), reply in zip(pairs, replies):
            with self.subTest(model=row["model"], profile=profile):
                allowed = profile in row["profiles"]
                self.assertEqual(reply["result"]["structuredContent"]["valid"], allowed)
                self.assertEqual(reply["result"]["isError"], not allowed)
        with patch.object(mcp, "lookup", side_effect=AssertionError), \
                patch.object(station, "run_remote", side_effect=AssertionError):
            self.assertFalse(mcp.call(self.root.parent / "absent", "intake_profiles", {})["isError"])

    def test_companion_fallback_and_restricted_models(self):
        cases = [("AgiBot X2 Ultra", "agibot-dev", False), ("A3", "agibot-companion", True),
                 ("G1", "unitree-dev", False), ("Unitree G1-D", "unitree-dev", True),
                 ("G2", "unitree-dev", False), ("H2+", "h2-plus-pc2", True),
                 (CANARY, "agibot-dev", False), (CANARY, "agibot-companion", True)]
        replies = self.exchange(*(invoke("validate_manifest", i, **dict(SAMPLE, model=model, profile=profile))
                                  for i, (model, profile, _) in enumerate(cases)))
        self.assertEqual([r["result"]["structuredContent"]["valid"] for r in replies],
                         [allowed for _, _, allowed in cases])

    def test_queue_is_metadata_only_and_handoff_is_redacted(self):
        for folder, filename in [
            ("inbox", "DEMO-01.json"), ("held", "DEMO-02.json"), ("held", "DEMO-02.reason.txt"),
            ("done", "DEMO-03.json"), ("cards", "DEMO-03.html"), ("done", "DEMO-04.json"),
            ("cards", "DEMO-05.html"), ("done", CANARY + ".json"),
        ]:
            station.publish(self.root / folder / filename, CANARY)
        before = sorted(self.root.rglob("*"))
        status, *results = self.exchange(
            invoke("station_status"), *(invoke("serial_status", serial=f"DEMO-{n:02}") for n in range(1, 7)),
            invoke("operator_handoff", serial="DEMO-03"))
        self.assertEqual(status["result"]["structuredContent"]["counts"],
                         dict(inbox=1, done=3, held=1, cards=2))
        self.assertEqual([r["result"]["structuredContent"]["state"] for r in results],
                         ["pending", "held", "staged", "receipt_only", "review", "unknown", "staged"])
        self.assertIn("Device Config", str(results[-1]))
        self.assertEqual(sorted(self.root.rglob("*")), before)
        with patch("builtins.open", side_effect=AssertionError), patch("io.open", side_effect=AssertionError), \
                patch("subprocess.run", side_effect=AssertionError), patch("station.run_remote", side_effect=AssertionError):
            self.assertEqual(mcp.lookup(self.root, "DEMO-03")["state"], "staged")

    def test_validation_never_approves_or_accepts_secrets(self):
        valid, *invalid = self.exchange(
            invoke("validate_manifest", **SAMPLE),
            *(invoke("validate_manifest", **{**SAMPLE, **bad}) for bad in (
                {"profile": "PC1"}, {"model": "G1"}, {"model": "H2 Plus"}, {"model": "A3"},
                {"device_id": "1"}, {"serial": "../private"}, {"interface": "wlan0\n"},
                {"password": CANARY}, {"identity": "/" + CANARY}, {"host_key": CANARY},
                {"serial": None}, {"model": []}, {"serial": False})))
        self.assertTrue(valid["result"]["structuredContent"]["valid"])
        self.assertTrue(all(r["result"]["isError"] for r in invalid))
        self.assertFalse(list((self.root / "inbox").iterdir()))
        station.publish(self.root / "done" / "demo-01.json", CANARY)
        duplicate, = self.exchange(invoke("validate_manifest", **SAMPLE))
        self.assertFalse(duplicate["result"]["structuredContent"]["valid"])

    def test_private_permissions_links_and_missing_queues_fail_closed(self):
        elsewhere = self.root.parent / "private"
        elsewhere.touch(mode=0o600)
        path = self.root / "cards" / "DEMO-01.html"
        path.symlink_to(elsewhere)
        self.assertTrue(self.exchange(invoke("station_status"))[0]["result"]["isError"])
        path.unlink()
        path.touch(mode=0o600)
        path.chmod(0o644)
        self.assertTrue(self.exchange(invoke("serial_status", serial="DEMO-01"))[0]["result"]["isError"])
        path.unlink()
        (self.root / "cards").rmdir()
        (self.root / "cards").symlink_to(self.root / "done", target_is_directory=True)
        self.assertTrue(self.exchange(invoke("station_status"))[0]["result"]["isError"])
        self.root = self.root.parent / "missing"
        self.assertTrue(self.exchange(invoke("station_status"))[0]["result"]["isError"])
        self.assertFalse(self.root.exists())

    def test_bad_messages_recover_without_echoing_arguments(self):
        replies = self.exchange(
            "{", "[]", CANARY * 4096, rpc("unexpected", _meta=META), invoke(CANARY),
            invoke("serial_status", serial="../" + CANARY), rpc("ping"))
        self.assertEqual([r["error"]["code"] for r in replies[:5]], [-32700, -32600, -32600, -32601, -32602])
        self.assertTrue(replies[5]["result"]["isError"])
        self.assertEqual(replies[-1]["result"], {})


if __name__ == "__main__":
    unittest.main()
