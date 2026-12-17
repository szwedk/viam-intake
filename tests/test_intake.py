"""Check device selection, data protection and the staging boundary without root."""
import json
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import guard
import intake
import release


JOB = dict(profile="h2-plus-pc2", model="H2 Plus", serial="TEST-001",
           interface="wlan0", device_id="123456abcdef")
INFO = dict(arch="x86_64", hostname="unitree-H2-pc2", cpu="Intel(R) Core(TM) i7-1355U",
            nm_version="1.36.6", device_id=JOB["device_id"], has_viam=False,
            wifi=[dict(interface="wlan0", state="connected", ap=True)])


class IntakeTests(unittest.TestCase):
    def test_unprivileged_probe_checks_loaded_gate_and_private_evidence_without_reading_it(self):
        import customer
        properties = {"ActiveState": "active", "UnitFileState": "enabled", "DropInPaths": str(customer.GATE)}
        gate = SimpleNamespace(st_uid=0, st_size=len(customer.GATE_BODY), st_mode=stat.S_IFREG | 0o644)
        proof = SimpleNamespace(st_uid=0, st_size=120, st_nlink=1, st_mode=stat.S_IFREG | 0o600)

        def run(*args):
            return {"general": "1.36.6", "status": "wlan0:wifi:connected", "-lntu": "",
                    "GENERAL.DRIVER": "iwlwifi", "WIFI-PROPERTIES.AP": "yes"}[args[2] if args[-1] == "wlan0" else args[-1]]

        def read(path):
            self.assertEqual(path, customer.GATE, "No private file contents may be read.")
            return customer.GATE_BODY

        with patch("intake.platform.system", return_value="Linux"), \
                patch.object(Path, "is_dir", return_value=True), \
                patch.object(Path, "is_symlink", return_value=False), \
                patch.object(Path, "read_text", return_value="Hardware: ARM"), \
                patch.object(Path, "read_bytes", read), \
                patch.object(Path, "lstat", lambda p: {customer.GATE:gate, customer.READY:proof}[p]), \
                patch("intake.prop", side_effect=lambda _, p: properties.get(p, "not-found")), \
                patch("intake.present", return_value=False), patch("intake.hardware_fields", return_value={}), \
                patch("intake.device_identity", return_value={}), patch("intake.installed_version", return_value=""), \
                patch("intake.server_process", return_value=False), patch("intake.run", side_effect=run):
            probe = intake.inventory()
            self.assertIs(probe["server_process"], False)
            self.assertEqual(probe["wifi"][0]["driver"], "iwlwifi")
            for name in ("customer_staged", "customer_ready", "agent_enabled"):
                self.assertIs(probe[name], True)
            proof.st_mode = stat.S_IFLNK | 0o600
            properties.update(DropInPaths="", UnitFileState="disabled")
            probe = intake.inventory()
            for name in ("customer_staged", "customer_ready", "agent_enabled"):
                self.assertIs(probe[name], False)

    def test_probe_differentiates_cloned_jetsons_without_exporting_serial(self):
        machine = b"0123456789abcdef0123456789abcdef\n"
        files = {"machine-id": machine, "model": b"NVIDIA Jetson Orin NX\x00"}
        def run(*args):
            return {"general": "1.36.6", "status": "eth0:ethernet:connected",
                    "eth0": "192.168.123.164/24", "-lntu": ""}[args[-1]]

        with patch("intake.platform.system", return_value="Linux"), \
                patch("intake.platform.node", return_value="ubuntu"), \
                patch("intake.platform.machine", return_value="aarch64"), \
                patch.object(Path, "is_dir", return_value=True), \
                patch.object(Path, "read_text", return_value="Hardware: ARM"), \
                patch.object(Path, "read_bytes", lambda path: files[path.name]), \
                patch("intake.prop", side_effect=lambda _, p: "active" if p == "ActiveState" else "not-found"), \
                patch("intake.present", return_value=False), patch("intake.obstacles", return_value=False), \
                patch("intake.server_process", return_value=False), patch("intake.run", side_effect=run):
            ids = set()
            for serial in (b"1200000000001", b"1200000000002"):
                files["serial-number"] = serial + b"\0"
                probe = intake.inventory()
                self.assertEqual(probe["device_id"], release.digest(serial)[:12])
                self.assertEqual(probe["identity_source"], "jetson-serial")
                for field in ("agent_only", "staged_hotspot", "hotspot_port_busy"):
                    self.assertIs(probe[field], False)
                self.assertEqual(probe["agent_version"], "")
                self.assertNotIn(serial.decode(), json.dumps(probe))
                ids.add(probe["device_id"])
            self.assertEqual(len(ids), 2)
            files["model"] = b"Other development board"
            probe = intake.inventory()
            self.assertEqual(probe["device_id"], release.digest(machine)[:12])
            self.assertEqual(probe["identity_source"], "machine-id")

    def test_port_80_conflicts_and_inconclusive_checks(self):
        for address in ("0.0.0.0", "[::]", "*", "10.42.0.1", "10.42.0.1%wlan0"):
            with patch("intake.run", return_value=f"tcp LISTEN 0 128 {address}:80 *:*"):
                self.assertTrue(intake.hotspot_port_busy())
        for response in ("udp UNCONN 0 0 0.0.0.0:80 *:*", "tcp LISTEN 0 128 127.0.0.1:80 *:*",
                         "tcp LISTEN 0 128 *:8080 *:*"):
            with patch("intake.run", return_value=response):
                self.assertFalse(intake.hotspot_port_busy())
        with patch("intake.run", side_effect=[FileNotFoundError, ValueError, "inconclusive"]):
            for _ in range(3):
                self.assertTrue(intake.hotspot_port_busy())

    def test_hardware_checks(self):
        self.assertTrue(intake.validate(JOB, INFO)["ap"])
        for info in (dict(arch="aarch64"), dict(hostname="unitree-H2-pc1"), dict(cpu="i5-1255U"),
                     dict(device_id="123456abcdee"), dict(nm_version="1.28.5"), dict(wifi=[]),
                     dict(wifi=[dict(interface="wlan0", state="unmanaged", ap=True)]),
                     dict(wifi=[dict(interface="wlan0", state="connected", ap=False)])):
            with self.subTest(info=info), self.assertRaises(ValueError):
                intake.validate(JOB, {**INFO, **info})

    def test_preset_roles_on_fresh_companions_and_development_computers(self):
        common = dict(INFO, hostname="ubuntu", identity_source="machine-id", pc2_ethernet=False)
        for preset in intake.MODEL_PRESETS:
            for profile in preset["profiles"]:
                model = preset["model"]
                job = dict(JOB, profile=profile, model=preset["brand"] + " " + model)
                if profile == "h2-plus-pc2":
                    computers = [INFO]
                elif profile == "unitree-dev" and model in ("G1 EDU", "G1-D"):
                    computers = [dict(common, arch="aarch64", board_model="NVIDIA Jetson Orin NX",
                                      pc2_ethernet=True, identity_source="jetson-serial")]
                else:
                    computers = [dict(common, arch=arch) for arch in ("aarch64", "x86_64")]
                for info in computers:
                    with self.subTest(model=job["model"], role=profile, arch=info["arch"]):
                        self.assertEqual(intake.validate(job, info)["interface"], "wlan0")
                        self.assertEqual(intake.canonical_model(job["model"]), model)
                        settings = intake.defaults(job, customer=True)["network_configuration"]
                        self.assertEqual(settings["manufacturer"], preset["brand"])
        for profile in ("unitree-dev", "agibot-dev"):
            intake.validate(dict(JOB, model="A2", profile=profile), common)
        for model in ("G1-D", "G1 EDU"):
            with self.assertRaises(ValueError):
                intake.validate(dict(JOB, profile="unitree-dev", model=model), common)

    def test_model_labels_cannot_override_host_role_identity_or_brand(self):
        info = dict(INFO, hostname="ubuntu", identity_source="machine-id", pc2_ethernet=False)
        for profile, model in (("unitree-dev", "G2"), ("unitree-dev", "AgiBot A2"),
                               ("unitree-companion", "G1 Max"), ("agibot-companion", "G1-D"),
                               ("agibot-dev", "G1 EDU"), ("agibot-dev", "C5"), ("unitree-dev", "Z1"),
                               ("agibot-dev", "Unitree A2"), ("agibot-dev", "H2"),
                               ("agibot-companion", "Go2-W"), ("unitree-companion", "X-2 Ultra"),
                               ("unitree-companion", "Agibot Mystery"), ("agibot-dev", "G2 PC1-12"),
                               ("unitree-dev", "G1"), ("unitree-dev", "H2+"),
                               ("agibot-dev", "X2 Ultra"), ("agibot-dev", "Genie A3"),
                               ("agibot-dev", "G2 Future"), ("unitree-dev", "H1 Pilot"),
                               ("agibot-dev", "G2 X2"), ("unitree-dev", "Go2 Controller")):
            with self.subTest(profile=profile, model=model), self.assertRaises(ValueError):
                intake.validate_hardware(dict(JOB, model=model, profile=profile), info)
        job = dict(JOB, model="G2", profile="agibot-dev")
        for host in ("unitree", "agibot-x2", "agibot-a3-pc2", "agibot-G2PC1",
                     "agibot-g2-pc_1-01", "motioncontroller", "sport", "mcu", "mdu", ""):
            with self.subTest(host=host), self.assertRaises(ValueError):
                intake.validate_hardware(job, dict(info, hostname=host))
        for changes in (dict(arch="armv7l"), dict(identity_source="jetson-serial"),
                        dict(identity_source="none"), dict(device_id="123456abcdee"),
                        dict(board_model="Unitree H1"), dict(board_model="AgiBot X2"),
                        dict(board_model="G2 motion controller"), dict(pc2_ethernet=True)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                intake.validate_hardware(job, dict(info, **changes))
        self.assertTrue(intake.validate(job, dict(info, hostname="agibot-g2-pc10"))["ap"])

    def test_new_model_needs_a_separate_companion_and_g1d_needs_positive_evidence(self):
        info = dict(INFO, hostname="bench", identity_source="machine-id", pc2_ethernet=False)
        for brand in ("unitree", "agibot"):
            job = dict(JOB, model=brand + " Future-27", profile=brand + "-companion")
            self.assertTrue(intake.validate(job, info)["ap"])
            with self.assertRaisesRegex(ValueError, "companion"):
                intake.validate(dict(job, profile=brand + "-dev"), info)
            for host in ("pc2", "robotpc-2-01", "platform-pc1"):
                with self.assertRaises(ValueError):
                    intake.validate(job, dict(info, hostname=host))
        g1d = dict(JOB, model="G1-D", profile="unitree-companion")
        self.assertTrue(intake.validate(g1d, info)["ap"])
        for changes in (dict(hostname="unitree-g1d"), dict(identity_source=None),
                        dict(identity_source="jetson-serial"), dict(pc2_ethernet=None)):
            with self.assertRaises(ValueError):
                intake.validate(g1d, dict(info, **changes))
        with self.assertRaises(ValueError):
            intake.validate(dict(JOB, model="H2", profile="unitree-dev"), INFO)
        with self.assertRaises(ValueError):
            intake.validate(dict(JOB, model="H2 Plus", profile="unitree-dev"), info)

    def test_offline_native_staging_cannot_be_reused_as_tested_customer_handoff(self):
        with patch("intake.present", return_value=True), patch("intake.verify") as verify:
            verify.return_value = dict(mode="viam")
            self.assertEqual(intake.stage(JOB, INFO, None, viam_only=True)[0], "already-staged")
            for flags in ({}, dict(customer=True), dict(customer=True, viam_only=True)):
                with self.assertRaises(ValueError):
                    intake.stage(JOB, INFO, None, **flags)
            for previous in ({}, dict(mode="customer")):
                verify.return_value = previous
                with self.assertRaisesRegex(ValueError, "different"):
                    intake.stage(JOB, INFO, None, viam_only=True)

    def test_wrong_role_or_untrusted_identifiers(self):
        for job in (dict(serial="../../etc"), dict(interface="wlan0\nExecStart"), dict(profile="pc1"),
                    dict(model="Other"), dict(profile="unitree-dev"), dict(model="X2", profile="agibot-dev")):
            with self.subTest(job=job), self.assertRaises(ValueError):
                intake.validate({**JOB, **job}, INFO)
        info = {**INFO, "hostname": "devkit", "arch": "aarch64", "cpu": "ARM"}
        for model in ("X2", "AgiBot X2 Ultra", "A3"):
            with self.assertRaises(ValueError):
                intake.validate({**JOB, "profile": "agibot-dev", "model": model}, info)
            intake.validate({**JOB, "profile": "agibot-companion", "model": model}, info)

    def test_unsafe_radio_blocked_before_staging_in_both_hotspot_modes(self):
        with patch("intake.binary") as download:
            for driver in ("rtl8852bu", "8852BU", "rtl8852BU-vendor"):
                info = dict(INFO, wifi=[dict(INFO["wifi"][0], driver=driver)])
                # Agent-only setup does not use this radio.
                intake.validate_hardware(JOB, info)
                for customer in (False, True):
                    with self.subTest(driver=driver, customer=customer), self.assertRaisesRegex(ValueError, "8852bu"):
                        intake.stage(JOB, info, None, customer=customer)
            download.assert_not_called()

    def test_companion_cannot_substitute_for_an_identifiable_pc2(self):
        for profile in ('unitree-companion', 'agibot-companion'):
            for info in (INFO, {**INFO, 'hostname':'ubuntu', 'pc2_ethernet':True}):
                with self.assertRaisesRegex(ValueError, 'Onboard PC2'):
                    intake.validate({**JOB, 'profile':profile}, info)

    def test_private_unclaimed_defaults(self):
        values = [intake.defaults({**JOB, "model": "A" * 40}) for i in range(50)]
        networks = [cfg["network_configuration"] for cfg in values]
        for cfg, net in zip(values, networks):
            self.assertNotIn("cloud", cfg)
            self.assertNotIn("additional_networks", cfg)
            self.assertNotIn("fragment_id", net)
            self.assertTrue(cfg["advanced_settings"]["disable_system_configuration"])
            self.assertTrue(net["disable_bt_provisioning"])
            self.assertFalse(net["disable_wifi_provisioning"])
            self.assertFalse(net["device_reboot_after_offline_minutes"])
            self.assertLessEqual(len(net["hotspot_ssid"].encode()), 32)
            self.assertGreaterEqual(len(net["hotspot_password"]), 16)
        self.assertEqual(len({v["hotspot_password"] for v in networks}), 50)
        self.assertEqual(len({v["hotspot_ssid"] for v in networks}), 50)

    def test_customer_uses_unclaimed_native_viam_with_a_unique_private_hotspot(self):
        names, passwords = set(), set()
        for profile in intake.PROFILES:
            for model in ("H2 Plus", "G1 EDU", "G1-D", "A" * 40):
                job = dict(JOB, profile=profile, model=model)
                cfg = intake.defaults(job, customer=True)
                net = cfg["network_configuration"]
                self.assertEqual(net["manufacturer"], "AgiBot" if profile.startswith("agibot-") else "Unitree")
                self.assertEqual(net["model"], model)
                self.assertEqual(net["hotspot_prefix"], "viam-setup")
                self.assertRegex(net["hotspot_ssid"], r"^viam-setup-[a-z0-9]{1,8}-[a-f0-9]{12}$")
                self.assertLessEqual(len(net["hotspot_ssid"].encode()), 32)
                self.assertRegex(net["hotspot_password"], r"^[A-Za-z0-9]{18}$")
                self.assertFalse(net["disable_captive_portal_redirect"])
                self.assertFalse(net["disable_wifi_provisioning"])
                self.assertTrue(net["disable_bt_provisioning"])
                self.assertNotIn("cloud", cfg)
                self.assertNotIn("additional_networks", cfg)
                self.assertNotIn("portal_templates_dir", net)
                self.assertNotIn("fragment_id", net)
                self.assertNotIn("RoboStore", json.dumps(cfg))
                self.assertNotIn(job["device_id"], net["hotspot_ssid"])
                self.assertNotIn(net["hotspot_ssid"], names)
                self.assertNotIn(net["hotspot_password"], passwords)
                names.add(net["hotspot_ssid"])
                passwords.add(net["hotspot_password"])
        self.assertRegex(intake.defaults(JOB)["network_configuration"]["hotspot_ssid"],
                         r"^RoboStore-H2Plus-[A-F0-9]{8}$")

    def test_customer_recheck_protects_prior_installations_and_rejects_overrides(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(intake, "DEFAULTS", Path(tmp) / "defaults"):
            cfg = intake.defaults(JOB, customer=True)
            net = cfg["network_configuration"]
            receipt = dict(ssid=net["hotspot_ssid"], files={str(intake.DEFAULTS): dict(mode=0o600)})
            intake.DEFAULTS.write_bytes(intake.packed(cfg))
            intake.verify_customer_defaults(JOB, receipt)
            for value in (intake.defaults(JOB), dict(cfg, cloud={}),
                          dict(cfg, network_configuration=dict(net, portal_templates_dir="/tmp/custom")),
                          dict(cfg, network_configuration=dict(net, disable_bt_provisioning=False))):
                before = intake.packed(value)
                intake.DEFAULTS.write_bytes(before)
                with self.assertRaisesRegex(ValueError, "Left untouched"):
                    intake.verify_customer_defaults(JOB, receipt)
                self.assertEqual(intake.DEFAULTS.read_bytes(), before)
            duplicate = b'{"network_configuration":{"portal_templates_dir":"/tmp/custom"},' + intake.packed(cfg)[1:]
            self.assertEqual(json.loads(duplicate), cfg)
            intake.DEFAULTS.write_bytes(duplicate)
            with self.assertRaisesRegex(ValueError, "Left untouched"):
                intake.verify_customer_defaults(JOB, receipt)
            intake.DEFAULTS.write_bytes(intake.packed(cfg))
            with self.assertRaisesRegex(ValueError, "private"):
                intake.verify_customer_defaults(JOB, dict(receipt, files={}))

    def test_bad_download_stops_before_install(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            release.checked(b"truncated", release.SHA['x86_64'])
        with patch('intake.binary') as dl, patch('intake.present', return_value=False):
            with self.assertRaisesRegex(ValueError, 'Existing Viam'):
                intake.stage(JOB, {**INFO, "has_viam": True}, None)
            dl.assert_not_called()

    def test_guard_skips_factory_only_while_unclaimed(self):
        with patch('guard.active_uuid', return_value='warehouse'), patch('guard.Path.exists', return_value=False):
            self.assertFalse(guard.should_start('wlan0', release.digest(b'warehouse'), 0))
            self.assertTrue(guard.should_start('wlan0', release.digest(b'other'), 0))
        with patch('guard.active_uuid', return_value='--'), patch('guard.Path.exists', return_value=False):
            self.assertTrue(guard.should_start('wlan0', release.digest(b'warehouse'), 0))
        with patch('guard.Path.exists', return_value=True), patch('guard.active_uuid') as query:
            self.assertTrue(guard.should_start('wlan0', release.digest(b'warehouse'), 0))
            query.assert_not_called()

    def test_guard_retries_a_late_radio_and_fails_closed_on_unknown_state(self):
        protected = release.digest(b'warehouse')
        with patch('guard.Path.exists', return_value=False), patch('guard.time.sleep'):
            for uuid, expected in [('warehouse', False), ('--', True)]:
                with patch('guard.active_uuid', side_effect=[OSError(), uuid]), patch(
                        'guard.time.monotonic', side_effect=[0, 1, 46]):
                    self.assertIs(guard.should_start('wlan0', protected), expected)
            with patch('guard.active_uuid', side_effect=OSError()), self.assertRaisesRegex(
                    RuntimeError, 'provisioning radio'):
                guard.should_start('wlan0', protected, wait=0)

    def test_secure_write_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'private'
            intake.write_new(path, b'first', 0o600)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                intake.write_new(path, b'second', 0o600)
            link = path.with_name('link')
            link.symlink_to(path)
            with self.assertRaises(FileExistsError):
                intake.write_new(link, b'other', 0o600)
            self.assertEqual(path.read_bytes(), b'first')

    def test_staging_rollback_if_systemd_fails(self):
        with tempfile.TemporaryDirectory() as tmp, patch('intake.check_network'), \
                patch('intake.obstacles', return_value=False), patch('intake.binary', return_value=b'agent'), \
                patch('guard.active_uuid', return_value='12345678-1234-1234-1234-123456789abc'):
            root = Path(tmp)
            paths = dict(STATE=root/'state', VIAM=root/'viam', DEFAULTS=root/'defaults.json',
                         CARD=root/'state/card', RECEIPT=root/'state/receipt',
                         DROPIN=root/'drop-in', SERVICE=root/'lib/agent.service', CLOUD=root/'claim')
            calls = []
            def run(*args):
                calls.append(args)
                if args[1] == 'enable':
                    raise ValueError("enable failed")
                return ''
            with patch.multiple(intake, **paths), patch('intake.run', side_effect=run), \
                    patch('intake.prop', side_effect=lambda _, p: str(paths["SERVICE"]) if p == "FragmentPath" else "inactive"):
                from unittest.mock import Mock
                kit = Mock()
                kit.read.return_value = b'fixture'
                with self.assertRaisesRegex(ValueError, 'enable failed'):
                    intake.stage(JOB, INFO, kit)
            for p in paths.values():
                self.assertFalse(p.exists())
            self.assertFalse(any('start' in args or '--now' in args for args in calls))

    def test_refuse_conflicting_networks(self):
        def cmd(*args):
            if args[0] == 'ip':
                return json.dumps([{'dst':'10.42.0.0/16'}])
            if args[1] == 'radio':
                return 'enabled'
            return ''
        with patch('intake.run', side_effect=cmd), patch('intake.prop', return_value='inactive'), \
                patch('intake.shutil.which', return_value='/usr/sbin/dnsmasq'):
            with self.assertRaisesRegex(ValueError, 'subnet'):
                intake.check_network()


if __name__ == '__main__':
    unittest.main()
