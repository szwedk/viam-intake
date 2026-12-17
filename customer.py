"""Ethernet-only acceptance test. The recovery entry point runs without the SSH session or zipapp."""
import contextlib
import html
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

STATE = Path('/var/lib/robostore-viam')
RESTORE = STATE / 'customer.py'
READY = Path('/etc/robostore-viam-customer-ready.json')
GATE = Path('/etc/systemd/system/viam-agent.service.d/55-robostore-acceptance.conf')
GATE_BODY = f'[Unit]\nConditionFileNotEmpty={READY}\n'.encode()
QA = 'robostore-viam-qa'
RECOVERY = 'robostore-viam-restore'
NM = Path('/etc/NetworkManager')
# Same contents as the pinned agent's networking/definitions_linux.go. Never replace a vendor file.
CONFIG = {
    'dnsmasq-shared.d/80-viam.conf': b'address=/#/10.42.0.1\n',
    'conf.d/81-viam-wifi-powersave.conf': b'# This file intentionally left blank.\n',
    'conf.d/80-viam.conf': b'[connectivity]\nuri=http://packages.viam.com/check_network_status.txt\ninterval=300\n',
}
ADDRESS = '10.42.0.1'


def need(ok, message):
    if not ok:
        raise ValueError(message)


def cmd(*args, timeout=8):
    p = subprocess.run(args, capture_output=True, timeout=timeout, text=True)
    need(p.returncode == 0, f'Hotspot check failed in {args[0]} {args[1]}')
    return p.stdout.strip()


def device(iface, field):
    return cmd('nmcli', '-g', 'GENERAL.' + field, 'device', 'show', iface)


def ethernet(peer):
    address, _, scope = peer.partition('%')
    ip = ipaddress.ip_address(address)
    need(not (ip.is_loopback or ip.is_multicast or ip.is_unspecified), 'Invalid Ethernet peer')
    if ip.version == 6 and ip.is_link_local:
        # sshd may omit the scope. Only accept an unambiguous neighbor on a single link.
        links = {n['dev'] for n in json.loads(cmd('ip', '-j', '-6', 'neigh', 'show', 'to', str(ip)))
                 if n.get('dst') == str(ip) and not set(n.get('state', ())) & {'FAILED', 'INCOMPLETE'}}
        need(len(links) == 1 and (not scope or scope in links), 'Cannot identify the wired IPv6 peer')
        scope = links.pop()
        need(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}', scope), 'Invalid interface name')
    else:
        need(not scope, 'Unexpected peer scope')
    routes = json.loads(cmd('ip', '-j', 'route', 'get', str(ip), *(['oif', scope] if scope else [])))
    need(len(routes) == 1 and not routes[0].get('gateway'), 'Use a direct Ethernet connection')
    iface = routes[0].get('dev', '')
    need(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}', iface)
         and (not scope or scope == iface) and device(iface, 'TYPE') == 'ethernet'
         and (Path('/sys/class/net') / iface / 'carrier').read_text().strip() == '1',
         'Peer must be reachable directly over live Ethernet')
    return iface


def check_autoconnect():
    # Viam enables auto-connect on all these devices during initialization. Do not change vendor policy.
    for line in cmd('nmcli', '-t', '-f', 'DEVICE,TYPE', 'device', 'status').splitlines():
        iface, kind = line.rsplit(':', 1)
        if kind in ('ethernet', 'wifi', 'bt', 'bluetooth'):
            need(device(iface, 'AUTOCONNECT') == 'yes', 'Protected device auto-connect setting')


def current(iface):
    uid = device(iface, 'CON-UUID')
    if uid in ('', '--'):
        return ''
    need(re.fullmatch(r'[a-fA-F0-9-]{36}', uid), 'Cannot identify the active connection')
    return uid


def profiles():
    return set(cmd('nmcli', '-g', 'UUID', 'connection', 'show').splitlines())


def setting(uid, field):
    return cmd('nmcli', '-g', field, 'connection', 'show', 'uuid', uid)


def is_ours(uid, record):
    return (uid and uid not in record['existing'] and
            setting(uid, '802-11-wireless.mode') == 'ap' and
            setting(uid, '802-11-wireless.ssid') == record['ssid'])


def has_address(iface):
    links = json.loads(cmd('ip', '-j', '-4', 'address', 'show', 'dev', iface))
    return any(a['local'] == ADDRESS and a['prefixlen'] == 24 for link in links for a in link['addr_info'])


