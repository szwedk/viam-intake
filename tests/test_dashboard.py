"""Dashboard contract on ephemeral loopback, with a private fake home and no SSH."""
import base64
from contextlib import redirect_stdout
import hashlib
import http.client
import io
import json
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

import app
import card
import receive_g1
import release
import station

PIN = "ssh-ed25519 " + base64.b64encode(
    b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"x" * 32
).decode()
SECRET = "NeverShowSecret123"
SSID = "RoboStore-G1EDU-ABCDEF01"
FORM = dict(profile="unitree-dev", model="G1 EDU", serial="UNIT-01", host="pc2.example.invalid",
            key="receiving", user="technician", host_key=PIN, verified=True)
INFO = dict(hostname="ubuntu", arch="aarch64", cpu="ARM", board_model="NVIDIA Jetson Orin NX",
            nm_version="1.36.6", pc2_ethernet=True, has_viam=False, device_id="012345abcdef",
            wifi=[dict(interface="wlan0", state="connected", ap=True),
                  dict(interface="wlan1", state="disconnected", ap=True),
                  dict(interface="wlan2", state="unmanaged", ap=True)],
            extra=SECRET)


def manifest_job(number=0, **changes):
    # Give each fixture a distinct, structurally valid public pin. No private key material.
    wire = base64.b64decode(PIN.split()[1])[:-32] + hashlib.sha256(str(number).encode()).digest()
    pin = "ssh-ed25519 " + base64.b64encode(wire).decode() if number else PIN
    job = dict(profile="unitree-dev", model="G1 EDU", serial=f"DEMO-{number:03}",
               host=f"pc2-{number}.example.invalid", user=FORM["user"], identity=FORM["key"],
               host_key=pin, device_id=f"{number+1:012x}", interface="wlan0")
    return {**job, **changes}


def fixture_bundle(path, offline):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("__main__.py", "raise SystemExit('fixture only')")
        z.writestr("receive_g1.py", (app.BASE / "receive_g1.py").read_bytes())
        z.writestr("release.py", "VERSION = '1.2.3'\n")
        if offline:
            for arch in ("aarch64", "x86_64"):
                z.writestr("viam-agent-v1.2.3-" + arch, b"fixture")
    path.with_suffix(".pyz.sha256").write_text(hashlib.sha256(path.read_bytes()).hexdigest()
                                              + "  " + path.name + "\n")


class DashboardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home / "station"
        station.init(self.root)
        self.key = self.home / ".ssh" / FORM["key"]
        self.key.parent.mkdir(mode=0o700)
        station.publish(self.key, SECRET)
        self.enable(patch.object(Path, "home", return_value=self.home))
        self.remote = self.enable(patch.object(station, "run_remote", return_value=INFO))
        # Never run an actual SSH binary even if the HTTP implementation changes.
        self.enable(patch("station.subprocess.run", side_effect=AssertionError("Unexpected subprocess")))
        for name in ("ONLINE", "OFFLINE"):
            local = self.home / getattr(app, name).name
            fixture_bundle(local, name == "OFFLINE")
            self.enable(patch.object(app, name, local))
        self.console = app.Console(self.root)
        self.server = app.Server(("127.0.0.1", 0), app.Handler)
        self.server.console = self.console
        lookup = socket.getaddrinfo

        def loopback_only(host, port, *args, **kwargs):
            self.assertEqual((host, port), self.server.server_address, "Unexpected network lookup")
            return lookup(host, port, *args, **kwargs)

        self.enable(patch.object(socket, "getaddrinfo", loopback_only))
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)
        self.host = f"127.0.0.1:{self.server.server_port}"
        self.session = self.console.token
        self.session = self.request("/api/register", dict(
            name="Test Operator", email="tech@example.invalid", station="Test station",
            password="Only a temporary fixture password."
        ))["token"]

    def enable(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def request(self, path, fields=None, *, headers=None, status=200, private_card=False):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=4)
        config = {"Host": self.host}
        body = None
        if fields is not None:
            config.update({"Origin": "http://" + self.host, "X-Intake-Session": self.session,
                           "Content-Type": "application/json"})
            body = fields if isinstance(fields, bytes) else json.dumps(fields).encode()
        config.update(headers or {})
        try:
            connection.request("GET" if body is None else "POST", path, body=body,
                               headers={key: value for key, value in config.items() if value is not None})
            reply = connection.getresponse()
            data = reply.read()
            self.assertEqual(reply.status, status, path)
            self.assertEqual(reply.getheader("Cache-Control"), "no-store")
            self.assertEqual(reply.getheader("X-Content-Type-Options"), "nosniff")
            self.assertEqual(reply.getheader("Cross-Origin-Resource-Policy"), "same-origin")
            self.assertIn("frame-ancestors 'none'", reply.getheader("Content-Security-Policy"))
            if path.endswith(".zip") and status == 200:
                self.assertEqual(reply.getheader("Content-Type"), "application/zip")
                self.assertEqual(reply.getheader("Content-Disposition"), f'attachment; filename="{path[1:]}"')
            for forbidden in (self.console.token, PIN, str(self.key)):
                self.assertFalse(forbidden.encode() in data, "Unexpected station secret in response")
            if not private_card:
                for forbidden in (SECRET, SSID):
                    self.assertFalse(forbidden.encode() in data, "Unexpected private card data in response")
            if reply.getheader("Content-Type").startswith("application/json"):
                return json.loads(data)
            return data
        finally:
            connection.close()

    def probe(self):
        return self.request("/api/probe", FORM)["probe"]

    def approve(self, token, status=200, **changes):
        fields = dict(probe=token, serial=FORM["serial"], interface="wlan1", confirm="APPROVE")
        return self.request("/api/approve", {**fields, **changes}, status=status)

    def test_local_origin_session_and_body_limits(self):
        for invalid in ({"Origin": None}, {"Origin": "null"}, {"Origin": "https://example.invalid"},
                        {"Origin": "http://localhost:" + str(self.server.server_port)},
                        {"Host": "example.invalid", "Origin": "http://example.invalid"},
                        {"X-Intake-Session": None}, {"X-Intake-Session": "incorrect"},
                        {"Content-Type": "text/plain"}):
            with self.subTest(headers=invalid):
                self.request("/api/probe", FORM, headers=invalid, status=403)
        self.request("/api/probe", b"{}" + b" " * 16384, status=413)
        self.request("/api/probe", b"{", status=400)
        self.request("/api/probe", [], status=400)
        self.request("/health", headers={"Host": "example.invalid"}, status=403)
        self.remote.assert_not_called()
        self.assertFalse(self.console.pending)
        self.assertEqual(self.request("/api/queue", {})["jobs"], [])

    def test_public_routes_are_limited(self):
        health = self.request("/health")
        self.assertEqual(health["challenge"], hashlib.sha256(self.console.token.encode()).hexdigest())
        self.assertEqual(health["station"], "robostore-intake")
        self.assertEqual(self.request("/favicon.svg"), (app.WEB / "favicon.svg").read_bytes())
        home = app.WEB / "index.html"
        if not home.is_file():
            home = self.home / "index.html"
            home.write_text("<title>Intake fixture</title>")
        with patch.object(app, "WEB", home.parent):
            self.assertEqual(self.request("/"), home.read_bytes())
        for path in ("/app.py", "/web/favicon.svg", "/dashboard.json", "/api/queue",
                     "/cards/UNIT-01.html", "/dist/RoboStore-Viam.pyz", "/unlisted.unknown"):
            self.request(path, status=404)
        self.request("/api/unknown", {}, status=404)
        self.remote.assert_not_called()

    def test_cable_pair_only_does_not_queue_or_overwrite_a_claim(self):
        profile = self.request("/api/me", {})["profile"]
        self.request("/api/profile", dict(profile, key=self.key.name, user=FORM["user"]))
        fields = dict(model="G1-D", pair=True)
        info = dict(INFO, configured=False, has_viam=True, identity_source="jetson-serial",
                    nm_version="1.22.10", wifi=[dict(INFO["wifi"][0], ap=False)],
                    links=[dict(kind="ethernet", mac="02:00:00:00:00:04")])
        with patch.object(station, "trusted_cable_key", return_value=PIN):
            self.remote.return_value = dict(info, configured=True)
            self.request("/api/cable", fields, status=409)
            self.assertFalse((self.root / "paired").exists())
            self.remote.return_value = info
            result = self.request("/api/cable", fields)
        self.assertEqual(result["id"], INFO["device_id"])
        station.private(self.root / "paired" / (result["id"] + ".json"))
        self.assertEqual(app.job_labels(self.root), [])
        self.assertTrue(all(call.kwargs == {"probe": True} for call in self.remote.call_args_list))

    def test_interactive_staging_failure_never_goes_to_background_worker(self):
        job = manifest_job(identity=str(self.key))
        with patch.object(station, "take_job", side_effect=station.Offline):
            with self.assertRaisesRegex(station.Rejected, "held"):
                self.console.stage_bundle(job, self.session)
        self.assertEqual(list((self.root / "inbox").iterdir()), [])
        self.assertEqual(app.job_labels(self.root)[0]["status"], "Held")
        with self.assertRaisesRegex(station.Rejected, "Duplicate"):
            self.console.stage_bundle(job, self.session)

    def customer_fixture(self):
        import devices
        ethernet, wifi = "02:00:00:00:00:01", "02:00:00:00:00:02"
        job = manifest_job(identity=str(self.key), host="192.168.123.164")
        info = dict(INFO, configured=False, agent_state="inactive", python_version="3.10", server_process=False,
                    agent_enabled=False, customer_ready=False, customer_staged=False,
                    wifi=[dict(INFO["wifi"][0], driver="iwlwifi")],
                    device_id=job["device_id"], identity_source="jetson-serial", hotspot_port_busy=False,
                    links=[dict(kind="ethernet", mac=ethernet), dict(kind="wifi", mac=wifi)])
        devices.remember(self.root, job, info)
        self.enable(patch.object(station, "cable_interface", return_value="en7"))
        self.neighbors = self.enable(patch.object(devices, "neighbors",
                                                 return_value={ethernet:[job["host"]], wifi:["10.0.0.2"]}))
        self.customer_job = job
        self.customer_request = dict(id=job["device_id"], nodes=["customer-handoff"])
        self.customer_before = info
        self.customer_after = dict(info, has_viam=True, agent_version=release.VERSION, staged_hotspot=True,
                                   agent_enabled=True, customer_ready=True, customer_staged=True)
        ssid = "viam-setup-g1edu-abcdef012345"
        self.customer_report = dict(status="customer-ready", hotspot_test="passed", next_boot="armed",
                                    unclaimed=True, agent=release.VERSION, ssid=ssid, factory_wifi_guard=False,
                                    device_id=job["device_id"],
                                    card_html=card.render(job["model"], job["serial"], ssid, SECRET))

    def prepare_fixture(self, paired=False):
        self.customer_fixture()
        profile = self.request("/api/me", {})["profile"]
        self.request("/api/profile", dict(profile, key=self.key.name, user=FORM["user"]))
        self.pin = self.enable(patch.object(station, "trusted_cable_key", return_value=PIN))
        if not paired:
            device = self.customer_job["device_id"]
            (self.root / "paired" / (device + ".json")).unlink()
            self.customer_job.update(serial="ID-" + device.upper())
            self.customer_report.update(card_html=card.render("G1 EDU", self.customer_job["serial"],
                                                             self.customer_report["ssid"], SECRET))
        return "/api/prepare-customer", {"model": "G1 EDU"}

    def test_one_action_over_ethernet_reuses_verified_handoff(self):
        path, fields = self.prepare_fixture()
        self.remote.side_effect = [self.customer_before, self.customer_report, self.customer_after,
                                   self.customer_after]
        result = self.request(path, fields)
        self.assertEqual((result["status"], result["next_boot"], result["hotspot_test"], result["unclaimed"]),
                         ("customer-ready", "armed", "passed", True))
        self.assertEqual(result["serial"], self.customer_job["serial"])
        self.assertNotIn(self.customer_report["ssid"], json.dumps(result))
        self.assertEqual(self.request(path, fields), result)
        probe = {"probe": True, "wired": True}
        calls = self.remote.call_args_list
        self.assertEqual([c.kwargs for c in calls], [probe, {"customer": True}, probe, probe])
        self.assertTrue(all(c.args[0]["host"] == receive_g1.PC2_ADDRESS and c.args[0]["host_key"] == PIN
                            for c in calls))
        self.assertEqual(calls[1].args, (self.customer_job, self.console.offline))
        for subdir in ("inbox", "held", "paired"):
            self.assertFalse(list((self.root / subdir).glob("*.json")))
        self.assertEqual(self.request("/api/card", dict(serial=result["serial"]), private_card=True)["html"],
                         self.customer_report["card_html"])

    def test_one_action_reuses_pairing_and_refuses_model_change(self):
        path, fields = self.prepare_fixture(paired=True)
        self.remote.side_effect = [self.customer_before, self.customer_before, self.customer_report, self.customer_after]
        self.request(path, {"model": "G1-D"}, status=409)
        self.assertEqual(self.request(path, fields)["serial"], self.customer_job["serial"])

    def test_ethernet_intake_all_preset_roles_and_other_models(self):
        import intake
        path, _ = self.prepare_fixture()
        self.request("/api/intake-options", {}, headers={"X-Intake-Session": "wrong"}, status=403)
        choices = self.request("/api/intake-options", {})
        self.assertEqual(choices["g1_host"], receive_g1.PC2_ADDRESS)
        rows = choices["models"]
        self.assertEqual(rows, list(receive_g1.MODEL_PRESETS))
        self.assertEqual({p["brand"] for p in rows}, {"Unitree", "AgiBot"})
        for brand in ("Unitree", "AgiBot"):
            rows.append(dict(brand=brand, model="New Model 55", profiles=[brand.lower()+"-companion"]))
        number = 0
        for entry in rows:
            for role in entry["profiles"]:
                number += 1
                model = entry["model"]
                with self.subTest(brand=entry["brand"], model=model, profile=role):
                    pin = manifest_job(number)["host_key"]
                    self.pin.return_value = pin
                    host = "192.168.45.17"
                    device = f"{number:012x}"
                    info = dict(self.customer_before, device_id=device, identity_source="machine-id",
                                pc2_ethernet=False, board_model="", hostname="linux-dev")
                    if role == "unitree-dev" and model in ("G1 EDU", "G1-D"):
                        info.update(pc2_ethernet=True, identity_source="jetson-serial",
                                    board_model="NVIDIA Jetson Orin NX")
                        host = receive_g1.PC2_ADDRESS
                    elif role == "h2-plus-pc2":
                        info.update(hostname="unitree-h2-pc2", arch="x86_64", cpu="Intel Core i7-1355U")
                    serial = "ID-" + device.upper()
                    ssid = intake.customer_ssid_prefix(model) + device
                    page = card.render(model, serial, ssid, SECRET)
                    reply = dict(self.customer_report, device_id=device, ssid=ssid, card_html=page)
                    after = dict(info, agent_enabled=True, has_viam=True, customer_ready=True,
                                 customer_staged=True, staged_hotspot=True, agent_version=release.VERSION)
                    self.remote.reset_mock()
                    self.remote.side_effect = [info, reply, after]
                    fields = dict(model=model, profile=role, host=host)
                    result = self.request(path, fields)
                    self.assertEqual((result["serial"], result["status"], result["unclaimed"]),
                                     (serial, "customer-ready", True))
                    self.pin.assert_called_with(host)
                    first, transfer, last = self.remote.call_args_list
                    self.assertEqual(first.kwargs, {"probe":True, "wired":True})
                    self.assertEqual(last.kwargs, first.kwargs)
                    self.assertEqual(transfer.kwargs, {"customer": True})
                    self.assertEqual(transfer.args[1], self.console.offline)
                    self.assertEqual(last.args[0], transfer.args[0])
                    for k, value in dict(fields, device_id=device, host_key=pin).items():
                        self.assertEqual(transfer.args[0][k], value)
                    self.assertEqual((self.root/"cards"/(serial+".html")).read_text(), page)
        self.assertEqual(len(app.job_labels(self.root)), number)

    def test_invalid_cross_brand_unknown_or_unrouted_target_never_reaches_ssh(self):
        path, _ = self.prepare_fixture()
        target = dict(host="192.168.5.2", profile="agibot-dev", model="G2")
        for changed in (dict(model="A3"), dict(model="X2 EDU"), dict(model="G1 EDU"),
                        dict(model="Go2"), dict(model="Unapproved"), dict(model="PC1"),
                        dict(profile="unitree-companion"), dict(profile="not-a-role"),
                        dict(model="G2", user="root"), dict(host="8.8.8.8"), dict(host=""),
                        dict(host="example.invalid"), dict(host="127.0.0.1"), dict(host="0.0.0.0"),
                        dict(host="10.0.0.1 -X"), dict(host=None), dict(model=[])):
            with self.subTest(changed=changed):
                self.request(path, dict(target, **changed), status=409)
        self.pin.assert_not_called()
        with patch.object(station, "cable_interface", side_effect=station.Rejected("Not wired")):
            self.request(path, target, status=409)
        self.remote.assert_not_called()

    def test_explicit_profile_refuses_a_paired_key_on_another_device(self):
        path, fields = self.prepare_fixture(paired=True)
        self.remote.return_value = dict(self.customer_before, device_id="abc123000111")
        self.request(path, dict(fields, profile="unitree-dev", host=receive_g1.PC2_ADDRESS), status=409)
        self.assertEqual(self.remote.call_count, 1)
        self.assertEqual(app.job_labels(self.root), [])

    def test_one_action_requires_valid_label_profile_and_trust(self):
        path = "/api/prepare-customer"
        fields = {"model": "G1-D"}
        self.request(path, fields, headers={"X-Intake-Session": "incorrect"}, status=403)
        self.request(path, fields, status=409)
        self.prepare_fixture()
        for invalid in ({}, dict(fields, host="pc1"), dict(fields, force=True), {"model":"G1"}):
            self.request(path, invalid, status=409)
        with self.console.delivery:
            self.request(path, fields, status=409)
        self.pin.assert_not_called()
        self.pin.side_effect = station.Rejected("Unverified PC2 key")
        self.request(path, fields, status=409)
        self.remote.assert_not_called()

    def test_one_action_stops_before_install_on_unsafe_target(self):
        path, fields = self.prepare_fixture()
        for change in (dict(configured=True), dict(configured=None), dict(identity_source="other"),
                       dict(hostname="motion-pc1"), dict(hostname="g1-d-pc2"), dict(pc2_ethernet=False),
                       dict(has_viam=True), dict(server_process=True), dict(hotspot_port_busy=True),
                       dict(nm_version="1.22.10"), dict(wifi=INFO["wifi"]),
                       dict(wifi=[dict(INFO["wifi"][0], driver="rtl8852bu")])):
            with self.subTest(change=change):
                self.remote.return_value = dict(self.customer_before, **change)
                self.request(path, fields, status=409)
        self.remote.side_effect = station.Offline()
        self.request(path, fields, status=409)
        self.assertTrue(all(c.kwargs == {"probe":True, "wired":True} for c in self.remote.call_args_list))
        self.assertEqual(app.job_labels(self.root), [])

    def test_one_action_does_not_accept_older_portal_or_a_different_board(self):
        path, fields = self.prepare_fixture()
        old = dict(self.customer_report, ssid=SSID,
                   card_html=card.render(fields["model"], self.customer_job["serial"], SSID, SECRET))
        self.remote.side_effect = [self.customer_before, old]
        self.request(path, fields, status=409)
        self.remote.side_effect = [self.customer_after, self.customer_report,
                                   dict(self.customer_after, device_id="ff1234567890")]
        self.request(path, fields, status=409)
        self.assertEqual(self.remote.call_count, 5)
        self.assertFalse(list((self.root/"done").iterdir()))
        self.assertFalse(list((self.root/"cards").iterdir()))

    def test_customer_handoff_uses_pinned_wired_session_and_private_card(self):
        self.customer_fixture()
        self.remote.side_effect = [self.customer_before, self.customer_report, self.customer_after]
        result = self.request("/api/send", self.customer_request)
        self.assertEqual((result["status"], result["hotspot_test"]), ("customer-ready", "passed"))
        calls = self.remote.call_args_list
        self.assertEqual([c.kwargs for c in calls], [{"probe": True, "wired": True}, {"customer": True},
                                                     {"probe": True, "wired": True}])
        self.assertTrue(all(c.args[0] == self.customer_job for c in calls))
        self.assertEqual(calls[1].args[1], self.console.offline)
        self.remote.side_effect = None
        self.remote.return_value = self.customer_after
        state = self.request("/api/devices", {})["devices"][0]["customer"]
        self.assertEqual((state["status"], state["serial"]), ("customer-ready", result["serial"]))
        self.assertEqual(self.request("/api/queue", {})["jobs"][0]["status"], "Tested")
        fields = dict(serial=result["serial"])
        self.assertEqual(self.request("/api/card", fields, private_card=True)["html"],
                         self.customer_report["card_html"])
        for change in (dict(configured=True), dict(server_process=True), dict(agent_enabled=False),
                       dict(customer_staged=False), dict(customer_ready=False), dict(hotspot_port_busy=True)):
            with self.subTest(change=change):
                self.remote.return_value = dict(self.customer_after, **change)
                self.assertEqual(self.request("/api/devices", {})["devices"][0]["customer"]["status"], "blocked")
        marker = self.root / "done" / (result["serial"] + ".customer")
        station.private(marker)
        self.assertNotIn(SECRET, marker.read_text())
        marker.write_text("{}")
        self.remote.return_value = self.customer_after
        self.assertEqual(self.request("/api/devices", {})["devices"][0]["customer"]["status"], "blocked")
        self.assertEqual(self.request("/api/queue", {})["jobs"][0]["status"], "Review")
        self.request("/api/card", fields, status=409)

    def test_customer_refuses_wifi_mixed_nodes_and_ineligible_or_claimed_computers(self):
        self.customer_fixture()
        path = "/api/send"
        self.request(path, dict(self.customer_request, nodes=["agent", "customer-handoff"]), status=409)
        with patch.object(self.neighbors, "return_value", {"02:00:00:00:00:02":["10.0.0.2"]}):
            self.request(path, self.customer_request, status=409)
        self.remote.assert_not_called()
        for change in (dict(configured=True), dict(configured=None), dict(agent_state="active"),
                       dict(hotspot_port_busy=True), dict(nm_version="1.22.10"), dict(python_version="3.8"),
                       dict(server_process=None), dict(wifi=[dict(INFO["wifi"][0], driver="rtl8852bu")]),
                       dict(has_viam=True, staged_hotspot=True, agent_enabled=True, agent_version=release.VERSION),
                       dict(has_viam=True, agent_only=True), dict(hostname="unitree-pc1"), dict(pc2_ethernet=False)):
            with self.subTest(change=change):
                self.remote.return_value = dict(self.customer_before, **change)
                self.request(path, self.customer_request, status=409)
        self.assertTrue(all(c.kwargs == {"probe":True, "wired":True} for c in self.remote.call_args_list))
        self.assertFalse(app.job_labels(self.root))

    def test_customer_partial_failure_is_held_for_explicit_identical_retry_only(self):
        self.customer_fixture()
        for change in (dict(hotspot_test="failed"), dict(next_boot="disabled"), dict(unclaimed=1),
                       dict(device_id=None), dict(factory_wifi_guard=True),
                       dict(status="staged"), dict(agent="0.0.1"), dict(card_html="<script>bad</script>")):
            self.remote.side_effect = [self.customer_before, dict(self.customer_report, **change)]
            self.request("/api/send", self.customer_request, status=409)
            self.assertFalse(list((self.root / "cards").iterdir()))
        for change in (dict(agent_state="active"), dict(agent_enabled=False), dict(customer_ready=False),
                       dict(configured=True), dict(server_process=None), dict(hotspot_port_busy=True)):
            self.remote.side_effect = [self.customer_before, self.customer_report, dict(self.customer_after, **change)]
            self.request("/api/send", self.customer_request, status=409)
        self.assertFalse(list((self.root / "inbox").iterdir()))
        self.assertEqual(app.job_labels(self.root)[0]["status"], "Held")
        self.remote.side_effect = [self.customer_after, self.customer_report, self.customer_after]
        self.assertEqual(self.request("/api/send", self.customer_request)["status"], "customer-ready")

    def test_customer_recovers_interrupted_publication_only_with_matching_card(self):
        self.customer_fixture()
        job = dict(self.customer_job, host="10.0.0.2")
        station.publish(self.root / "done" / (job["serial"]+".json"), json.dumps(job))
        station.publish(self.root / "cards" / (job["serial"]+".html"), self.customer_report["card_html"])
        wrong = card.render(self.customer_job["model"], self.customer_job["serial"], SSID, "X"*18)
        self.remote.side_effect = [self.customer_after, dict(self.customer_report, card_html=wrong)]
        self.request("/api/send", self.customer_request, status=409)
        self.assertEqual(app.job_labels(self.root)[0]["status"], "Staged")
        self.remote.side_effect = [self.customer_after, self.customer_report, self.customer_after]
        self.assertEqual(self.request("/api/send", self.customer_request)["status"], "customer-ready")

    def test_cable_requires_profile_pin_and_one_fresh_hardware_identity(self):
        path, fields = "/api/cable", {"model": "G1-D"}
        self.request(path, fields, headers={"X-Intake-Session": None}, status=403)
        self.request(path, fields, status=409)
        profile = self.request("/api/me", {})["profile"]
        self.request("/api/profile", dict(profile, key=self.key.name, user=FORM["user"]))
        for bad in ({"model": "G1"}, {**fields, "host": "example.invalid"}):
            self.request(path, bad, status=409)
        with patch.object(station, "trusted_cable_key", side_effect=station.Rejected("Untrusted")):
            self.request(path, fields, status=409)
        self.remote.assert_not_called()
        info = dict(INFO, wifi=INFO["wifi"][:1], identity_source="jetson-serial")
        with patch.object(station, "trusted_cable_key", return_value=PIN):
            for change in (dict(wifi=INFO["wifi"]), dict(has_viam=True), dict(pc2_ethernet=False),
                           dict(identity_source="machine-id"), dict(hostname="pc1")):
                self.remote.return_value = {**info, **change}
                self.request(path, fields, status=409)
            self.assertFalse(self.console.wake.is_set())
            self.remote.return_value = info
            unit = "ID-" + info["device_id"].upper()
            self.assertEqual(self.request(path, fields), {"queued": [unit]})
            record = json.loads((self.root / "inbox" / (unit + ".json")).read_bytes())
            self.assertEqual(record, dict(host=receive_g1.PC2_ADDRESS, user=FORM["user"], host_key=PIN,
                            identity=str(self.key), model="G1-D", profile="unitree-dev", serial=unit,
                            interface="wlan0", device_id=info["device_id"]))
            self.assertTrue(all(call.kwargs == {"probe": True} for call in self.remote.call_args_list))
            self.request(path, fields, status=409)

    def test_batch_failure_rolls_back_new_files_and_preserves_other_records(self):
        original = station.publish
        def fail_second(path, data):
            if path.name == "DEMO-001.json":
                raise OSError
            original(path, data)
        with patch.object(station, "publish", side_effect=fail_second):
            self.request("/api/import", {"jobs": [manifest_job(), manifest_job(1)]}, status=400)
        self.assertFalse(list((self.root / "inbox").iterdir()))
        self.assertFalse(self.console.wake.is_set())
        old = self.root / "held" / "renamed.json"
        original(old, json.dumps(manifest_job()))
        self.request("/api/import", {"jobs": [manifest_job(2, serial="demo-000")]}, status=409)
        self.assertTrue(old.exists())
        self.remote.assert_not_called()

    def test_watching_tracks_live_worker_even_when_idle(self):
        def watching():
            return self.request("/api/queue", {})["watching"]

        self.assertIs(watching(), False)
        worker = self.console.worker_thread = threading.Thread(target=self.console.worker, daemon=True)
        self.assertIs(watching(), False)
        worker.start()
        try:
            self.assertIs(watching(), True)
            self.assertFalse(self.console.active)
        finally:
            self.console.stopping.set()
            self.console.wake.set()
            worker.join(timeout=3)
        self.assertFalse(worker.is_alive())
        self.assertIs(watching(), False)
        self.remote.assert_not_called()

    def test_import_requires_session_origin_and_valid_batch_size(self):
        body = {"jobs": [manifest_job()]}
        self.request("/api/import", status=404)
        for headers in ({"Origin": None}, {"Origin": "https://example.invalid"},
                        {"X-Intake-Session": None}, {"X-Intake-Session": self.console.token}):
            self.request("/api/import", body, headers=headers, status=403)
        limit = 512 * 1024
        self.request("/api/import", body, headers={"Content-Length": str(limit + 1)}, status=413)
        jobs = [manifest_job(i) for i in range(101)]
        for invalid in ({"jobs": []}, {"jobs": jobs}, {"jobs": "invalid"}, {**body, "extra": SECRET}):
            self.request("/api/import", invalid, status=409)
        self.assertFalse(self.console.wake.is_set())
        self.assertEqual(self.request("/api/queue", {})["jobs"], [])
        valid = json.dumps({"jobs": jobs[:100]}).encode().ljust(limit)
        self.assertEqual(self.request("/api/import", valid), {"queued": [j["serial"] for j in jobs[:100]]})
        self.assertEqual(len(self.request("/api/queue", {})["jobs"]), 100)
        self.assertTrue(self.console.wake.is_set())
        self.remote.assert_not_called()

    def test_import_normalizes_identity_and_uses_profile_defaults_without_probing(self):
        profile = self.request("/api/me", {})["profile"]
        default = self.key.with_name("default_key")
        station.publish(default, SECRET)
        self.request("/api/profile", dict(profile, key=default.name, user="operator"))
        inherited = manifest_job(3)
        del inherited["identity"], inherited["user"]
        jobs = [manifest_job(), manifest_job(1, identity="~/.ssh/" + self.key.name),
                manifest_job(2, identity=str(self.key), profile="h2-plus-pc2", model="H2 Plus"), inherited]
        self.assertEqual(self.request("/api/import", {"jobs": jobs}),
                         {"queued": [j["serial"] for j in jobs]})
        for job in jobs:
            path = self.root / "inbox" / (job["serial"] + ".json")
            station.private(path)
            saved = json.loads(path.read_bytes())
            expected = dict(job, identity=str(default if job is inherited else self.key),
                            user=job.get("user", "operator"))
            self.assertEqual(saved, expected)
            self.assertEqual(station.validate(saved), expected)
        self.assertTrue(self.console.wake.is_set())
        self.assertFalse(self.console.pending)
        self.remote.assert_not_called()

    def test_import_rejects_unsafe_identity_profile_or_duplicate_before_publishing_any_job(self):
        outside = self.home / "outside"
        station.publish(outside, SECRET)
        (self.key.parent / "alias").symlink_to(outside)
        nested = self.key.parent / "sub" / "key"
        nested.parent.mkdir()
        station.publish(nested, SECRET)
        first = manifest_job()
        invalid = [dict(identity=value) for value in (
            "alias", "../outside", "~/.ssh/../outside", str(outside), str(nested), "sub/key",
            str(self.key.parent / "../outside"), "~/.ssh/sub/key")]
        invalid += [dict(model="G1"), dict(model="AgiBot X2", profile="agibot-dev"),
                    dict(model="A3", profile="agibot-dev"), dict(model="H2 Plus"),
                    dict(profile="h2-plus-pc2"), dict(extra=SECRET), dict(host_key="unverified"),
                    dict(interface="bad radio"), dict(serial=first["serial"]),
                    dict(device_id=first["device_id"]), dict(host_key=PIN + " another-comment")]
        with patch.object(station, "publish", wraps=station.publish) as publish:
            for change in invalid:
                with self.subTest(change=change):
                    self.request("/api/import", {"jobs": [first, manifest_job(1, **change)]}, status=409)
            publish.assert_not_called()
        self.assertFalse(self.console.wake.is_set())
        self.assertEqual(self.request("/api/queue", {})["jobs"], [])
        self.remote.assert_not_called()

    def test_import_protects_existing_jobs_and_private_cards(self):
        record = manifest_job(identity=str(self.key))
        for folder in ("inbox", "done", "held", "cards"):
            card_only = folder == "cards"
            path = self.root / folder / (record["serial"] + (".html" if card_only else ".json"))
            original = SECRET if card_only else json.dumps(record)
            station.publish(path, original)
            for name in (("serial",) if card_only else ("serial", "device_id", "host_key")):
                with self.subTest(folder=folder, conflict=name):
                    duplicate = manifest_job(1, **{name: record[name]})
                    self.request("/api/import", {"jobs": [manifest_job(2), duplicate]}, status=409)
                    self.assertEqual(path.read_text(), original)
                    self.assertFalse(self.console.wake.is_set())
            path.unlink()
            self.assertFalse(list((self.root / "inbox").iterdir()))
        self.remote.assert_not_called()

    def test_invalid_operator_inputs_stop_before_ssh(self):
        (self.key.parent / "alias").symlink_to(self.key)
        for change in (dict(key="../outside"), dict(key=str(self.key)), dict(key="alias"),
                       dict(host="bad host"), dict(user="person@elsewhere"),
                       dict(host_key="unverified"), dict(verified=False), dict(verified=1),
                       dict(serial="bad serial"), dict(profile="platform"), dict(model="")):
            with self.subTest(change=change):
                self.request("/api/probe", {**FORM, **change}, status=409)
        self.key.chmod(0o644)
        self.request("/api/probe", FORM, status=409)
        self.key.unlink()
        self.request("/api/probe", FORM, status=400)
        self.remote.assert_not_called()
        self.assertFalse(self.console.pending)

    def test_g1_requires_fresh_authorized_edu_pc2(self):
        for change in (dict(pc2_ethernet=False), dict(board_model="Unknown"),
                       dict(has_viam=True), dict(hostname="unitree-g1-pc1"), dict(wifi=[])):
            self.remote.return_value = {**INFO, **change}
            self.request("/api/probe", FORM, status=409)
        self.remote.return_value = INFO
        self.request("/api/probe", {**FORM, "model": "G1"}, status=409)
        self.remote.side_effect = station.Offline
        self.request("/api/probe", FORM, status=409)
        self.assertFalse(self.console.pending)
        self.assertEqual(self.request("/api/queue", {})["jobs"], [])

    def test_approval_binds_serial_confirmation_and_checked_radio(self):
        for mismatch in (dict(serial="OTHER"), dict(confirm="YES"), dict(interface="wlan2")):
            self.approve(self.probe(), status=409, **mismatch)
        pending = self.probe()
        with patch.object(app.time, "monotonic", return_value=self.console.pending[pending][0] + 1):
            self.approve(pending, status=409)
        self.assertEqual(self.request("/api/queue", {})["jobs"], [])
        self.assertFalse(self.console.wake.is_set())

    def test_approved_job_stages_once_and_card_stays_private(self):
        address = {}
        def fake_probe(target, bundle, *, probe):
            address.update(target)
            return INFO
        self.remote.side_effect = fake_probe
        result = self.request("/api/probe", FORM)
        self.remote.assert_called_once()
        self.assertEqual(self.remote.call_args.args[1], self.console.online)
        self.assertEqual(self.remote.call_args.kwargs, {"probe": True})
        self.assertEqual(address, dict(host=FORM["host"], identity=str(self.key),
                                       host_key=PIN, user=FORM["user"]))
        self.assertEqual([x["interface"] for x in result["wifi"]], ["wlan0", "wlan1"])
        self.assertNotIn("extra", result["info"])
        self.assertEqual(self.request("/api/queue", {})["jobs"], [])
        proof = result["probe"]
        self.assertEqual(self.approve(proof), {"queued": "UNIT-01"})
        self.assertTrue(self.console.wake.is_set())
        self.approve(proof, status=409)
        self.approve(self.probe(), status=409)
        path = self.root / "inbox/UNIT-01.json"
        station.private(path)
        job = json.loads(path.read_bytes())
        self.assertEqual(job["interface"], "wlan1")
        self.assertEqual(job["device_id"], INFO["device_id"])
        self.assertEqual(job["identity"], str(self.key))
        self.assertEqual(self.request("/api/queue", {})["jobs"][0]["status"], "Pending")
        page = card.render(job["model"], job["serial"], SSID, SECRET)
        self.remote.reset_mock()
        self.remote.side_effect = None
        self.remote.return_value = dict(status="staged", ssid=SSID, card_html=page)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(station.sweep(self.root, self.console.offline), 0)
            self.assertEqual(station.sweep(self.root, self.console.offline), 0)
        self.remote.assert_called_once_with(job, self.console.offline)
        listing = self.request("/api/queue", {})["jobs"]
        self.assertEqual(len(listing), 1)
        self.assertEqual(set(listing[0]), {"serial", "received", "status", "card"})
        self.assertEqual((listing[0]["status"], listing[0]["card"]), ("Staged", True))
        fields = dict(serial=job["serial"])
        self.request("/api/card", fields, headers={"X-Intake-Session": None}, status=403)
        self.assertEqual(self.request("/api/card", fields, private_card=True), {"html": page})
        saved = self.root / "cards/UNIT-01.html"
        station.private(saved)
        saved.write_text(page + "<p>Changed</p>")
        self.request("/api/card", fields, status=409)
        saved.unlink()
        saved.symlink_to(self.key)
        self.request("/api/card", fields, status=409)

    def test_robot_archive_contains_only_offline_launch_files_and_guide(self):
        station.publish(self.root / "cards/UNIT-01.html", SECRET)
        station.publish(self.root / "inbox/UNIT-01.json", json.dumps(manifest_job()))
        self.request("/Robot-Setup.zip", headers={"Host": "example.invalid"}, status=403)
        data = self.request("/Robot-Setup.zip")
        prefix = "Robot-Setup/"
        sources = ("receive_g1.py", "receive_auto.py", "Receive.sh")
        bundle = "dist/" + receive_g1.BUNDLE
        with zipfile.ZipFile(io.BytesIO(data)) as kit:
            self.assertIsNone(kit.testzip())
            self.assertCountEqual(kit.namelist(), [prefix + name for name in
                                                   (*sources, "START-HERE.txt", bundle, bundle + ".sha256")])
            for name in sources:
                self.assertEqual(kit.read(prefix + name), (app.BASE / name).read_bytes())
            guide = kit.read(prefix + "START-HERE.txt")
            for label in (b"Receive.sh", b"H2 Plus", b"G1 EDU", b"PC2"):
                self.assertIn(label, guide)
            for name in kit.namelist():
                contents = kit.read(name)
                for private in (SECRET, PIN, self.session, self.console.token, str(self.key), "tech@example.invalid"):
                    self.assertNotIn(private.encode(), contents)
            kit.extractall(self.home)
        work = self.home / "snapshot"
        work.mkdir()
        self.assertEqual(receive_g1.verified_copy(self.home / "Robot-Setup", work).read_bytes(),
                         self.console.offline)
        self.remote.assert_not_called()

    def test_usb_archive_contains_only_verified_installer_and_guide(self):
        station.publish(self.root / "cards/UNIT-01.html", SECRET)
        data = self.request("/G1-Setup.zip")
        with zipfile.ZipFile(io.BytesIO(data)) as kit:
            self.assertIsNone(kit.testzip())
            self.assertEqual(set(kit.namelist()), {
                "G1-Setup/receive_g1.py", "G1-Setup/START-HERE.txt",
                "G1-Setup/dist/" + receive_g1.BUNDLE,
                "G1-Setup/dist/" + receive_g1.BUNDLE + ".sha256"})
            self.assertIn(b"sudo /usr/bin/python3 -I receive_g1.py", kit.read("G1-Setup/START-HERE.txt"))
            self.assertEqual(kit.read("G1-Setup/receive_g1.py"), (app.BASE / "receive_g1.py").read_bytes())
            kit.extractall(self.home)
        work = self.home / "verify"
        work.mkdir()
        self.assertEqual(receive_g1.verified_copy(self.home / "G1-Setup", work).read_bytes(),
                         self.console.offline)
        app.OFFLINE.with_suffix(".pyz.sha256").write_text("0" * 64 + "  " + receive_g1.BUNDLE)
        with self.assertRaises(station.Rejected):
            app.checked(app.OFFLINE)

    @unittest.skipUnless((app.BASE / "dist" / receive_g1.BUNDLE).is_file(), "No local offline build")
    def test_built_usb_kit_preserves_real_release_pins(self):
        bundle = app.checked(app.BASE / "dist" / receive_g1.BUNDLE)
        with zipfile.ZipFile(io.BytesIO(app.usb_kit(bundle))) as kit:
            archive = kit.read("G1-Setup/dist/" + receive_g1.BUNDLE)
            self.assertEqual(hashlib.sha256(archive).digest(), hashlib.sha256(bundle).digest())
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            for arch, digest in release.SHA.items():
                agent = z.read(f"viam-agent-v{release.VERSION}-{arch}")
                self.assertEqual(hashlib.sha256(agent).hexdigest(), digest)
