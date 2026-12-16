"""Seed an approved, unbooted Linux development image with a one-shot intake service."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile

HERE = Path(__file__).resolve().parent
NAME = 'robostore-receive.service'
BUNDLE = 'RoboStore-Viam-offline.pyz'
PROFILES = ['h2-plus-pc2', 'unitree-dev', 'unitree-companion', 'agibot-companion']
UNIT = b'''[Unit]
Description=Stage unclaimed Viam for the next customer boot
Wants=NetworkManager.service
After=NetworkManager.service
ConditionPathExists=!/etc/viam.json
ConditionPathExists=!/var/lib/robostore-viam/first-boot-complete
StartLimitIntervalSec=360
StartLimitBurst=3

[Service]
Type=oneshot
UMask=0077
ExecStart=/usr/bin/python3 -I /usr/local/lib/robostore-receive/first_boot.py run
Restart=on-failure
RestartSec=30
TimeoutStartSec=180

[Install]
WantedBy=multi-user.target
'''


def check(condition, message):
    if not condition:
        raise ValueError(message)


def config(profile, model, interface):
    check(profile in PROFILES, 'Requires a qualified PC2 or dedicated companion image')
    check(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 ._+-]{0,39}', model), 'Invalid model')
    check(profile != 'h2-plus-pc2' or model == 'H2 Plus', 'Use the model H2 Plus for PC2')
    check(profile != 'unitree-dev' or model == 'G1 EDU', 'Only the G1 EDU PC2 image is supported')
    check(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,14}', interface), 'Invalid interface')
    return dict(profile=profile, model=model, interface=interface)


def arguments(cfg, probe):
    # The installer repeats the complete role and network checks before any write.
    if cfg['profile'] == 'unitree-dev':
        check(cfg['model'] == 'G1 EDU' and probe.get('arch') == 'aarch64'
              and probe.get('pc2_ethernet') is True, 'G1 EDU PC2 identity required')
    check(not probe['has_viam'], 'Existing Viam files. Inspect this unit manually.')
    radios = [w['interface'] for w in probe['wifi']
              if w['ap'] and w['state'] in ('connected', 'disconnected')]
    selected = cfg['interface']
    if selected == 'auto':
        check(len(radios) == 1, 'Expected exactly one usable approved Wi-Fi radio')
        selected = radios[0]
    check(selected in radios, 'Approved radio unavailable')
    device = probe['device_id']
    check(re.fullmatch(r'[a-f0-9]{12}', device), 'Invalid Linux device ID')
    return ['install', '--profile', cfg['profile'], '--model', cfg['model'],
            '--device-id', device, '--serial', 'ID-' + device.upper(), '--interface', selected]


def write(path, data, mode=0o644):
    with path.open('xb') as f:
        f.write(data)
        os.fchmod(f.fileno(), mode)
        f.flush()
        os.fsync(f.fileno())


def checked_bundle(path, expected):
    data = path.read_bytes()
    check(hashlib.sha256(data).hexdigest() == expected, 'Offline kit digest mismatch')
    with zipfile.ZipFile(path) as package:
        check(package.testzip() is None and all(any(n.endswith('-' + a) for n in package.namelist())
              for a in ('x86_64', 'aarch64')), 'Incomplete offline installer')
    return data


def seed(root, cfg):
    root = root.resolve(strict=True)
    check(root != Path('/') and (root / 'etc/systemd/system').is_dir()
          and (root / 'etc/os-release').is_file(), 'Select an offline mounted Linux system image')
    # Refuse bind mounts of the running system and image paths pointing outside the mount.
    check(not os.path.samefile(root / 'etc', '/etc'), 'Refusing the running operating system')
    app = root / 'usr/local/lib/robostore-receive'
    unit = root / 'etc/systemd/system' / NAME
    link = unit.parent / 'multi-user.target.wants' / NAME
    for path in [app, unit, link, root / 'etc/viam.json', root / 'etc/viam-defaults.json',
                 root / 'opt/viam', root / 'var/lib/robostore-viam', unit.with_name('viam-agent.service')]:
        check(path.resolve().is_relative_to(root) and not os.path.lexists(path),
              'Pre-existing installation, claim or path outside image. Refusing to seed.')
    bundle = HERE / 'dist' / BUNDLE
    sha = bundle.with_suffix('.pyz.sha256').read_text().split()[0]
    data = checked_bundle(bundle, sha)
    app.mkdir(mode=0o755, parents=True)
    link.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    write(app / BUNDLE, data)
    write(app / 'first_boot.py', Path(__file__).read_bytes())
    write(app / 'profile.json', json.dumps(dict(**cfg, sha=sha)).encode())
    write(unit, UNIT)
    # Last step arms the image. No change is made to the running host's services.
    link.symlink_to('../' + NAME)
    print('Seeded offline image. Run the receiving boot before packing the customer card.')


def receive():
    check(os.geteuid() == 0 and HERE == Path('/usr/local/lib/robostore-receive'), 'Only on a seeded image')
    cfg = json.loads((HERE / 'profile.json').read_text())
    checked_bundle(HERE / BUNDLE, cfg.pop('sha'))
    config(**cfg)
    cmd = ['/usr/bin/python3', '-I', str(HERE / BUNDLE)]
    probe = json.loads(subprocess.check_output(cmd + ['probe'], timeout=45))
    result = json.loads(subprocess.check_output(cmd + arguments(cfg, probe), timeout=110))
    check(result['status'] in ('staged', 'already-staged'), 'Missing staging confirmation')
    write(Path('/var/lib/robostore-viam/first-boot-complete'), b'staged\n', 0o600)
    print('Viam staged. Pack the matching private card from', result['card_path'])


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    actions = p.add_subparsers(dest='action', required=True)
    image = actions.add_parser('seed', help='Prepare a mounted, unbooted Linux image as root')
    image.add_argument('rootfs', type=Path)
    image.add_argument('--profile', required=True, choices=PROFILES)
    image.add_argument('--model', required=True)
    image.add_argument('--interface', default='auto')
    actions.add_parser('run', help='Reserved for systemd on a seeded image')
    args = p.parse_args()
    try:
        if args.action == 'seed':
            check(os.geteuid() == 0, 'Seed from a trusted image builder as root')
            seed(args.rootfs, config(args.profile, args.model, args.interface))
        else:
            receive()
    except (OSError, KeyError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile) as e:
        p.exit(1, f'First boot stopped: {e}\n')
