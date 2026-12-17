"""Install an unclaimed Viam agent on a qualified Linux development computer."""
import argparse
import contextlib
import fcntl
import ipaddress
import json
import os
import platform
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

import card
import guard
from receive_g1 import (MODEL_PRESETS, canonical_model, check_brand, compact, device_identity,
                        g1_d_host, hardware_fields, validate_g1, validate_profile)
from release import VERSION, SHA, SOURCE_SHA, binary, digest

PROFILES = ('h2-plus-pc2', 'unitree-dev', 'agibot-dev', 'unitree-companion', 'agibot-companion')
STATE = Path('/var/lib/robostore-viam')
DEFAULTS = Path('/etc/viam-defaults.json')
VIAM = Path('/opt/viam')
SERVICE = Path('/usr/local/lib/systemd/system/viam-agent.service')
DROPIN = Path('/etc/systemd/system/viam-agent.service.d')
CLOUD = Path('/etc/viam.json')
RECEIPT = STATE / 'receipt.json'
CARD = STATE / 'customer-card.html'
UNIT = b'''[Unit]
Description=Viam Services Agent
After=NetworkManager.service
StartLimitIntervalSec=0

[Service]
Type=exec
User=root
Restart=always
RestartSec=5
TimeoutSec=240
ExecStart=/opt/viam/bin/viam-agent --config /etc/viam.json --enable-networking
KillMode=mixed
FinalKillSignal=SIGKILL

[Install]
WantedBy=multi-user.target
'''
AGENT_ONLY = '45-robostore-agent-only.conf'
LICENSE_SHA = '4b4123aa33363783cccbd36a4e738bf67b4e5bb3932d392ce60e09a683e011aa'
AGENT_UNIT = UNIT.replace(b' --enable-networking', b'')
AGENT_GUARD = b'''[Unit]
ConditionFileNotEmpty=/etc/viam.json

[Service]
UMask=0077
ExecStart=
ExecStart=/opt/viam/bin/viam-agent --config /etc/viam.json
'''


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def run(*args):
    p = subprocess.run(args, capture_output=True, text=True, timeout=30)
    require(p.returncode == 0, f'Check failed: {args[0]} {args[1]} (exit {p.returncode})')
    return p.stdout.strip()


def prop(service, name):
    return run('systemctl', 'show', service, '--property=' + name, '--value')


def present(path):
    return os.path.lexists(path)


def obstacles():
    paths = [CLOUD, CLOUD.with_suffix('.json.old'), Path('/etc/viam-provisioning.json'),
             Path('/usr/local/bin/viam-server'), Path('/usr/bin/viam-server'),
             Path('/etc/NetworkManager/dnsmasq-shared.d/80-viam.conf'),
             Path('/etc/NetworkManager/conf.d/80-viam.conf'),
             Path('/etc/viam-agent.json'), Path('/root/.viam/cached_cloud_config')]
    return any(present(p) for p in paths) or prop('viam-server.service', 'LoadState') != 'not-found'


def installed_version(arch):
    """Report only a byte-for-byte match, never execute a pre-existing binary."""
    try:
        path = (VIAM / 'bin/viam-agent').resolve(strict=True)
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
            st = os.fstat(f.fileno())
            if stat.S_ISREG(st.st_mode) and 0 < st.st_size <= 64 * 1024**2:
                if digest(f.read(st.st_size + 1)) == SHA.get(arch):
                    return VERSION
    except (OSError, RuntimeError):
        pass
    return ''


def hotspot_port_busy():
    try:
        for line in run('ss', '-H', '-lntu').splitlines():
            fields = line.split()
            if len(fields) < 5 or fields[0] not in ('tcp', 'tcp6', 'udp', 'udp6'):
                return True
            if fields[0].startswith('tcp'):
                address, port = fields[4].rsplit(':', 1)
                if not port.isdigit():
                    return True
                if port == '80':
                    host = address.split('%')[0].strip('[]')
                    if host == '*':
                        return True
                    ip = ipaddress.ip_address(host)
                    ip = getattr(ip, 'ipv4_mapped', None) or ip
                    if ip.is_unspecified or str(ip) == '10.42.0.1':
                        return True
    except (OSError, ValueError, subprocess.SubprocessError):
        return True
    return False