def portal(expected):
    conn = http.client.HTTPConnection(ADDRESS, 80, timeout=2)
    try:
        conn.request('GET', '/', headers={'Host': 'viam.setup'})
        response = conn.getresponse()
        data = response.read(512 * 1024)
        # Pinned Viam Agent's embedded form. Ethernet internet can hide the Wi-Fi fields.
        # An already-linked machine omits Device Config and must never pass this test.
        if response.status != 200 or not all(marker in data for marker in (
                b'<title>Connect to your Wifi</title>', b'<h2>Smart Machine Setup</h2>',
                b'<form method="post" action="/save">', b'<label for="viamconfig">Device Config</label>',
                b'<textarea type="textarea" name="viamconfig" id="viamconfig" required',
                b'type="submit" onclick="submitForm()">Save</button>', b'</form>')):
            return False
        for field in ('manufacturer', 'model'):
            match = re.search(rb'<div id="' + field.encode() + rb'">([^<]+)</div>', data)
            if not match or html.unescape(match[1].decode('ascii', 'replace')) != expected[field]:
                return False
        return True
    finally:
        conn.close()


def observe(record):
    iface = record['interface']
    deadline = time.monotonic() + 88
    while time.monotonic() < deadline:
        time.sleep(2)
        need(cmd('systemctl', 'is-active', QA + '.service') == 'active', 'Test agent exited early')
        uid = current(iface)
        if not is_ours(uid, record) or not has_address(iface):
            continue
        need(setting(uid, '802-11-wireless-security.key-mgmt') == 'wpa-psk'
             and setting(uid, 'connection.autoconnect') == 'no', 'Unexpected hotspot security or restart policy')
        password = cmd('nmcli', '--show-secrets', '-g', '802-11-wireless-security.psk',
                       'connection', 'show', 'uuid', uid)
        expected = json.loads(Path('/etc/viam-defaults.json').read_text())['network_configuration']
        need(password == expected['hotspot_password'] and len(password) >= 16, 'Hotspot does not match card')
        listeners = [line.split()[3].rsplit(':', 1) for line in cmd('ss', '-H', '-lun').splitlines()]
        ports = {port for host, port in listeners if host.split('%')[0] in (ADDRESS, '0.0.0.0', '*')}
        with contextlib.suppress(OSError, http.client.HTTPException):
            if {'53', '67'} <= ports and portal(expected):
                return
    raise ValueError('No verified Viam access point, password, DHCP, DNS and setup page within test window')


def restore(folder):
    """Invoked by an independent systemd timer, or immediately on success or failure."""
    record = json.loads((folder / 'network.json').read_text())
    iface, original = record['interface'], record['original']
    if cmd('systemctl', 'show', QA + '.service', '-p', 'LoadState', '--value') != 'not-found':
        cmd('systemctl', 'stop', QA + '.service', timeout=18)
    need(cmd('systemctl', 'show', QA + '.service', '-p', 'ActiveState', '--value') in ('inactive', 'failed'),
         'Test service is still active')
    try:
        for uid in profiles().difference(record['existing']):
            if setting(uid, 'connection.type') == '802-11-wireless' and is_ours(uid, record):
                cmd('nmcli', '-w', '12', 'connection', 'delete', 'uuid', uid, timeout=15)
    finally:
        for name in record['configs']:
            target, source = NM / name, folder / name.replace('/', '-')
            if target.exists() and source.exists() and target.samefile(source):
                need(not target.is_symlink() and target.read_bytes() == CONFIG[name],
                     'Temporary NetworkManager settings changed during test')
                target.unlink()
        if 'conf.d/80-viam.conf' in record['configs']:
            cmd('nmcli', 'general', 'reload', 'conf')
    if original and current(iface) != original:
        cmd('nmcli', '-w', '35', 'connection', 'up', 'uuid', original, 'ifname', iface, timeout=40)
    for _ in range(12):
        if current(iface) == original and not has_address(iface):
            shutil.rmtree(folder)
            return
        time.sleep(1)
    raise ValueError('Wi-Fi did not return to its original state. Inspect locally before shipping.')


