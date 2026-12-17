"""Customer acceptance, rollback and ownership boundaries without real radios or sudo."""
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

import customer as qa
import intake

JOB = dict(profile='unitree-companion', model='Bench', serial='DEMO-01', device_id='123456abcdef',
           interface='wlan0')
INFO = dict(arch='aarch64', hostname='companion', nm_version='1.46.0', device_id=JOB['device_id'],
            configured=False, has_viam=False, agent_state='inactive',
            wifi=[dict(interface='wlan0', state='disconnected', ap=True, driver='mac80211_hwsim')])


class CustomerTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.gate = self.tmp / 'gate'
        self.gate.write_bytes(qa.GATE_BODY)
        stack.enter_context(patch.multiple(qa, NM=self.tmp, GATE=self.gate, READY=self.tmp / 'ready'))
        stack.enter_context(patch.object(intake, 'RECEIPT', self.tmp / 'receipt'))
        self.patch = lambda name, **kwargs: stack.enter_context(patch(name, **kwargs))

    def test_ethernet_needs_a_live_direct_route(self):
        route = self.patch('customer.cmd', return_value='[{"dev":"en0"}]')
        kind = self.patch('customer.device', return_value='ethernet')
        carrier = self.patch('pathlib.Path.read_text', return_value='1')
        self.assertEqual(qa.ethernet('192.0.2.1'), 'en0')
        carrier.return_value = '0'
        with self.assertRaises(ValueError):
            qa.ethernet('192.0.2.1')
        carrier.return_value = '1'
        kind.return_value = 'wifi'
        with self.assertRaises(ValueError):
            qa.ethernet('192.0.2.1')
        kind.return_value = 'ethernet'
        route.return_value = '[{"dev":"en0","gateway":"192.0.2.5"}]'
        for peer in ('192.0.2.1', '::1', '127.0.0.1', '--help', ''):
            with self.assertRaises(ValueError):
                qa.ethernet(peer)

    def test_scoped_ipv6_requires_a_unique_neighbor(self):
        n = dict(dst='fe80::1', dev='eth0', state=['REACHABLE'])
        cmd = self.patch('customer.cmd', side_effect=[json.dumps([n]), '[{"dev":"eth0"}]'])
        self.patch('customer.device', return_value='ethernet')
        self.patch('pathlib.Path.read_text', return_value='1')
        self.assertEqual(qa.ethernet('fe80::1'), 'eth0')
        self.assertEqual(cmd.call_args.args[-2:], ('oif', 'eth0'))
        for peers in ([n, dict(n, dev='eth1')], [dict(n, state=['FAILED'])], []):
            cmd.side_effect = [json.dumps(peers)]
            with self.assertRaises(ValueError):
                qa.ethernet('fe80::1')

    def test_vendor_autoconnect_policy_preserved(self):
        self.patch('customer.cmd', return_value='eth0:ethernet\nwlan0:wifi\nlo:loopback')
        self.patch('customer.device', side_effect=['no'])
        with self.assertRaisesRegex(ValueError, 'auto-connect'):
            qa.check_autoconnect()

    def test_uncertain_process_or_ownership_never_stages(self):
        stop = self.patch('intake.stage')
        self.patch('intake.obstacles', return_value=False)
        process = self.patch('intake.server_process', return_value=False)
        self.patch('customer.ethernet', return_value='eth0')
        driver = self.patch('customer.device', return_value='iwlwifi')
        for changes in (dict(configured=True), dict(agent_state='active'), dict(nm_version='1.22.10')):
            with self.assertRaises(ValueError):
                qa.prepare(JOB, dict(INFO, **changes), None, '192.0.2.1')
        for status in (True, None):
            process.return_value = status
            with self.assertRaises(ValueError):
                qa.prepare(JOB, INFO, None, '192.0.2.1')
        process.return_value = False
        for chip in ('rtl8852bu', '--', ''):
            driver.return_value = chip
            with self.assertRaises(ValueError):
                qa.prepare(JOB, INFO, None, '192.0.2.1')
        driver.return_value = 'iwlwifi'
        qa.READY.touch()
        with self.assertRaisesRegex(ValueError, 'marker'):
            qa.prepare(JOB, INFO, None, '192.0.2.1')
        stop.assert_not_called()

    def fake_stage(self):
        intake.RECEIPT.write_bytes(b'fixture')
        for path in ['intake.obstacles', 'intake.server_process']:
            self.patch(path, return_value=False)
        self.patch('intake.prop', side_effect=lambda unit, field: str(qa.GATE) if field == 'DropInPaths' else 'not-found')
        self.patch('customer.device', return_value='iwlwifi')
        self.patch('customer.check_autoconnect')
        self.patch('intake.check_network')
        self.patch('intake.stage', return_value=('staged', dict(ssid='Lab', factory_wifi_guard=False)))
        self.verify = self.patch('intake.verify')
        self.wire = self.patch('customer.ethernet', return_value='eth0')
        self.bench = self.patch('customer.bench')
        return lambda: qa.prepare(JOB, INFO, None, '192.0.2.1')

    def test_no_marker_on_timeout_disconnect_or_changed_claim(self):
        prepare = self.fake_stage()
        self.bench.side_effect = ValueError('portal')
        with self.assertRaisesRegex(ValueError, 'portal'):
            prepare()
        self.assertFalse(qa.READY.exists())
        self.bench.side_effect = None
        self.wire.side_effect = ['eth0', 'eth1']
        with self.assertRaisesRegex(ValueError, 'Ethernet'):
            prepare()
        self.assertFalse(qa.READY.exists())
        self.wire.side_effect = None
        self.verify.side_effect = ValueError('claimed')
        with self.assertRaisesRegex(ValueError, 'claimed'):
            prepare()
        self.assertFalse(qa.READY.exists())

    def test_reprint_does_not_interrupt_wifi_or_change_claim(self):
        prepare = self.fake_stage()
        response = prepare()
        self.assertEqual(response['status'], 'customer-ready')
        self.assertTrue(response['unclaimed'])
        self.assertEqual(qa.READY.stat().st_mode & 0o777, 0o600)
        self.assertEqual(response, prepare())
        self.bench.assert_called_once()
        intake.RECEIPT.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'receipt'):
            prepare()

    def test_restore_removes_only_matching_test_profile_and_own_metadata(self):
        folder = self.tmp / 'test'
        folder.mkdir()
        target = self.tmp / 'conf.d/81-viam-wifi-powersave.conf'
        target.parent.mkdir()
        target.write_text('unchanged')
        (folder / 'conf.d-81-viam-wifi-powersave.conf').write_text('unchanged')
        (folder / 'network.json').write_text(json.dumps(dict(
            interface='wlan0', original='original', existing=['original'], ssid='Unique',
            configs=['conf.d/81-viam-wifi-powersave.conf'])))
        command = self.patch('customer.cmd', side_effect=['not-found', 'inactive', '', ''])
        self.patch('customer.profiles', return_value={'original', 'new', 'unrelated'})
        self.patch('customer.setting', side_effect=lambda uid, field: {
            'connection.type': '802-11-wireless', '802-11-wireless.mode': 'ap',
            '802-11-wireless.ssid': 'Unique' if uid == 'new' else 'other'}[field])
        self.patch('customer.current', side_effect=['', 'original'])
        self.patch('customer.has_address', return_value=False)
        qa.restore(folder)
        self.assertEqual(target.read_text(), 'unchanged')
        self.assertFalse(folder.exists())
        changes = [c.args for c in command.call_args_list if c.args[0] == 'nmcli']
        self.assertEqual(len(changes), 2)
        self.assertEqual(changes[0][-3:], ('delete', 'uuid', 'new'))
        self.assertEqual(changes[1][-5:], ('up', 'uuid', 'original', 'ifname', 'wlan0'))

    def test_process_probe_fails_closed(self):
        with patch('intake.subprocess.run', return_value=Mock(returncode=2)):
            self.assertIsNone(intake.server_process())

    def test_provisioning_must_serve_the_real_setup_form(self):
        mock = self.patch('customer.http.client.HTTPConnection')
        page = mock.return_value.getresponse.return_value
        identity = dict(manufacturer='Unitree', model='H2+')
        # The pinned template can include arbitrary nearby SSIDs, or no networks at all.
        form = b'''<title>Connect to your Wifi</title><h2>Smart Machine Setup</h2>
            <div id="manufacturer">Unitree</div><div id="model">H2&#43;</div>
            <form method="post" action="/save">
            <label for="viamconfig">Device Config</label>
            <textarea type="textarea" name="viamconfig" id="viamconfig" required></textarea>
            <button id="submit" class="btn btn-submit" type="submit" onclick="submitForm()">Save</button></form>'''
        wifi = b'<select name="ssid"><option>RoboStore</option></select><input name="password">'
        for code, body, success in [(200, form, True), (200, form.replace(b'<label', wifi + b'<label'), True),
                                    (200, b'RoboStore Device Config', False), (503, form, False),
                                    (200, form.replace(b'Unitree', b'RoboStore'), False),
                                    (200, form.replace(b'H2&#43;', b'G1 EDU'), False),
                                    (200, form.replace(b'/save', b'/rejoin'), False),
                                    (200, form.replace(b'name="viamconfig"', b''), False)]:
            with self.subTest(code=code, body=body):
                page.status, page.read.return_value = code, body
                self.assertIs(qa.portal(identity), success)
        page.read.return_value = form.replace(b'Unitree', b'AgiBot')
        self.assertTrue(qa.portal(dict(identity, manufacturer='AgiBot')))
        mock.return_value.request.assert_called_with('GET', '/', headers={'Host': 'viam.setup'})

    def test_modes_are_not_interchangeable(self):
        self.patch('intake.present', return_value=True)
        verify = self.patch('intake.verify', return_value={})
        with self.assertRaisesRegex(ValueError, 'different'):
            intake.stage(JOB, INFO, None, customer=True)
        verify.return_value = dict(mode='customer')
        with self.assertRaisesRegex(ValueError, 'different'):
            intake.stage(JOB, INFO, None)