def active_dropin(drops, name):
    path = DROPIN / name
    try:
        if str(path) not in drops or DROPIN.is_symlink() or path.is_symlink() or not path.is_file():
            return False
        if path.stat().st_size > 4096:
            return False
        data = path.read_bytes()
        if name == AGENT_ONLY:
            return data == AGENT_GUARD
        base = dropin('', '')
        if data == base:
            return True
        prefix = base + f'ExecCondition=/usr/bin/python3 -I {STATE}/guard.py '.encode()
        return data.startswith(prefix) and bool(re.fullmatch(
            rb'[A-Za-z0-9][A-Za-z0-9_.-]{0,14} [a-f0-9]{64}\n', data[len(prefix):]))
    except OSError:
        return False


def server_process():
    """Process evidence only. Online state must come from the owner's Viam dashboard."""
    try:
        status = subprocess.run(['pgrep', '-x', 'viam-server'], timeout=3, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
        return {0: True, 1: False}.get(status)
    except (OSError, subprocess.SubprocessError):
        return None


def inventory():
    from customer import GATE, GATE_BODY, READY
    require(platform.system() == 'Linux' and Path('/run/systemd/system').is_dir(),
            'Linux with systemd is required on the target.')
    cpu = re.search(r'^(?:model name|Hardware)\s*:\s*(.+)$', Path('/proc/cpuinfo').read_text(), re.M)
    require(prop('NetworkManager.service', 'ActiveState') == 'active', 'NetworkManager must be active')
    version = run('nmcli', '-g', 'VERSION', 'general')
    wifi = []
    ethernet = []
    for line in run('nmcli', '-t', '-f', 'DEVICE,TYPE,STATE', 'device', 'status').splitlines():
        iface, kind, state = line.split(':', 2)
        if kind == 'ethernet':
            ethernet.append(iface)
        if kind == 'wifi':
            ap = run('nmcli', '-g', 'WIFI-PROPERTIES.AP', 'device', 'show', iface)
            driver = ''
            with contextlib.suppress(OSError, ValueError, subprocess.SubprocessError):
                driver = run('nmcli', '-g', 'GENERAL.DRIVER', 'device', 'show', iface)
            wifi.append(dict(interface=iface, state=state, ap=(ap == 'yes'), driver=driver))
    arch = platform.machine()
    hardware = hardware_fields(ethernet, run)
    links = []
    for iface in ethernet + [item['interface'] for item in wifi]:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,14}', iface):
            continue
        try:
            mac = (Path('/sys/class/net')/iface/'address').read_text().strip()
            if re.fullmatch(r'(?:[0-9a-f]{2}:){5}[0-9a-f]{2}', mac):
                links.append(dict(mac=mac, kind='ethernet' if iface in ethernet else 'wifi'))
        except OSError:
            pass
    drops = prop('viam-agent.service', 'DropInPaths').split()
    customer_staged = customer_ready = False
    # The station probe runs without sudo. Check the loaded gate and stat its private
    # evidence without reading the customer's card, credentials or installation receipt.
    with contextlib.suppress(OSError):
        if str(GATE) in drops and not DROPIN.is_symlink():
            gate = GATE.lstat()
            customer_staged = (stat.S_ISREG(gate.st_mode) and gate.st_uid == 0
                               and not gate.st_mode & 0o022 and gate.st_size == len(GATE_BODY)
                               and GATE.read_bytes() == GATE_BODY)
        proof = READY.lstat()
        customer_ready = (stat.S_ISREG(proof.st_mode) and proof.st_uid == 0 and proof.st_nlink == 1
                          and stat.S_IMODE(proof.st_mode) == 0o600 and 0 < proof.st_size <= 4096)
    return dict(hostname=platform.node(), arch=arch, agent_version=installed_version(arch),
                hotspot_port_busy=hotspot_port_busy(), staged_hotspot=active_dropin(drops, '50-robostore.conf'),
                agent_only=active_dropin(drops, AGENT_ONLY),
                links=links, python_version='.'.join(map(str, sys.version_info[:2])),
                agent_state=prop('viam-agent.service', 'ActiveState'),
                agent_enabled=prop('viam-agent.service', 'UnitFileState') == 'enabled',
                customer_staged=customer_staged, customer_ready=customer_ready,
                guarded='/etc/systemd/system/viam-agent.service.d/40-robostore-wait.conf' in drops,
                configured=present(CLOUD), server_process=server_process(),
                nm_version=version, wifi=wifi, cpu=cpu[1] if cpu else 'unknown',
                has_viam=any(present(p) for p in (CLOUD, DEFAULTS, VIAM, RECEIPT)) or
                prop('viam-agent.service', 'LoadState') != 'not-found' or obstacles(),
                **hardware, **device_identity(arch, hardware))


