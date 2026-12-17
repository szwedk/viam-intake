"""Verify the macOS app in place without accessing the operator's queue or browser."""
import hashlib
import http.client
import io
import json
from pathlib import Path
import os
import plistlib
import secrets
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ARCHIVES = ('RoboStore-Viam.pyz', 'RoboStore-Viam-offline.pyz')
RECEIVERS = ('receive_g1.py', 'receive_auto.py', 'Receive.sh')
APP = 'RoboStore Intake'


def check(ok, reason):
    if not ok:
        raise SystemExit(reason)


def inputs():
    for name in ('app.py', 'prepare_customer.py', 'web/index.html', 'web/style.css', 'web/app.js', 'web/OFL.txt',
                 *RECEIVERS, 'intake_mcp.py', 'station.py', 'accounts.py'):
        path = ROOT / name
        check(path.is_file() and not path.is_symlink() and path.read_bytes(), f'Missing source file {name}')
    for archive in ARCHIVES:
        path = ROOT / 'dist' / archive
        expected = path.with_suffix('.pyz.sha256').read_text().split()[0]
        check(hashlib.sha256(path.read_bytes()).hexdigest() == expected, f'Checksum mismatch for {archive}')
        with zipfile.ZipFile(path) as z:
            check(not z.testzip() and all(i.file_size for i in z.infolist()), f'Incomplete {archive}')
            for name in ('card.py', 'guard.py', 'customer.py', 'intake.py', 'receive_g1.py', 'release.py'):
                check(z.read(name) == (ROOT / name).read_bytes(), f'Rebuild stale {archive} ({name})')
            for arch in ('x86_64', 'aarch64'):
                found = any(n.startswith('viam-agent-v') and n.endswith('-' + arch) for n in z.namelist())
                check(found == ('offline' in archive), f'Incorrect binary selection for {archive}')
        subprocess.run([sys.executable, '-I', path, '--help'], check=True, stdout=subprocess.DEVNULL)


def verify_server(binary, directory, env):
    """Smoke-test a separate empty queue on an ephemeral loopback port."""
    queue = Path(directory) / 'test-queue'
    session = queue / 'dashboard.json'
    process = subprocess.Popen([binary, '--no-browser', '--port', '0', '--root', queue],
                               cwd=directory, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 30
        while not session.exists():
            check(process.poll() is None and time.monotonic() < deadline, 'Local server failed to launch')
            time.sleep(0.1)
        record = json.loads(session.read_bytes())
        origin = record['url'].rstrip('/')
        check(origin.startswith('http://127.0.0.1:'), 'Expected a loopback listener')
        port = int(origin.rsplit(':', 1)[1])
        token = record['session']

        def request(method, path, fields=None):
            client = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
            try:
                headers = {'Origin': origin, 'Content-Type': 'application/json',
                           'X-Intake-Session': token}
                data = json.dumps(fields or {}).encode() if method == 'POST' else None
                client.request(method, path, data, headers)
                response = client.getresponse()
                check(response.status == 200, f'Local request failed for {path}')
                return response.read()
            finally:
                client.close()
        check(request('GET', '/') == (ROOT / 'web/index.html').read_bytes(), 'Unexpected dashboard')
        for folder, scripts in (('G1-Setup', ('receive_g1.py',)), ('Robot-Setup', RECEIVERS)):
            with zipfile.ZipFile(io.BytesIO(request('GET', f'/{folder}.zip'))) as kit:
                for item in (*scripts, 'dist/' + ARCHIVES[1], 'dist/' + ARCHIVES[1] + '.sha256'):
                    check(kit.read(f'{folder}/{item}') == (ROOT / item).read_bytes(),
                          f'Incorrect {folder} download resource {item}')
                check(kit.read(f'{folder}/START-HERE.txt').strip(), f'Missing {folder} instructions')
        registration = {'name': 'Build Test', 'station': 'Build bench', 'email': 'test@example.invalid',
                        'password': secrets.token_urlsafe(24)}
        token = json.loads(request('POST', '/api/register', registration))['token']
        check(token and token != record['session'], 'Expected a new authenticated session')
        check(json.loads(request('POST', '/api/queue'))['jobs'] == [], 'Expected an empty isolated queue')
        request('POST', '/api/quit')
        check(process.wait(timeout=10) == 0, 'Local server failed to quit')
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


def verify(app):
    contents = app / 'Contents'
    resources = contents / 'Resources'
    binary = contents / 'MacOS' / APP
    plist = plistlib.loads((contents / 'Info.plist').read_bytes())
    check(plist['CFBundleExecutable'] == APP and plist['CFBundleIdentifier'] == 'com.robostore.intake',
          'Unexpected app identity')
    check((resources / plist['CFBundleIconFile']).stat().st_size > 0, 'Missing app icon')
    subprocess.run(['/usr/bin/codesign', '--verify', '--strict', '--deep', app], check=True)
    subprocess.run(['/usr/bin/lipo', binary, '-verify_arch', os.environ['INTAKE_ARCH']], check=True)
    binaries = [p for p in (contents / 'Frameworks').rglob('*') if p.is_file() and not p.is_symlink()
                and (p.suffix in ('.so', '.dylib') or p.name == 'Python')]
    links = subprocess.check_output(['/usr/bin/otool', '-L', binary, *binaries], text=True)
    for line in links.splitlines():
        if line.startswith('\t/'):
            check(line.startswith(('\t/System/Library/', '\t/usr/lib/')),
                  f'External runtime dependency outside macOS: {line.strip()}')
    # Check real paths as well as the PyInstaller-style __file__ lookup.
    web_files = [p.relative_to(ROOT) for p in (ROOT / 'web').rglob('*')
                 if p.is_file() and not any(s.startswith('.') for s in p.relative_to(ROOT).parts)]
    archives = ['dist/' + a + suffix for a in ARCHIVES for suffix in ('', '.sha256')]
    for name in (*RECEIVERS, *web_files, *archives):
        original = (ROOT / name).read_bytes()
        check((resources / name).read_bytes() == original, f'Incorrect app asset {name}')
        check((contents / 'Frameworks' / name).read_bytes() == original, f'Unreachable app asset {name}')
    with tempfile.TemporaryDirectory() as directory:
        # The app must run without access to the build-time venv or user files.
        env = {'HOME': directory, 'TMPDIR': directory, 'PATH': '/usr/bin:/bin:/usr/sbin:/sbin',
               'LANG': 'en_US.UTF-8', 'LC_ALL': 'en_US.UTF-8'}
        def launch(arg, data=''):
            return subprocess.run([binary, arg], env=env, cwd=directory, input=data, text=True,
                                  stdout=subprocess.PIPE, check=True, timeout=40).stdout
        launch('--self-test')
        initialize = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
            'protocolVersion': '2025-06-18', 'capabilities': {},
            'clientInfo': {'name': 'build-check', 'version': '1'}}}
        result = json.loads(launch('--mcp', json.dumps(initialize) + '\n'))
        check(result.get('id') == 1 and 'serverInfo' in result.get('result', {}),
              'Bundled MCP initialization did not return a valid handshake')
        verify_server(binary, directory, env)
    print('App signature, resources, self-test, loopback dashboard and MCP stdio verified.')


if __name__ == '__main__':
    if len(sys.argv) == 1:
        inputs()
    else:
        verify(Path(sys.argv[1]).resolve())
