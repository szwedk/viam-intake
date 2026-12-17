"""Local receiving console. The browser never receives the operator's SSH private key."""
import argparse
import contextlib
import fcntl
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import secrets
from socketserver import TCPServer
import sys
import threading
import time
import urllib.request
import webbrowser
import zipfile

if __name__ == '__main__' and sys.flags.isolated and not getattr(sys, 'frozen', False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import intake_mcp
import receive_g1
import station

BASE = Path(__file__).resolve().parent
WEB = BASE / 'web'
OFFLINE = BASE / 'dist' / receive_g1.BUNDLE
ONLINE = BASE / 'dist/RoboStore-Viam.pyz'
PORT = 8731
VERSION = '1.5.0'
MIME = {'.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg',
        '.woff2': 'font/woff2', '.css': 'text/css', '.html': 'text/html',
        '.js': 'application/javascript', '.txt': 'text/plain'}


def checked(path):
    data = station.load_bundle(path)
    expected = path.with_suffix('.pyz.sha256').read_text().split()
    if expected != [hashlib.sha256(data).hexdigest(), path.name]:
        raise station.Rejected('Installer checksum mismatch. Download a fresh release.')
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if 'receive_g1.py' not in z.namelist() or z.read('receive_g1.py') != (BASE/'receive_g1.py').read_bytes():
            raise station.Rejected('This release has inconsistent G1 helpers. Rebuild both archives.')
    return data


def usb_kit(offline):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w') as out:
        out.writestr('G1-Setup/receive_g1.py', (BASE/'receive_g1.py').read_bytes())
        out.writestr('G1-Setup/dist/' + OFFLINE.name, offline)
        out.writestr('G1-Setup/dist/' + OFFLINE.name + '.sha256',
                     f'{hashlib.sha256(offline).hexdigest()}  {OFFLINE.name}\n')
        out.writestr('G1-Setup/START-HERE.txt', 'Unitree G1 EDU only. Keep the robot parked. Verify the authorized Orin NX development PC2.\n'
                     'In this folder on PC2, run sudo /usr/bin/python3 -I receive_g1.py\n'
                     'Confirm the adapter, enter the physical serial and type APPROVE.\n'
                     'Print /var/lib/robostore-viam/customer-card.html privately. Remove factory access before shipping.\n'
                     'A standard G1 needs a separate companion. Never use the motion controller.\n')
    return data.getvalue()


def auto_kit(offline):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w') as out:
        for name in ('receive_g1.py', 'receive_auto.py', 'Receive.sh'):
            out.writestr('Robot-Setup/' + name, (BASE/name).read_bytes())
        out.writestr('Robot-Setup/dist/' + OFFLINE.name, offline)
        out.writestr('Robot-Setup/dist/' + OFFLINE.name + '.sha256',
                     f'{hashlib.sha256(offline).hexdigest()}  {OFFLINE.name}\n')
        out.writestr('Robot-Setup/START-HERE.txt',
                     'Park the robot. On the approved Linux development PC2 or companion only,\n'
                     'open this folder in a terminal. Never install on a motion controller.\n'
                     'For automatic hotspot testing, use the station over Ethernet before staging.\n'
                     'Local staging examples (choose one matching your hardware)\n'
                     'G1 EDU (Orin NX) or H2 Plus (Intel i7)   bash Receive.sh\n'
                     'G1-D (Orin NX)   bash Receive.sh --g1-d\n'
                     'AgiBot G2 development computer   bash Receive.sh --profile agibot-dev --model G2\n'
                     'AgiBot X2 companion   bash Receive.sh --profile agibot-companion --model X2\n'
                     'Standard Unitree G1 companion   bash Receive.sh --profile unitree-companion --model G1\n'
                     'Other models   bash Receive.sh --profile PROFILE --model "MODEL"\n'
                     'Use a verified profile from the station guide. This route skips the hotspot test.\n'
                     'Print the private card in ~/RoboStore-Cards/. For direct root installs use\n'
                     '/var/lib/robostore-viam/customer-card.html. Remove factory access before shipping.\n')
    return data.getvalue()


def import_job(raw, defaults):
    if not isinstance(raw, dict) or not all(isinstance(v, str) for v in raw.values()):
        raise station.Rejected('Expected an approved robot record with text fields.')
    job = {'identity': defaults.get('key', ''), 'user': defaults.get('user', ''), **raw}
    folder = Path.home()/'.ssh'
    key = job['identity']
    name = Path(key).name
    if (not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,100}', name)
            or key not in (name, '~/.ssh/' + name, str(folder/name)) or folder.is_symlink()):
        raise station.Rejected('Choose a key filename from your local .ssh directory.')
    job['identity'] = str(folder/name)
    try:
        station.validate(job)
    except OSError:
        raise station.Rejected('Check the local SSH key and its file permissions.') from None
    issue = intake_mcp.profile_issue(job)
    if issue:
        raise station.Rejected(issue)
    return job