def validate_hardware(job, info):
    profile = job['profile']
    require(profile in PROFILES, 'An approved development PC or companion is required')
    require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,47}', job['serial']), 'Invalid unit ID')
    require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}', job['interface']), 'Invalid interface')
    require(re.fullmatch(r'[0-9a-f]{12}', job['device_id']) and job['device_id'] == info['device_id'],
            'Device ID mismatch. Verify the computer before enrolling.')
    require(info['arch'] in SHA, 'Unsupported Linux architecture')
    host = info.get('hostname')
    require(isinstance(host, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,252}', host),
            'Invalid computer name. Verify the development computer.')
    hostname = host.lower().split('.')[0]
    board = info.get('board_model', '')
    require(isinstance(board, str), 'Invalid development board information.')
    identity = info.get('identity_source')
    require(identity in (None, 'machine-id', 'jetson-serial'), 'Unrecognized computer identity.')
    is_pc2 = info.get('pc2_ethernet')
    if profile.endswith('-companion'):
        require(not is_pc2 and identity != 'jetson-serial' and not g1_d_host(hostname)
                and not any(re.search(r'pc[ ._-]*0*2(?!\d)', label, re.I) for label in (hostname, board)),
                'Onboard PC2 detected. Verify the role and select the specific developer profile.')
    validate_profile(profile, job['model'])
    model = canonical_model(job['model'])
    family = check_brand(profile, job['model'])
    for label in (hostname, board):
        observed = check_brand(profile, label)
        require(not observed or observed == family, 'Computer and model disagree. Verify the target.')
    if profile.endswith('-companion'):
        if model == 'G1-D':
            require(identity == 'machine-id' and is_pc2 is False,
                    'G1-D requires an independently verified companion or its Jetson development PC2.')
        return
    if g1_d_host(hostname):
        require(profile == 'unitree-dev' and model == 'G1-D',
                'G1-D requires its own Unitree development PC2 profile')
    if is_pc2 or family == 'g1' or identity == 'jetson-serial':
        require(profile == 'unitree-dev' and model in ('G1 EDU', 'G1-D'),
                'Only a verified G1 EDU or G1-D PC2 supports onboard G1 intake')
        require(identity != 'machine-id', 'Jetson PC2 hardware identity required.')
        validate_g1(info, model, hardware_only=True)
        return
    if profile == 'h2-plus-pc2':
        require(info['arch'] == 'x86_64' and re.search(r'\bi7-\d', info.get('cpu', ''), re.I)
                and hostname == 'unitree-h2-pc2',
                'H2 Plus requires the verified Intel i7 PC2 user-development computer')
    else:
        require(compact(hostname) != 'unitreeh2pc2' and 'h2plus' not in compact(hostname),
                'Use the specific H2 Plus PC2 profile')


