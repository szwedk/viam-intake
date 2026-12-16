"""systemd ExecCondition. Keep the connected factory radio available on warehouse boots."""
import hashlib
from pathlib import Path
import subprocess
import sys
import time


def active_uuid(interface):
    proc = subprocess.run(['nmcli', '-g', 'GENERAL.CON-UUID', 'device', 'show', interface],
                          timeout=6, capture_output=True, text=True, check=True)
    return proc.stdout.strip()


def should_start(interface, protected_hash, wait=45):
    if Path('/etc/viam.json').exists() or not protected_hash:
        return True
    deadline = time.monotonic() + wait
    while True:
        try:
            current = active_uuid(interface)
        except (OSError, subprocess.SubprocessError):
            if time.monotonic() >= deadline:
                raise RuntimeError('Cannot check the provisioning radio. Inspect NetworkManager before setup.') from None
            time.sleep(3)
            continue
        if current and current != '--':
            return hashlib.sha256(current.encode()).hexdigest() != protected_hash
        if time.monotonic() >= deadline:
            return True
        time.sleep(3)


if __name__ == '__main__':
    try:
        ready = should_start(*sys.argv[1:])
    except RuntimeError as error:
        print(error, file=sys.stderr)
        sys.exit(2)
    if not ready:
        print('Factory Wi-Fi is active. Waiting for a boot away from the intake network.')
        sys.exit(1)