def publish_batch(root, jobs, *, destination='inbox', resume=None):
    """Validate all reservations while both the login agent and app worker are excluded."""
    serials = {p.stem.casefold() for p in (root/'cards').glob('*.html') if not resume or p.stem != resume.stem}
    devices, pins = set(), set()
    for folder in ('inbox', 'held', 'done'):
        for path in (root/folder).glob('*.json'):
            if path == resume:
                continue  # Validated by customer_reservation under this same station lock.
            serials.add(path.stem.casefold())
            station.private(path)
            if path.stat().st_size > 16384:
                raise station.Rejected('Review oversized records in the station queue before importing.')
            previous = json.loads(path.read_bytes())
            serials.add(previous['serial'].casefold())
            devices.add(previous['device_id'])
            pins.add(station.canonical_key(previous['host_key']))
    pending = {}
    for job in jobs:
        serial, device, pin = job['serial'].casefold(), job['device_id'], job['host_key']
        if serial in serials or device in devices or pin in pins:
            raise station.Rejected('Duplicate unit, computer ID or SSH host key. Check the list and queue.')
        serials.add(serial)
        devices.add(device)
        pins.add(pin)
        data = json.dumps(job, indent=2) + '\n'
        if len(data.encode()) > 16384:
            raise station.Rejected('Approval exceeds the station record limit.')
        if resume is None:
            pending[root/destination/(job['serial']+'.json')] = data
    created = []
    try:
        for path, data in pending.items():
            station.publish(path, data)
            created.append(path)
    except OSError:
        for path in created:
            path.unlink(missing_ok=True)
        raise


def job_labels(root):
    results = []
    for folder, status in [('inbox', 'Pending'), ('held', 'Held'), ('done', 'Staged')]:
        for p in (root/folder).glob('*.json'):
            if not re.fullmatch(station.SERIAL, p.stem):
                continue
            try:
                station.private(p)
                when = p.stat().st_mtime
                label = status
                if folder == 'done' and os.path.lexists(p.with_suffix('.customer')):
                    label = 'Review'
                    with contextlib.suppress(OSError, station.Rejected, ValueError, KeyError, TypeError):
                        if p.stat().st_size <= 16384:
                            job = json.loads(p.read_bytes())
                            if job['serial'] == p.stem and station.confirmed_customer(root, job):
                                label = 'Tested'
                results.append(dict(serial=p.stem, status=label, received=when,
                                    card=folder == 'done' and label != 'Review'
                                    and (root/'cards'/(p.stem+'.html')).is_file()))
            except (OSError, station.Rejected):
                continue
    return sorted(results, key=lambda j: j['received'], reverse=True)


def safe_card(root, serial):
    # Never serve arbitrary remote HTML under the station origin.
    if not re.fullmatch(station.SERIAL, serial):
        raise station.Rejected('Invalid serial.')
    path = root/'cards'/(serial+'.html')
    receipt = root/'done'/(serial+'.json')
    station.private(path)
    station.private(receipt)
    if path.stat().st_size > 131072 or receipt.stat().st_size > 16384:
        raise station.Rejected('Card or receipt size is invalid.')
    job = json.loads(receipt.read_bytes())
    if job['serial'] != serial:
        raise station.Rejected('Check this card against the installation receipt.')
    if os.path.lexists(receipt.with_suffix('.customer')) and not station.confirmed_customer(root, job):
        raise station.Rejected('Check the verified handoff receipt before printing.')
    return station.validated_card(job, path.read_text())



def pairing_radios(info):
    # Existing-network setup does not require access-point mode.
    return [radio for radio in info.get('wifi', []) if isinstance(radio, dict)
            and radio.get('state') in ('connected', 'disconnected')
            and isinstance(radio.get('interface'), str)
            and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}', radio['interface'])]