def validate(job, info):
    validate_hardware(job, info)
    version = re.match(r'^(\d+)\.(\d+)', info['nm_version'])
    require(version and tuple(map(int, version.groups())) >= (1, 30), 'NetworkManager 1.30+ required')
    adapter = next((w for w in info['wifi'] if w['interface'] == job['interface']), None)
    require(adapter and adapter['ap'] and adapter['state'] in ('connected', 'disconnected'),
            'Select a managed, available, AP-capable Wi-Fi interface')
    require('8852bu' not in str(adapter.get('driver', '')).lower(),
            'This 8852bu radio cannot safely run the native hotspot. Existing networking is unchanged.')
    return adapter


def check_network():
    require(shutil.which('dnsmasq'), 'dnsmasq is required for NetworkManager shared mode')
    require(run('nmcli', 'radio', 'wifi') == 'enabled', 'Wi-Fi radio disabled')
    require(prop('hostapd.service', 'ActiveState') == 'inactive', 'An existing hotspot service is active')
    for line in run('nmcli', '-t', '-f', 'UUID,TYPE', 'connection', 'show', '--active').splitlines():
        uid, kind = line.split(':', 1)
        if kind in ('wifi', '802-11-wireless'):
            mode = run('nmcli', '-g', '802-11-wireless.mode', 'connection', 'show', 'uuid', uid)
            require(mode in ('', 'infrastructure'), 'A Wi-Fi AP or peer connection is already active')
    subnet = ipaddress.ip_network('10.42.0.0/24')
    for route in json.loads(run('ip', '-j', '-4', 'route', 'show', 'table', 'all')):
        dst = route.get('dst', 'default')
        if dst != 'default':
            require(not ipaddress.ip_network(dst, strict=False).overlaps(subnet),
                    'The Viam 10.42.0.0/24 subnet conflicts with an existing route')
    for line in run('ss', '-H', '-lntu').splitlines():
        fields = line.split()
        address, port = fields[4].rsplit(':', 1)
        if address.split('%')[0] in ('*', '0.0.0.0', '[::]', '10.42.0.1'):
            busy = {'tcp': ('53', '80', '4772'), 'udp': ('53', '67')}.get(fields[0], ())
            require(port not in busy, 'Conflicting network listener on port ' + port)
    require(shutil.disk_usage('/opt').free > 512 * 1024**2, 'Less than 512 MiB free on /opt')


def _settings(job, ssid, password, *, customer):
    manufacturer = 'AgiBot' if job['profile'].startswith('agibot-') else 'Unitree'
    return {
        'advanced_settings': {'disable_system_configuration': True},
        'system_configuration': {'forward_system_logs': 'disable'},
        'network_configuration': {
            'manufacturer': manufacturer if customer else 'RoboStore', 'model': job['model'],
            'hotspot_interface': job['interface'], 'hotspot_prefix': 'viam-setup' if customer else 'RoboStore',
            'hotspot_ssid': ssid, 'hotspot_password': password,
            'disable_captive_portal_redirect': False, 'disable_bt_provisioning': True,
            'disable_wifi_provisioning': False, 'bluetooth_trust_all': False,
            'turn_on_hotspot_if_wifi_has_no_internet': False,
            'offline_before_starting_hotspot_minutes': 2, 'device_reboot_after_offline_minutes': 0,
        }
    }


def customer_ssid_prefix(model):
    short = ''.join(x for x in model if x.isalnum())[:8].lower() or 'robot'
    return f'viam-setup-{short}-'


def defaults(job, *, customer=False):
    if customer:
        ssid = customer_ssid_prefix(job['model']) + secrets.token_hex(6)
    else:
        short = ''.join(x for x in job['model'] if x.isalnum())[:10] or 'Robot'
        ssid = 'RoboStore-' + short + '-' + secrets.token_hex(4).upper()
    alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'
    password = ''.join(secrets.choice(alphabet) for _ in range(18))
    return _settings(job, ssid, password, customer=customer)


