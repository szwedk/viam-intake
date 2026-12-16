"""Set up or stop this user's private receiving queue on macOS."""
import argparse
import hashlib
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile

import station

BASE = Path(__file__).resolve().parent
LABEL = 'com.robostore.viam-receiving'
AGENT = Path.home() / 'Library/LaunchAgents' / (LABEL + '.plist')
DOMAIN = 'gui/' + str(os.getuid())
HOME = station.DEFAULT_ROOT
APP = HOME / 'app'


def atomic_copy(source, target, mode=0o600):
    data = source.read_bytes()
    if not data:
        raise ValueError(f'Empty source file {source.name}')
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
        f.write(data)
        f.flush()
        os.fchmod(f.fileno(), mode)
        os.fsync(f.fileno())
    os.replace(f.name, target)


def state():
    return subprocess.run(['/bin/launchctl', 'print', DOMAIN + '/' + LABEL],
                          text=True, capture_output=True)


def start():
    if AGENT.exists() or AGENT.is_symlink() or state().returncode == 0:
        raise SystemExit('Station already installed. Use status or stop before reinstalling.')
    station.init(HOME)
    for p in (APP, APP / 'dist'):
        p.mkdir(mode=0o700, exist_ok=True)
        station.private(p, directory=True)
    for name in ('RoboStore-Viam.pyz', 'RoboStore-Viam-offline.pyz'):
        src = BASE / 'dist' / name
        data = station.load_bundle(src)
        if hashlib.sha256(data).hexdigest() != src.with_suffix('.pyz.sha256').read_text().split()[0]:
            raise SystemExit('Bundle checksum mismatch. Rebuild before installing.')
        subprocess.run([sys.executable, '-I', str(src), '--help'], check=True,
                       stdout=subprocess.DEVNULL)
        atomic_copy(src, APP / 'dist' / name)
        atomic_copy(src.with_suffix('.pyz.sha256'), APP / 'dist' / (name + '.sha256'))
    atomic_copy(BASE / 'station.py', APP / 'station.py')
    # Outside iCloud Documents, so a background process won't depend on evicted source files.
    # Only the logged-in user can approve jobs in this directory.
    spec = {
        'Label': LABEL, 'ProcessType': 'Background', 'RunAtLoad': True, 'StartInterval': 30,
        'WatchPaths': [str(HOME / 'inbox')], 'WorkingDirectory': str(APP),
        'ProgramArguments': [sys.executable, '-I', str(APP / 'station.py'), 'once',
                             '--bundle', str(APP / 'dist/RoboStore-Viam-offline.pyz')],
        'Umask': 0o077, 'StandardOutPath': str(HOME / 'receiving.log'),
        'StandardErrorPath': str(HOME / 'errors.log'),
    }
    AGENT.parent.mkdir(parents=True, exist_ok=True)
    station.publish(AGENT, plistlib.dumps(spec).decode())
    subprocess.run(['/bin/launchctl', 'bootstrap', DOMAIN, str(AGENT)], check=True)
    print('Receiving approved arrivals while logged in. Private inbox:', HOME / 'inbox')


def stop():
    if state().returncode == 0:
        import fcntl
        with (HOME / '.lock').open('a') as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SystemExit('An intake is running. Let it finish first.')
            subprocess.run(['/bin/launchctl', 'bootout', DOMAIN + '/' + LABEL], check=True)
    if AGENT.is_file() and plistlib.loads(AGENT.read_bytes()).get('Label') == LABEL:
        AGENT.unlink()
    print('Automatic intake stopped. Cards and approvals preserved.')


def status():
    process = state()
    print('Registered at login' if process.returncode == 0 else 'Not registered')
    for line in process.stdout.splitlines():
        if line.strip().startswith(('runs =', 'last exit code =', 'run interval =')):
            print(line.strip())
    for folder in ('inbox', 'held', 'done', 'cards'):
        print(folder, len(list((HOME / folder).glob('*.html' if folder == 'cards' else '*.json'))))


if __name__ == '__main__':
    if sys.platform != 'darwin' or os.getuid() == 0 or sys.version_info < (3, 10):
        sys.exit('Run as your macOS login user with Python 3.10+.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['start', 'stop', 'status'])
    os.umask(0o077)
    args = parser.parse_args()
    {'start': start, 'stop': stop, 'status': status}[args.action]()