class Console:
    def __init__(self, root):
        from accounts import Accounts
        self.root = root
        self.accounts = Accounts(root)
        # This boot-specific value can register an empty profile only. It cannot access any job.
        self.token = secrets.token_urlsafe(32)
        self.online, self.offline = checked(ONLINE), checked(OFFLINE)
        self.pending = {}
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.stopping = threading.Event()
        self.worker_thread = None
        self.delivery = threading.Lock()
        self.active = False
        self.fault = False

    def worker(self):
        while not self.stopping.is_set():
            self.wake.clear()
            try:
                if any((self.root/'inbox').glob('*.json')):
                    self.active = True
                    station.sweep(self.root, self.offline)
                self.fault = False
            except BlockingIOError:
                pass  # The optional login agent already owns the queue lock.
            except (OSError, ValueError, station.Rejected):
                self.fault = True
            finally:
                self.active = False
            self.wake.wait(30)

    def import_jobs(self, fields, token):
        with self.accounts.lock, self.lock:
            defaults = self.accounts.profile(token)['profile']
            if (set(fields) != {'jobs'} or not isinstance(fields['jobs'], list)
                    or not 1 <= len(fields['jobs']) <= 100):
                raise station.Rejected('Select a list of 1 to 100 approved robots.')
            jobs = [import_job(job, defaults) for job in fields['jobs']]
            with (self.root/'.lock').open('a') as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise station.Rejected('Station busy. Retry when the current check finishes.') from None
                publish_batch(self.root, jobs)
            self.wake.set()
            return {'queued': [job['serial'] for job in jobs]}

    def stage_bundle(self, job, token, *, customer_info=None):
        """Reserve the unit for this request and wait for the verified handoff card."""
        station.validate(job)
        with (self.root/'.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise station.Rejected('Station busy. Retry when the current check finishes.') from None
            with self.accounts.lock, self.lock:
                self.accounts.authorize(token)
                resume = None
                if customer_info is not None:
                    resume = station.customer_reservation(self.root, job, staged=customer_info['has_viam'])
                publish_batch(self.root, [job], destination='held', resume=resume)
                # An interrupted interactive delivery must never be retried by a background worker.
                name = job['serial'] + '.json'
                reserved = resume or self.root/'held'/name
            try:
                if customer_info is not None:
                    return station.customer_job(self.root, reserved, job, self.offline, self.online, customer_info)
                return station.take_job(self.root, reserved, self.offline)
            except (station.Rejected, station.Offline, OSError, ValueError, RecursionError) as exc:
                reason = str(exc) if isinstance(exc, station.Rejected) else 'Staging not confirmed. Check the computer.'
                if reserved.parent == self.root/'held':
                    with contextlib.suppress(OSError):
                        station.publish(reserved.with_suffix('.reason.txt'), reason + '\n')
                prefix = 'Customer handoff not verified. ' if customer_info is not None else 'Installation held for review. '
                raise station.Rejected(prefix + reason) from None

    def cable(self, fields, token):
        import prepare_customer
        pair = set(fields) == {'model', 'pair'} and fields['pair'] is True
        if (not pair and set(fields) != {'model'}) or fields['model'] not in ('G1 EDU', 'G1-D'):
            raise station.Rejected('Select the physical G1-D or G1 EDU label.')
        target = prepare_customer.cable_target(self, token)
        info = station.run_remote(target, self.online, probe=True)
        radios = pairing_radios(info) if pair else receive_g1.eligible(info)
        if ((not pair and info.get('has_viam') is not False) or len(radios) != 1
                or info.get('identity_source') != 'jetson-serial'):
            raise station.Rejected('Expected an eligible Jetson PC2 with a hardware ID and one managed radio.')
        device = info['device_id']
        job = dict(target, model=fields['model'], profile='unitree-dev', serial='ID-' + device.upper(),
                   interface=radios[0]['interface'], device_id=device)
        station.validate(job)
        if pair:
            return self.pair(job, info, token)
        import intake
        try:
            intake.validate(job, info)
        except ValueError as error:
            raise station.Rejected(str(error)) from None
        return self.import_jobs({'jobs': [job]}, token)

    def pair(self, job, info, token):
        import devices
        with self.accounts.lock, self.lock:
            self.accounts.authorize(token)
            try:
                devices.remember(self.root, job, info)
            except ValueError as error:
                raise station.Rejected(str(error)) from None
        return dict(id=job['device_id'], message='Paired ' + job['model'] + ' with this station. No software installed.')

    def probe(self, fields, token, *, pair=False):
        # Never accept user-selected program paths or a key upload through HTTP.
        if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,100}', fields['key']):
            raise station.Rejected('Enter a private key filename from your .ssh directory.')
        path = Path.home()/'.ssh'/fields['key']
        job = station.validate(dict(host=fields['host'], user=fields['user'], identity=str(path),
                                    host_key=fields['host_key']), probe=True)
        if fields.get('verified') is not True:
            raise station.Rejected('Verify the public key against the developer computer first.')
        serial = fields.get('serial', '')
        if fields['profile'] not in station.PROFILES or (not (pair and serial == '') and not re.fullmatch(station.SERIAL, serial)):
            raise station.Rejected('Check the computer role and serial.')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 ._+-]{0,39}', fields['model']):
            raise station.Rejected('Check the model name.')
        info = station.run_remote(job, self.online, probe=True)
        if pair:
            options = pairing_radios(info)
            if len(options) != 1:
                raise station.Rejected('Pairing needs one eligible Wi-Fi adapter. Review this computer locally.')
            job.update(profile=fields['profile'], model=fields['model'], device_id=info['device_id'],
                       serial=serial or ('ID-' + info['device_id'].upper()), interface=options[0]['interface'])
            return self.pair(job, info, token)
        if info.get('has_viam') is not False:
            raise station.Rejected('Existing or uncertain Viam state. Review this computer locally.')
        options = receive_g1.eligible(info)
        if not options:
            raise station.Rejected('No managed Wi-Fi adapter with hotspot support was found.')
        job.update({key:fields[key] for key in ('profile','model','serial')},
                   device_id=info['device_id'], interface=options[0]['interface'])
        station.validate(job)
        import intake
        try:
            intake.validate(job, info)
        except ValueError as error:
            raise station.Rejected(str(error)) from None
        public = {}
        for k in ('hostname','arch','cpu','nm_version','device_id','board_model','identity_source'):
            value = info.get(k, '')
            if not isinstance(value, str) or not re.fullmatch(r'[ -~]{0,253}',value):
                raise station.Rejected('Unexpected computer identification.')
            public[k] = value
        reference = secrets.token_hex(16)
        # A sign-out or new login during a slow probe invalidates its result.
        with self.accounts.lock, self.lock:
            session = self.accounts.authorize(token)
            now = time.monotonic()
            self.pending = {k:v for k,v in self.pending.items() if v[0] > now}
            if len(self.pending) >= 32:
                raise station.Rejected('Too many pending checks. Let earlier checks expire.')
            self.pending[reference] = (now + 300, job, [w['interface'] for w in options], session)
        return dict(probe=reference, info=public, model=job['model'], serial=job['serial'],
                    wifi=[dict(interface=w['interface'], state=w['state']) for w in options])

    def approve(self, fields, token):
        with self.accounts.lock, self.lock:
            session = self.accounts.authorize(token)
            pending = self.pending.pop(fields['probe'], None)
            if not pending or time.monotonic() > pending[0] or pending[3] != session:
                raise station.Rejected('Check expired. Verify the computer again.')
            _, job, radios, _ = pending
            if (fields.get('confirm') != 'APPROVE' or fields['serial'] != job['serial']
                    or fields['interface'] not in radios):
                raise station.Rejected('Approval did not match the checked computer.')
            job['interface'] = fields['interface']
            station.validate(job)
            name = job['serial']+'.json'
            if any(os.path.lexists(self.root/f/name) for f in ('done','inbox','held')) or os.path.lexists(
                    self.root/'cards'/(job['serial']+'.html')):
                raise station.Rejected('A record already exists for this serial. Inspect the queue first.')
            station.publish(self.root/'inbox'/name, json.dumps(job, indent=2)+'\n')
            self.wake.set()
        return {'queued':job['serial']}