def verify_customer_defaults(job, receipt):
    # A valid file hash alone does not guarantee the native, unclaimed Viam setup policy.
    require(receipt['files'].get(str(DEFAULTS), {}).get('mode') == 0o600,
            'Missing private Viam defaults in the customer receipt.')
    data = DEFAULTS.read_bytes()
    password = json.loads(data)['network_configuration']['hotspot_password']
    ssid = receipt['ssid']
    # Compare canonical bytes so duplicate JSON keys cannot hide a portal override.
    require(isinstance(ssid, str) and re.fullmatch(customer_ssid_prefix(job['model']) + r'[0-9a-f]{12}', ssid)
            and isinstance(password, str) and re.fullmatch(r'[A-Za-z0-9]{18}', password)
            and data == packed(_settings(job, ssid, password, customer=True)),
            'Existing setup differs from native Viam customer settings. Left untouched.')


def dropin(interface, protected):
    # The drop-in survives updates of the vendor unit, including an upstream --install.
    unit = '''[Unit]
After=NetworkManager-wait-online.service

[Service]
UMask=0077
ExecStart=
ExecStart=/opt/viam/bin/viam-agent --config /etc/viam.json --enable-networking
'''
    if protected:
        unit += f'ExecCondition=/usr/bin/python3 -I {STATE}/guard.py {interface} {protected}\n'
    return unit.encode()


def packed(data):
    return (json.dumps(data, sort_keys=True, indent=2) + '\n').encode()


def write_new(path, data, mode):
    # Link into place without ever following or replacing an existing destination.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(data)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
            os.link(f.name, path)
        finally:
            os.unlink(f.name)


def verify(job, arch):
    require(not present(CLOUD) and not obstacles(), 'Existing Viam state or a customer claim detected')
    require(RECEIPT.is_file() and not RECEIPT.is_symlink(), 'Missing local receipt')
    r = json.loads(RECEIPT.read_text())
    require(r['job'] == job and r['agent_sha256'] == SHA[arch], 'Different installation already present')
    for target, expected in r['files'].items():
        path = Path(target)
        require(not path.is_symlink() and path.stat().st_uid == 0 and
                path.stat().st_mode & 0o777 == expected['mode'] and
                digest(path.read_bytes()) == expected['sha256'], 'Staged file changed: ' + path.name)
    if r.get('mode') in ('customer', 'viam'):
        verify_customer_defaults(job, r)
    require(digest((VIAM / 'bin/viam-agent').read_bytes()) == SHA[arch], 'Installed agent changed')
    require(run('systemctl', 'is-enabled', 'viam-agent.service') == 'enabled', 'Agent is not enabled')
    require(prop('viam-agent.service', 'ActiveState') == 'inactive', 'Agent is no longer staged')
    require(prop('viam-agent.service', 'FragmentPath') == str(SERVICE), 'Unexpected service definition')
    require(str(DROPIN / '50-robostore.conf') in prop('viam-agent.service', 'DropInPaths'),
            'Missing service safeguards')
    require('--enable-syscfg' not in prop('viam-agent.service', 'ExecStart'), 'Unexpected system management')
    return r