def bench(iface, ssid, folder):
    import intake
    configs = list(CONFIG)
    if cmd('busctl', 'get-property', 'org.freedesktop.NetworkManager', '/org/freedesktop/NetworkManager',
           'org.freedesktop.NetworkManager', 'ConnectivityCheckAvailable') == 'b true':
        configs.remove('conf.d/80-viam.conf')
    record = dict(interface=iface, ssid=ssid, original=current(iface), existing=sorted(profiles()), configs=configs)
    intake.write_new(folder / 'network.json', intake.packed(record), 0o600)
    # A throwaway /opt/viam keeps caches and credentials out of the shipping installation.
    scratch = folder / 'viam'
    (scratch / 'bin').mkdir(parents=True)
    shutil.copyfile(intake.VIAM / 'bin/viam-agent', scratch / 'bin/viam-agent')
    (scratch / 'bin/viam-agent').chmod(0o755)
    cmd('systemd-run', '--unit=' + RECOVERY, '--on-active=145s', '--timer-property=AccuracySec=1s',
        '--timer-property=RemainAfterElapse=no',
        '--property=Type=oneshot', '--property=TimeoutStartSec=110s',
        '/usr/bin/python3', '-I', str(RESTORE), str(folder))
    try:
        need(cmd('systemctl', 'is-active', RECOVERY + '.timer') == 'active', 'Missing recovery timer')
        for name in configs:
            target = NM / name
            target.parent.mkdir(mode=0o755, exist_ok=True)
            source = folder / name.replace('/', '-')
            intake.write_new(source, CONFIG[name], 0o644)
            os.link(source, target)
        if 'conf.d/80-viam.conf' in configs:
            cmd('nmcli', 'general', 'reload', 'conf')
        cmd('systemd-run', '--unit=' + QA, '--collect', '--property=RuntimeMaxSec=110s',
            '--property=TimeoutStopSec=12s', '--property=UMask=0077', '--property=ProtectSystem=strict',
            '--property=BindPaths=' + str(scratch) + ':/opt/viam', '--property=ReadWritePaths=/opt/viam',
            '--property=StandardOutput=null', '--property=StandardError=null',
            '/opt/viam/bin/viam-agent', '--config', '/etc/viam.json', '--enable-networking')
        observe(record)
    finally:
        cmd('systemctl', 'start', RECOVERY + '.service', timeout=115)
        need(not folder.exists(), 'No independent recovery confirmation')
        cmd('systemctl', 'stop', RECOVERY + '.timer')
    need(current(iface) == record['original'] and not has_address(iface), 'Radio still in provisioning mode')


def prepare(job, info, bundle, peer):
    import intake
    iface = job['interface']
    intake.validate(job, info)
    need(info['configured'] is False and info['agent_state'] == 'inactive'
         and intake.server_process() is False and not intake.obstacles(),
         'Customer intake requires an unclaimed computer without a running Viam service')
    wired = ethernet(peer)
    driver = device(iface, 'DRIVER').lower()
    need(wired != iface and driver not in ('', '--') and '8852bu' not in driver,
         'Unsupported radio for unattended hotspot testing')
    need(not intake.present(READY) or intake.present(intake.RECEIPT), 'Unexpected customer-ready marker')
    need(not any(intake.present(NM / name) for name in CONFIG), 'Existing NetworkManager Viam settings')
    for unit in (QA + '.service', RECOVERY + '.service', RECOVERY + '.timer'):
        need(intake.prop(unit, 'LoadState') == 'not-found', 'A previous hotspot test requires inspection')
    check_autoconnect()
    intake.check_network()
    _, receipt = intake.stage(job, info, bundle, customer=True)
    need(GATE.read_bytes() == GATE_BODY and str(GATE) in intake.prop('viam-agent.service', 'DropInPaths').split()
         and not receipt['factory_wifi_guard'], 'Next-boot safeguard missing')
    result = dict(status='customer-ready', unclaimed=True, next_boot='armed', hotspot_test='passed',
                  ssid=receipt['ssid'], device_id=job['device_id'], agent=intake.VERSION,
                  factory_wifi_guard=False, card_path=str(intake.CARD))
    evidence = intake.packed(dict(result, receipt_sha256=intake.digest(intake.RECEIPT.read_bytes())))
    if intake.present(READY):
        need(not READY.is_symlink() and READY.read_bytes() == evidence, 'Invalid customer receipt')
        return result
    # The config links and their originals must share a filesystem for identity-checked rollback.
    folder = Path(tempfile.mkdtemp(prefix='.robostore-check-', dir=NM))
    try:
        bench(iface, receipt['ssid'], folder)
    finally:
        if folder.exists() and not (folder / 'network.json').exists():
            shutil.rmtree(folder)
    need(ethernet(peer) == wired and intake.server_process() is False, 'Ethernet or agent state changed')
    intake.check_network()
    intake.verify(job, info['arch'])
    intake.write_new(READY, evidence, 0o600)
    return result


if __name__ == '__main__':
    os.environ.update(LC_ALL='C', PATH='/usr/sbin:/usr/bin:/sbin:/bin', SYSTEMD_PAGER='cat')
    path = Path(sys.argv[1])
    need(path.parent == NM and path.name.startswith('.robostore-check-') and not path.is_symlink()
         and path.stat().st_uid == 0 and path.stat().st_mode & 0o777 == 0o700, 'Invalid recovery directory')
    restore(path)