class Handler(BaseHTTPRequestHandler):
    server_version = 'RoboStoreIntake'

    def log_message(self, *args):
        pass

    def valid_host(self):
        hosts = self.headers.get_all('Host', [])
        return len(hosts) == 1 and hosts[0] in (f'127.0.0.1:{self.server.server_port}',
                                                f'localhost:{self.server.server_port}')

    def send_body(self, data, mime='application/json', code=200, filename=None):
        if isinstance(data, dict):
            data = json.dumps(data).encode()
        self.send_response(code)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'")
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        if filename:
            self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
        self.end_headers()
        with contextlib.suppress(BrokenPipeError,ConnectionResetError):
            self.wfile.write(data)

    def do_GET(self):
        if not self.valid_host():
            return self.send_body({},code=403)
        path = self.path.split('?')[0]
        if path == '/health':
            return self.send_body({'version':VERSION,'station':'robostore-intake',
                                   'registered': self.server.console.accounts.registered,
                                   'challenge':hashlib.sha256(self.server.console.token.encode()).hexdigest()})
        if path == '/Robot-Setup.zip':
            return self.send_body(auto_kit(self.server.console.offline), 'application/zip', filename='Robot-Setup.zip')
        if path == '/G1-Setup.zip':
            return self.send_body(usb_kit(self.server.console.offline), 'application/zip',filename='G1-Setup.zip')
        name = 'index.html' if path == '/' else path[1:]
        if re.fullmatch(r'[A-Za-z0-9_-]+\.(?:html|css|js|svg|png|jpg|woff2|txt)', name):
            file = WEB/name
            if file.is_file():
                return self.send_body(file.read_bytes(), MIME[file.suffix])
        self.send_body({}, code=404)

    def do_POST(self):
        from accounts import AccountError
        c = self.server.console
        if (not self.valid_host() or self.headers.get_all('Origin') != ['http://' + self.headers['Host']]
                or len(self.headers.get_all('X-Intake-Session', [])) > 1
                or self.headers.get_content_type() != 'application/json'
                or self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length', [])) != 1):
            return self.send_body({'error':'Open the app on this computer to unlock the station.'}, code=403)
        token = self.headers.get('X-Intake-Session', '')
        try:
            size = int(self.headers['Content-Length'])
            if not 0 < size <= (512 * 1024 if self.path == '/api/import' else 16384):
                return self.send_body({}, code=413)
            fields = json.loads(self.rfile.read(size))
            if not isinstance(fields, dict):
                raise ValueError
            if self.path == '/api/register':
                return self.send_body(c.accounts.register(fields, token, c.token))
            if self.path == '/api/login':
                return self.send_body(c.accounts.login(fields))
            c.accounts.authorize(token)
            if self.path == '/api/me':
                result = c.accounts.profile(token)
            elif self.path == '/api/profile':
                result = c.accounts.profile(token, fields)
            elif self.path == '/api/logout':
                with c.accounts.lock, c.lock:
                    result = c.accounts.logout(token)
                    c.pending.clear()
            elif self.path == '/api/queue':
                watching = bool(c.worker_thread and c.worker_thread.is_alive() and not c.stopping.is_set())
                result = dict(jobs=job_labels(c.root), busy=c.active, fault=c.fault, watching=watching)
            elif self.path == '/api/import':
                result = c.import_jobs(fields, token)
            elif self.path == '/api/intake-options':
                import prepare_customer
                result = prepare_customer.options()
            elif self.path == '/api/prepare-customer':
                import prepare_customer
                result = prepare_customer.prepare(c, fields, token)
            elif self.path == '/api/cable':
                result = c.cable(fields, token)
            elif self.path == '/api/devices':
                import devices
                result = devices.dashboard(c.root, c.online)
                c.accounts.authorize(token)
            elif self.path == '/api/device':
                import devices
                result = devices.act(c, fields, token)
            elif self.path == '/api/send':
                import devices
                if not c.delivery.acquire(blocking=False):
                    raise station.Rejected('Wait for the current transfer to finish.')
                try:
                    result = devices.send(c, fields, token)
                finally:
                    c.delivery.release()
            elif self.path == '/api/pair':
                result = c.probe(fields, token, pair=True)
            elif self.path == '/api/probe':
                result = c.probe(fields, token)
            elif self.path == '/api/approve':
                result = c.approve(fields, token)
            elif self.path == '/api/card':
                result = {'html':safe_card(c.root, fields['serial'])}
            elif self.path == '/api/quit':
                if c.active or c.delivery.locked():
                    raise station.Rejected('Wait for the current intake to finish.')
                c.stopping.set()
                c.wake.set()
                # An HTTP handler runs on its own thread. Finish the response before
                # releasing the main loop so the packaged process cannot exit mid-reply.
                try:
                    self.send_body({'closed': True})
                    self.wfile.flush()
                finally:
                    self.server.shutdown()
                return
            else:
                return self.send_body({},code=404)
            self.send_body(result)
        except AccountError as exc:
            self.send_body({'error':str(exc)}, code=exc.status)
        except station.Offline:
            self.send_body({'error':'Computer offline. Check its address and Wi-Fi connection.'},code=409)
        except station.Rejected as exc:
            self.send_body({'error':str(exc)},code=409)
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OSError):
            self.send_body({'error':'Check the form, authorized key filename, and local file permissions.'},code=400)


