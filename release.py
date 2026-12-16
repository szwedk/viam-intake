"""Upstream Linux release pins. Refresh both platforms together after qualification."""
import hashlib
import urllib.request

VERSION = '1.3.1'
SHA = {
    'x86_64': 'b4c4ab106a045b802ec5ca722b78e71acfd1980e410ac18dc33befa4548e0122',
    'aarch64': '607e8ed29928946ea4672a477f76250326e835b2ae263576df50c2e8c0b40306',
}
SOURCE_SHA = '5a85197e5a7d2fdd0aa541a2cb711ce3198771fc24ef3970204f0dec41a35091'
SOURCE_URL = f'https://codeload.github.com/viamrobotics/agent/tar.gz/refs/tags/v{VERSION}'
BASE = 'https://storage.googleapis.com/packages.viam.com/apps/viam-agent/'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checked(data, expected):
    if digest(data) != expected:
        raise ValueError('Upstream package failed SHA-256 verification. No installation performed.')
    return data


def fetch(url, expected):
    with urllib.request.urlopen(url, timeout=60) as response:
        if not response.geturl().startswith('https://'):
            raise ValueError('Refusing a downgrade from HTTPS')
        return checked(response.read(80 * 1024 * 1024), expected)


def binary(arch, bundle=None):
    path = f'viam-agent-v{VERSION}-{arch}'
    if bundle and path in bundle.namelist():
        return checked(bundle.read(path), SHA[arch])
    return fetch(BASE + path, SHA[arch])