def stage(job, info, bundle, *, customer=False, viam_only=False):
    """Use Viam branding for offline handoff without claiming a live Ethernet test."""
    require(not (customer and viam_only), 'Select one handoff mode.')
    mode = 'customer' if customer else 'viam' if viam_only else None
    adapter = validate(job, info)
    arch = info['arch']
    if present(RECEIPT):
        existing = verify(job, arch)
        require(existing.get('mode') == mode, 'Existing installation uses a different handoff mode.')
        return 'already-staged', existing
    require(not info['has_viam'] and not any(present(x) for x in (STATE, DROPIN, SERVICE)),
            'Existing Viam installation or partial setup. Left untouched.')
    require(sys.version_info >= (3, 10), 'Native hotspot staging requires Python 3.10+')
    check_network()
    protected = ''
    if adapter['state'] == 'connected' and not customer:
        current = guard.active_uuid(job['interface'])
        require(re.fullmatch(r'[a-fA-F0-9-]{36}', current), 'Cannot identify current Wi-Fi connection')
        protected = digest(current.encode())
    data = binary(arch, bundle)
    cfg = defaults(job, customer=customer or viam_only)
    net = cfg['network_configuration']
    page = card.render(job['model'], job['serial'], net['hotspot_ssid'], net['hotspot_password'])
    cache = VIAM / 'cache' / f'viam-agent-factory-{arch}'
    files = {
        cache: (data, 0o755), DEFAULTS: (packed(cfg), 0o600), CARD: (page.encode(), 0o600),
        STATE / 'guard.py': (bundle.read('guard.py'), 0o600),
        STATE / 'viam-agent.LICENSE': (bundle.read('viam-agent.LICENSE'), 0o644),
        STATE / 'viam-agent-source.tar.gz': (bundle.read('viam-agent-source.tar.gz'), 0o644),
        DROPIN / '50-robostore.conf': (dropin(job['interface'], protected), 0o644),
        SERVICE: (UNIT, 0o644),
    }
    if customer:
        from customer import GATE, GATE_BODY, RESTORE
        files[GATE] = (GATE_BODY, 0o644)
        files[RESTORE] = (bundle.read('customer.py'), 0o600)
    receipt = dict(job=job, agent_version=VERSION, agent_sha256=SHA[arch], ssid=net['hotspot_ssid'],
                   factory_wifi_guard=bool(protected), files={
                       str(p): dict(sha256=digest(buf), mode=mode) for p, (buf, mode) in files.items()})
    if mode:
        receipt['mode'] = mode
    return 'staged', publish_install(files, cache, RECEIPT, receipt, lambda: verify(job, arch))


def stage_agent(job, info, bundle):
    """Install only the agent on a fresh PC. Keep networking and system setup under OS control."""
    validate_hardware(job, info)
    arch = info['arch']
    require(info.get('configured') is False and info.get('has_viam') is False
            and info.get('agent_state') == 'inactive' and not obstacles()
            and prop('viam-agent.service', 'LoadState') == 'not-found'
            and not prop('viam-agent.service', 'DropInPaths')
            and not any(present(p) for p in (CLOUD, DEFAULTS, VIAM, SERVICE, DROPIN, STATE,
                                             DROPIN.parent / 'viam-agent.service',
                                             DROPIN.parent / 'multi-user.target.wants/viam-agent.service')),
            'Existing or uncertain Viam state. Agent-only setup requires a fresh computer.')
    cache = VIAM / 'cache' / f'viam-agent-factory-{arch}'
    guard_path = DROPIN / AGENT_ONLY
    record = STATE / 'agent-only.json'
    source = bundle.read('viam-agent-source.tar.gz')
    license_text = bundle.read('viam-agent.LICENSE')
    require(digest(source) == SOURCE_SHA and digest(license_text) == LICENSE_SHA,
            'Missing or damaged original Viam source or license')
    files = {
        cache: (binary(arch, bundle), 0o755),
        STATE / 'claim_local.py': (bundle.read('claim_local.py'), 0o600),
        STATE / 'viam-agent.LICENSE': (license_text, 0o644),
        STATE / 'viam-agent-source.tar.gz': (source, 0o644),
        SERVICE: (AGENT_UNIT, 0o644), guard_path: (AGENT_GUARD, 0o644),
    }
    receipt = dict(job=job, agent_version=VERSION, agent_sha256=SHA[arch], mode='agent-only')

    def confirm():
        require(not obstacles() and not present(DEFAULTS) and installed_version(arch) == VERSION
                and record.read_bytes() == packed(receipt)
                and all(not p.is_symlink() and p.read_bytes() == data for p, (data, _) in files.items()),
                'Agent-only files or claim changed during installation.')
        command = prop('viam-agent.service', 'ExecStart')
        require(prop('viam-agent.service', 'DropInPaths').split() == [str(guard_path)]
                and '/opt/viam/bin/viam-agent --config /etc/viam.json' in command
                and '--enable-' not in command and prop('viam-agent.service', 'ActiveState') == 'inactive'
                and run('systemctl', 'is-enabled', 'viam-agent.service') == 'enabled',
                'Agent-only guard or service state not confirmed.')
        return dict(status='agent-staged', device_id=job['device_id'], agent=VERSION)

    return publish_install(files, cache, record, receipt, confirm)