class Server(ThreadingHTTPServer):
    def server_bind(self):
        # HTTPServer asks DNS for the machine's name. A loopback-only app needs
        # no reverse lookup, which can block the first Mac launch for 40 seconds.
        if self.server_address[0] != '127.0.0.1':
            raise ValueError('Intake accepts only local connections.')
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address

    def get_request(self):
        client, addr = super().get_request()
        client.settimeout(25)
        return client, addr


def start(root, port, browser):
    station.init(root)
    session = root / 'dashboard.json'
    try:
        server = Server(('127.0.0.1',port),Handler)
    except OSError:
        # A second CLI launch opens only the exact locally authenticated instance.
        station.private(session)
        record = json.loads(session.read_bytes())
        url = f'http://127.0.0.1:{port}/'
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url+'health',timeout=2) as r:
            identity = json.load(r)
        if hashlib.sha256(record['session'].encode()).hexdigest() != identity.get('challenge'):
            raise SystemExit('Port in use by a different application. Choose --port.')
        if browser:
            webbrowser.open(url if identity.get('registered') else url+'#'+record['session'])
        return
    with server:
        c = server.console = Console(root)
        for path in (session, c.accounts.setup):
            if os.path.lexists(path):
                station.private(path)
                path.unlink()
        url = f'http://127.0.0.1:{server.server_port}/'
        launch = url
        if not c.accounts.registered:
            launch += '#' + c.token
            station.publish(c.accounts.setup, (
                '<!doctype html><html lang="en"><meta charset="utf-8">'
                '<meta name="referrer" content="no-referrer"><title>RoboStore Intake</title>'
                '<h1>First sign-in</h1><p>Keep this setup link on this computer.</p>'
                f'<p><a href="{launch}" rel="noreferrer">Create the local operator profile</a></p></html>'))
        station.publish(session, json.dumps({'url':url,'session':c.token}))
        worker = threading.Thread(target=c.worker,daemon=True)
        c.worker_thread = worker
        worker.start()
        try:
            if sys.stdout:
                print('RoboStore Intake',url,flush=True)
                if not browser and not c.accounts.registered:
                    print('Open the private first-time link in', c.accounts.setup, flush=True)
            if browser:
                webbrowser.open(launch)
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            c.stopping.set()
            c.wake.set()
            worker.join()
            session.unlink(missing_ok=True)
            c.accounts.setup.unlink(missing_ok=True)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=PORT)
    parser.add_argument('--root',type=Path,default=station.DEFAULT_ROOT)
    parser.add_argument('--no-browser',action='store_true')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--self-test',action='store_true')
    modes.add_argument('--mcp',action='store_true')
    args = parser.parse_args()
    if args.mcp:
        return intake_mcp.serve(args.root)
    if not 0 <= args.port <= 65535:
        parser.error('Invalid port')
    if not getattr(sys,'frozen',False):
        # The release archives already carry the pinned QR library.
        checked(ONLINE)
        sys.path.append(str(ONLINE))
    if args.self_test:
        import intake
        import card
        import prepare_customer
        assert intake.validate and card.render and prepare_customer.prepare and (WEB/'index.html').read_bytes()
        assert {row['brand'] for row in prepare_customer.options()['models']} == {'Unitree', 'AgiBot'}
        checked(ONLINE)
        offline = checked(OFFLINE)
        with zipfile.ZipFile(io.BytesIO(auto_kit(offline))) as z:
            if z.testzip() or 'Robot-Setup/Receive.sh' not in z.namelist():
                raise SystemExit('Incomplete automatic installer.')
        kit = usb_kit(offline)
        with zipfile.ZipFile(io.BytesIO(kit)) as z:
            if z.testzip() or 'G1-Setup/receive_g1.py' not in z.namelist():
                raise SystemExit('Incomplete USB installer.')
        print('RoboStore Intake self-test passed')
        return 0
    start(args.root.expanduser(),args.port,not args.no_browser)


if __name__ == '__main__':
    sys.exit(main())