def publish_install(files, cache, record, receipt, confirm):
    link = VIAM / 'bin/viam-agent'
    created = []
    dirs = []
    enabling = False
    try:
        require(not obstacles() and not present(VIAM) and not present(DEFAULTS),
                'Viam appeared during staging')
        for folder in (STATE, VIAM, VIAM / 'bin', VIAM / 'cache', DROPIN):
            mode = 0o700 if folder == STATE else 0o755
            folder.mkdir(mode=mode)
            dirs.append(folder)
            folder.chmod(mode)
        SERVICE.parent.mkdir(exist_ok=True, parents=True)
        for path, (buf, mode) in files.items():
            write_new(path, buf, mode)
            created.append(path)
        link.symlink_to(cache)
        created.append(link)
        write_new(record, packed(receipt), 0o600)
        created.append(record)
        run('systemctl', 'daemon-reload')
        require(prop('viam-agent.service', 'FragmentPath') == str(SERVICE), 'Service path not recognized')
        enabling = True
        run('systemctl', 'enable', 'viam-agent.service')
        return confirm()
    except BaseException:
        # Never remove a now-active unit or data if someone began provisioning concurrently.
        if not present(CLOUD) and (not enabling or prop('viam-agent.service', 'ActiveState') == 'inactive'):
            if enabling:
                run('systemctl', 'disable', 'viam-agent.service')
            for path in reversed(created):
                path.unlink(missing_ok=True)
            for folder in reversed(dirs):
                with contextlib.suppress(OSError):
                    folder.rmdir()
            run('systemctl', 'daemon-reload')
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('probe', help='Read hardware and Viam status only')
    install = sub.add_parser('install', help='Stage for a future boot, never start now')
    agent = sub.add_parser('agent-only', help='Wait for customer configuration without managing Wi-Fi')
    handoff = sub.add_parser('customer', help='Test an unclaimed hotspot over direct Ethernet and arm next boot')
    handoff.add_argument('--ethernet-peer', required=True)
    handoff.add_argument('--export-card', action='store_true', help='Private station pipe only')
    for command in (install, agent, handoff):
        command.add_argument('--profile', required=True, choices=PROFILES)
        for field in ('model', 'serial', 'interface', 'device-id'):
            command.add_argument('--' + field, required=True)
    install.add_argument('--export-card', action='store_true', help='Private station pipe only')
    install.add_argument('--viam-only', action='store_true',
                         help='Stage the native Viam hotspot and private card without a live test')
    args = parser.parse_args()
    os.environ.update(LC_ALL='C', PATH='/usr/sbin:/usr/bin:/sbin:/bin', SYSTEMD_PAGER='cat')
    try:
        if args.command == 'probe':
            print(json.dumps(inventory()))
            return
        require(os.geteuid() == 0, 'Run on an approved development PC as root')
        require(not getattr(args, 'export_card', False) or not sys.stdout.isatty(), 'Do not print private cards in the terminal')
        job = {k: getattr(args, k) for k in ('profile', 'model', 'serial', 'interface', 'device_id')}
        with open('/run/robostore-viam.lock', 'a') as lock, zipfile.ZipFile(sys.argv[0]) as bundle:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.command == 'agent-only':
                print(json.dumps(stage_agent(job, inventory(), bundle)))
                return
            if args.command == 'customer':
                import customer
                result = customer.prepare(job, inventory(), bundle, args.ethernet_peer)
                if args.export_card:
                    result['card_html'] = CARD.read_text()
                print(json.dumps(result))
                return
            status, receipt = stage(job, inventory(), bundle, viam_only=args.viam_only)
            result = dict(status=status, ssid=receipt['ssid'], factory_wifi_guard=receipt['factory_wifi_guard'],
                          agent=VERSION, card_path=str(CARD))
            if args.export_card:
                result['card_html'] = CARD.read_text()
            print(json.dumps(result))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        parser.exit(1, f'Intake stopped: {exc}\n')
