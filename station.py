#!/usr/bin/env python3
"""Run Viam intake for explicitly approved robot computers. Python 3.10+, OpenSSH."""
import argparse
import base64
import fcntl
from functools import lru_cache
import hashlib
import io
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time
import zipfile

DEFAULT_ROOT = Path.home() / ".robostore-viam"
DEFAULT_BUNDLE = Path(__file__).resolve().parent / "dist" / "RoboStore-Viam.pyz"
PROFILES = ("h2-plus-pc2", "unitree-dev", "agibot-dev", "unitree-companion", "agibot-companion")
TARGET = ("host", "user", "identity", "host_key")
INSTALL = ("profile", "model", "serial", "interface", "device_id")
SERIAL = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}"

# The root-owned temporary directory is created *after* sudo. No prior SCP,
# shell redirection, PATH lookup, shared upload path, or executable from the inbox.
RECEIVER = """import hashlib, os, subprocess, sys, tempfile
os.umask(0o077)
size, digest = sys.argv[1:3]
data = sys.stdin.buffer.read(int(size) + 1)
if len(data) != int(size) or hashlib.sha256(data).hexdigest() != digest:
    sys.exit(65)
with tempfile.TemporaryDirectory(dir='/tmp', prefix='viam-intake-') as directory:
    path = os.path.join(directory, 'intake.pyz')
    with open(path, 'xb') as out:
        out.write(data)
    sys.exit(subprocess.call([sys.executable, '-I', path] + sys.argv[3:], stdin=subprocess.DEVNULL))
"""


class Rejected(Exception):
    """A permanent failure with a fixed, safe-to-display message."""


class Offline(Exception):
    """Only pre-authentication network failures can be retried unattended."""


def private(path, *, directory=False):
    st = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise Rejected("expected a private, locally owned regular file or directory")


def init(root):
    for path in (root, *(root / part for part in ("inbox", "done", "held", "cards"))):
        path.mkdir(mode=0o700, exist_ok=True, parents=True)
        private(path, directory=True)


def publish(path, data):
    """Publish complete files at 0600 without replacing existing files or links."""
    with tempfile.NamedTemporaryFile(dir=path.parent) as tmp:
        tmp.write(data.encode("utf-8"))
        tmp.flush()
        os.fsync(tmp.fileno())
        os.link(tmp.name, path)


def canonical_key(public_key):
    pieces = public_key.strip().split(maxsplit=2)
    if len(pieces) < 2 or pieces[0] != "ssh-ed25519" or "\n" in public_key.strip():
        raise Rejected("expected one independently verified Ed25519 public host key")
    try:
        blob = base64.b64decode(pieces[1], validate=True)
    except ValueError:
        raise Rejected("invalid public host key") from None
    if len(blob) != 51 or not blob.startswith(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"):
        raise Rejected("invalid Ed25519 key structure")
    return "ssh-ed25519 " + base64.b64encode(blob).decode("ascii")


def link_local(host):
    address, _, scope = host.partition('%')
    if not re.fullmatch(r'(?:en\d+|eth\d+|en[a-z0-9]{1,12})', scope):
        return False
    try:
        ip = ipaddress.IPv6Address(address)
        return ip.is_link_local and ip.compressed == address
    except ValueError:
        return False


def validate(job, *, probe=False):
    fields = TARGET if probe else TARGET + INSTALL
    if not isinstance(job, dict) or set(job) != set(fields) or any(type(v) is not str for v in job.values()):
        raise Rejected("incorrect or missing job fields")
    if len(job["host"]) > 253 or not link_local(job["host"]) and not all(
        re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
        for label in job["host"].split(".")
    ):
        raise Rejected("expected one literal host name or IPv4 address")
    if not re.fullmatch(r"[a-z_][a-z0-9_.-]{0,31}", job["user"]):
        raise Rejected("invalid SSH user")
    identity = Path(job["identity"])
    if not identity.is_absolute() or re.search(r"[%$\x00-\x1f]", str(identity)):
        raise Rejected("expected an absolute, literal SSH identity path")
    private(identity)
    job["host_key"] = canonical_key(job["host_key"])
    if not probe and (
        job["profile"] not in PROFILES or not re.fullmatch(SERIAL, job["serial"])
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._+-]{0,39}", job["model"])
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,14}", job["interface"])
        or not re.fullmatch(r"[0-9a-f]{12}", job["device_id"])
    ):
        raise Rejected("invalid device, profile, model, serial or interface")
    return job


def load_bundle(path):
    data = path.read_bytes()
    if not 0 < len(data) <= 64 * 1024 * 1024:
        raise Rejected("unexpected bundle size")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if "__main__.py" not in archive.namelist():
                raise Rejected("bundle lacks __main__.py")
    except zipfile.BadZipFile:
        raise Rejected("invalid zipapp") from None
    return data


def cable_interface(host):
    """Require a direct wired route. A robot can also have a second address over Wi-Fi."""
    def read(*args):
        return subprocess.run(args, capture_output=True, text=True, timeout=6, check=True,
                              env={"LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}).stdout
    try:
        address, _, scope = host.partition('%')
        ip = ipaddress.ip_address(address)
        if (not ip.is_private or ip.is_loopback or ip.is_multicast or ip.is_unspecified
                or (ip.version == 6 and not link_local(host)) or (ip.version == 4 and '%' in host)):
            raise ValueError
        shared = host == "192.168.123.164"
        if sys.platform == "darwin":
            route = read("/sbin/route", "-n", "get", *(["-inet6"] if scope else []), host)
            match = re.search(r"(?m)^\s*interface:\s*(en\d+)\s*$", route)
            if match and "GATEWAY" not in route and (not scope or scope == match[1]):
                iface = match[1]
                ports = read("/usr/sbin/networksetup", "-listallhardwareports")
                ethernet = re.search(r"(?im)^Hardware Port: [^\n]*(?:Ethernet|\bLAN\b)[^\n]*\nDevice: "
                                     + re.escape(iface) + r"$", ports)
                state = read("/sbin/ifconfig", iface)
                local = (r"\binet6 fe80:[^ ]+%" + re.escape(iface) + r" " if scope else
                         r"\binet 192\.168\.123\.\d+ " if shared else r"\binet [\d.]+ ")
                if ethernet and "status: active" in state and re.search(local, state):
                    return iface
        elif sys.platform == "linux":
            route = json.loads(read("ip", "-j", "route", "get", address, *(["oif", scope] if scope else [])))[0]
            iface = route["dev"]
            if ("gateway" not in route and re.fullmatch(r"(?:eth|en)[a-zA-Z0-9_.-]{1,13}", iface)
                    and (not scope or scope == iface)
                    and (not shared or route.get("prefsrc", "").startswith("192.168.123."))
                    and not (Path("/sys/class/net")/iface/"wireless").exists()):
                return iface
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError, TypeError):
        pass
    if host == "192.168.123.164":
        raise Rejected("Connect PC2 directly by Ethernet. Set the adapter to 192.168.123.99/24 with no gateway.")
    raise Rejected("Connect the development computer directly by Ethernet and refresh.")


def trusted_cable_key(host):
    """Look up the user's existing pin, including hashed OpenSSH known_hosts records."""
    try:
        known = Path.home()/".ssh"/"known_hosts"
        result = subprocess.run(["/usr/bin/ssh-keygen", "-F", host, "-f", str(known)],
                                text=True, capture_output=True, timeout=5)
        entries = [s.split() for s in result.stdout.splitlines() if s and not s.startswith("#")]
        if result.returncode == 0 and all(not e[0].startswith("@") for e in entries if e):
            pins = {canonical_key(" ".join(e[1:3])) for e in entries if len(e) >= 3
                    and (e[0] == host or e[0].startswith("|1|")) and e[1] == "ssh-ed25519"}
            if len(pins) == 1:
                return pins.pop()
            if len(pins) > 1 and (link_local(host) or ipaddress.IPv4Address(host).is_private):
                # Many approved computers share a cable address. Select only among
                # existing pins. SSH independently enforces that exact key on every call.
                cable_interface(host)
                offered = subprocess.run(["/usr/bin/ssh-keyscan", "-T", "4", "-t", "ed25519", host],
                                         text=True, capture_output=True, timeout=6)
                rows = [s.split() for s in offered.stdout.splitlines() if s and not s.startswith("#")]
                if offered.returncode == 0 and len(rows) == 1 and len(rows[0]) == 3 and rows[0][0] == host:
                    key = canonical_key(" ".join(rows[0][1:]))
                    if key in pins:
                        return key
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    raise Rejected("No matching trusted SSH key. Verify the computer’s key in known_hosts.")


def run_remote(job, bundle, *, probe=False, agent_only=False, customer=False, wired=False):
    if sum((probe, agent_only, customer)) > 1:
        raise Rejected("Choose a single installer operation.")
    target_args = ["probe" if probe else "agent-only" if agent_only else "customer" if customer else "install"]
    if not probe:
        for name in INSTALL:
            target_args.extend(["--" + name.replace("_", "-"), job[name]])
        if not agent_only:
            target_args.append("--export-card")
    command = [] if probe or job["user"] == "root" else ["/usr/bin/sudo", "-n", "--"]
    command.extend(["/usr/bin/python3", "-I", "-c", RECEIVER, str(len(bundle)),
                    hashlib.sha256(bundle).hexdigest(), *target_args])
    return _exchange(job, command, bundle, timeout=20 if probe else 420,
                     wired=wired or customer, ethernet_peer=customer)


# Only copies an operator-selected, pinned file. Never execute the payload on receipt.
TOOL_RECEIVER = """import hashlib, json, os, re, stat, sys, tempfile
from pathlib import Path
os.umask(0o077)
name, size, checksum, expected, source = sys.argv[1:]
def check(ok):
    if not ok: sys.exit(65)
check(os.geteuid() != 0 and not os.path.lexists('/etc/viam.json'))
document = name in ('intake-report.txt', 'setup-guide.txt')
mode = 0o600 if document else 0o700
check((document or re.fullmatch('[a-z][a-z0-9_-]{0,39}', name)) and 0 < int(size) <= (32768 if document else 16777216))
identity = (Path('/proc/device-tree/serial-number').read_bytes().rstrip(b'\\x00\\n\\r')
            if source == 'jetson-serial' else Path('/etc/machine-id').read_bytes())
check(hashlib.sha256(identity).hexdigest()[:12] == expected)
data = sys.stdin.buffer.read(int(size) + 1)
check(len(data) == int(size) and hashlib.sha256(data).hexdigest() == checksum)
folder = Path.home()
parts = ('RoboStore', checksum[:12]) if document else ('.local', 'share', 'robostore-tools')
for part in parts:
    folder = folder / part
    folder.mkdir(mode=0o700, exist_ok=True)
    info = folder.lstat()
    check(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o022)
dest = folder / name
if os.path.lexists(dest):
    info = dest.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and info.st_nlink == 1
          and stat.S_IMODE(info.st_mode) == mode and info.st_size == len(data) and dest.read_bytes() == data)
    result = 'already-installed'
else:
    with tempfile.NamedTemporaryFile(dir=str(folder)) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fchmod(tmp.fileno(), mode)
        os.fsync(tmp.fileno())
        os.link(tmp.name, dest)
    result = 'installed'
check(dest.read_bytes() == data and stat.S_IMODE(dest.stat().st_mode) == mode)
print(json.dumps({'status':result}))
"""


def send_tool(job, data, basename, sha256):
    if (not re.fullmatch('[a-z][a-z0-9_-]{0,39}', basename)
            or not 0 < len(data) <= 16 * 1024**2):
        raise Rejected("Unexpected tool or size.")
    return _send_file(job, data, basename, sha256)


def send_document(job, data, basename, sha256):
    if basename not in ('intake-report.txt', 'setup-guide.txt') or not 0 < len(data) <= 32768:
        raise Rejected("Unexpected document or size.")
    return _send_file(job, data, basename, sha256)


def _send_file(job, data, basename, sha256):
    if (hashlib.sha256(data).hexdigest() != sha256 or job['user'] == 'root'
            or job['identity_source'] not in ('machine-id', 'jetson-serial')):
        raise Rejected("Tool, account or identity is not eligible.")
    command = ["/usr/bin/python3", "-I", "-c", TOOL_RECEIVER, basename, str(len(data)), sha256,
               job["device_id"], job["identity_source"]]
    status = _exchange(job, command, data, timeout=90).get("status")
    if status not in ("installed", "already-installed"):
        raise Rejected("Tool installation was not confirmed.")
    return status


def _exchange(job, command, bundle, *, timeout, wired=False, ethernet_peer=False):
    options = [
        "BatchMode=yes", "IdentitiesOnly=yes", "PreferredAuthentications=publickey",
        "PasswordAuthentication=no", "KbdInteractiveAuthentication=no",
        "StrictHostKeyChecking=yes", "HostKeyAlgorithms=ssh-ed25519",
        "HostKeyAlias=intake-target", "UserKnownHostsFile=known_hosts",
        "GlobalKnownHostsFile=/dev/null", "VerifyHostKeyDNS=no", "UpdateHostKeys=no",
        "CheckHostIP=no", "ForwardAgent=no", "ClearAllForwardings=yes",
        "ControlMaster=no", "ConnectTimeout=8", "ConnectionAttempts=1",
    ]
    if wired or ethernet_peer or job["host"] == "192.168.123.164":
        options.append("BindInterface=" + cable_interface(job["host"]))
    # Use a fresh private working directory so path expansion cannot affect the pin.
    with tempfile.TemporaryDirectory(prefix="viam-pin-") as work:
        publish(Path(work) / "known_hosts", "intake-target " + job["host_key"] + "\n")
        ssh = ["/usr/bin/ssh", "-F", "/dev/null", "-T", "-i", job["identity"]]
        for option in options:
            ssh.extend(["-o", option])
        remote = shlex.join(command)
        if ethernet_peer:
            # Expand the sshd-provided peer in the remote shell before sudo filters its environment.
            # An empty or invalid peer is refused by the installer.
            remote += ' --ethernet-peer="${SSH_CONNECTION%% *}"'
        ssh.extend(["-l", job["user"], "--", job["host"], remote])
        try:
            result = subprocess.run(ssh, cwd=work, input=bundle, capture_output=True,
                                    env={**os.environ, "LC_ALL": "C"}, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise Rejected("operation timed out, verify robot state before retry") from None
    # Never surface the remote streams. They may include the card or other secrets.
    if result.returncode == 255:
        if re.match(rb"ssh: (?:Could not resolve hostname |connect to host [^\r\n]+ port 22: "
                    rb"(?:Connection refused|Connection timed out|Operation timed out|No route to host|"
                    rb"Network is unreachable|Host is down))", result.stderr):
            raise Offline
        raise Rejected("SSH failed, verify host pin, authorization and robot state")
    if result.returncode:
        raise Rejected(f"remote exit {result.returncode}, check sudo, profile and probe")
    try:
        report = json.loads(result.stdout)
    except (ValueError, RecursionError):
        raise Rejected("unexpected response, verify robot state") from None
    if not isinstance(report, dict):
        raise Rejected("unexpected response type")
    return report


@lru_cache(maxsize=1)
def _card_renderer():
    """Load only the local app's renderer. Never import a selected --bundle or a job file."""
    try:
        source = Path(__file__).resolve().with_name("card.py")
        if getattr(sys, "frozen", False) or (source.is_file() and str(source.parent) in sys.path):
            from card import render
            return render

        # The portable kit and -I login watcher have no site packages or loose card.py.
        # Import a private snapshot of the fixed, co-installed online archive. It includes Segno.
        archive = DEFAULT_BUNDLE
        sidecar = archive.with_suffix(".pyz.sha256")
        if archive.is_symlink() or sidecar.is_symlink():
            raise Rejected("unexpected link in the local renderer installation")
        data = load_bundle(archive)
        if sidecar.read_text(encoding="ascii").split() != [hashlib.sha256(data).hexdigest(), archive.name]:
            raise Rejected("local renderer checksum mismatch, reinstall the receiving kit")
        with tempfile.TemporaryDirectory(prefix="intake-renderer-") as work:
            snapshot = Path(work) / archive.name
            snapshot.write_bytes(data)
            sys.path.insert(0, str(snapshot))
            try:
                from card import render
            finally:
                sys.path.remove(str(snapshot))
            return render
    except (ImportError, OSError, ValueError, zipfile.BadZipFile):
        raise Rejected("local card renderer unavailable, reinstall the receiving kit") from None


def validated_card(job, body, ssid=None):
    """Recreate the complete page, including QR, before a customer can open it."""
    model, serial = job.get("model"), job.get("serial")
    if (not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._+-]{0,39}", model)
            or not isinstance(serial, str) or not re.fullmatch(SERIAL, serial)
            or not isinstance(body, str) or not 0 < len(body) <= 131072):
        raise Rejected("invalid card or receipt, verify the robot locally")
    short = "".join(c for c in model if c.isalnum())[:10]
    allowed = rf"(?:RoboStore-{short}-[0-9A-F]{{8}}|viam-setup-{short[:8].lower()}-[0-9a-f]{{12}})"
    values = re.findall(r"<dd>([^<]*)</dd>", body)
    if (len(values) != 2 or (ssid is not None and ssid != values[0])
            or not re.fullmatch(allowed, values[0])
            or not re.fullmatch(r"[A-Za-z0-9]{18}", values[1])):
        raise Rejected("card does not match the robot or hotspot, verify the robot locally")
    regenerated = _card_renderer()(model, serial, *values)
    if regenerated != body:
        raise Rejected("card integrity check failed, verify the robot locally")
    return regenerated


def _saved_handoff(root, job):
    """Validate any previous handoff before reusing its exact reservation and card."""
    name = job["serial"]
    paths = [root / folder / (name + ".json") for folder in ("done", "held", "inbox")]
    done, _, inbox = paths
    existing = [path for path in paths if os.path.lexists(path)]
    card = root / "cards" / (name + ".html")
    marker = done.with_suffix(".customer")
    if not existing and not os.path.lexists(card) and not os.path.lexists(marker):
        return None, None
    if len(existing) != 1 or existing[0] == inbox:
        raise Rejected("Check the existing approval and handoff records for this serial.")
    path = existing[0]
    private(path)
    if path.stat().st_size > 16384:
        raise Rejected("Oversized handoff record.")
    previous = validate(json.loads(path.read_bytes()))
    # The paired device can be reached via a different address since the original staging.
    if dict(previous, host=job["host"]) != job:
        raise Rejected("Existing handoff belongs to a different approval.")
    body = None
    if os.path.lexists(card):
        private(card)
        if card.stat().st_size > 131072:
            raise Rejected("Oversized setup card.")
        body = card.read_text()
        # A matching confirmation already covers the originally validated page bytes.
        # Re-render only on resumption without a marker or when opening a card.
        if not os.path.lexists(marker):
            validated_card(job, body)
    if path == done and not body:
        raise Rejected("Check the missing setup card before retrying.")
    if os.path.lexists(marker):
        private(marker)
        if path != done or marker.stat().st_size > 1024 or marker.read_text() != _confirmation(path, body):
            raise Rejected("Customer verification no longer matches this card and approval.")
    return path, body


def _confirmation(path, body):
    from release import VERSION
    return json.dumps(dict(status="customer-ready", hotspot_test="passed", next_boot="armed",
                           unclaimed=True, agent=VERSION, receipt=hashlib.sha256(path.read_bytes()).hexdigest(),
                           card=hashlib.sha256(body.encode()).hexdigest()), sort_keys=True) + "\n"


def customer_reservation(root, job, *, staged):
    path, body = _saved_handoff(root, job)
    if not staged and body:
        raise Rejected("This computer no longer matches its previous installation. Review the existing card.")
    return path


def confirmed_customer_card(root, job):
    marker = root / "done" / (job["serial"] + ".customer")
    if not os.path.lexists(marker):
        return None
    _, body = _saved_handoff(root, job)
    return body if os.path.lexists(marker) else None


def confirmed_customer(root, job):
    return bool(confirmed_customer_card(root, job))


def customer_job(root, path, job, bundle, online, before):
    """Only a verified private card and a second wired probe can complete the handoff."""
    from release import VERSION
    import intake
    previous, body = _saved_handoff(root, job)
    if previous != path:
        raise Rejected("The handoff reservation changed.")
    _card_renderer()
    report = run_remote(job, bundle, customer=True)
    if (report.get("status") != "customer-ready" or report.get("hotspot_test") != "passed"
            or report.get("next_boot") != "armed" or report.get("unclaimed") is not True
            or report.get("agent") != VERSION or not isinstance(report.get("ssid"), str)
            or not report["ssid"].startswith(intake.customer_ssid_prefix(job["model"]))
            or report.get("factory_wifi_guard") is not False or report.get("device_id") != job["device_id"]):
        raise Rejected("The installer did not confirm an unclaimed, tested hotspot for the next boot.")
    page = validated_card(job, report.get("card_html"), report["ssid"])
    if body and page != body:
        raise Rejected("The setup card changed. Check the existing installation.")
    after = run_remote(job, online, probe=True, wired=True)
    adapter = intake.validate(job, after)
    previous_adapter = intake.validate(job, before)
    if (after.get("configured") is not False or after.get("has_viam") is not True
            or after.get("agent_state") != "inactive" or after.get("agent_version") != VERSION
            or after.get("staged_hotspot") is not True or after.get("server_process") is not False
            or after.get("agent_enabled") is not True or after.get("hotspot_port_busy") is not False
            or after.get("customer_staged") is not True or after.get("customer_ready") is not True
            or adapter.get("driver") != previous_adapter.get("driver")
            or any(after.get(k) != before.get(k) for k in ("identity_source", "arch"))):
        raise Rejected("The final Ethernet check could not confirm the unclaimed installation.")
    if not body:
        publish(root / "cards" / (job["serial"] + ".html"), page)
    done = root / "done" / path.name
    if path != done:
        path.rename(done)
    marker = done.with_suffix(".customer")
    if not os.path.lexists(marker):
        publish(marker, _confirmation(done, page))
    if not confirmed_customer(root, job):
        raise Rejected("The station could not confirm this setup card.")
    return "customer-ready"


def take_job(root, path, bundle):
    private(path)
    if path.stat().st_size > 16384:
        raise Rejected("oversized approval")
    job = validate(json.loads(path.read_bytes()))
    if path.name != job["serial"] + ".json":
        raise Rejected("serial must match job filename")
    card = root / "cards" / (job["serial"] + ".html")
    if os.path.lexists(root / "done" / path.name) or os.path.lexists(card):
        raise Rejected("prior receipt or card, check for duplicate")
    _card_renderer()  # Fail before staging if this station cannot safely produce the handoff.
    report = run_remote(job, bundle)
    if (report.get("status") not in ("staged", "already-staged")
            or not isinstance(report.get("ssid"), str) or not report["ssid"]
            or not isinstance(report.get("card_html"), str) or not report["card_html"].strip()):
        raise Rejected("missing staging confirmation or card, verify robot state")
    publish(card, validated_card(job, report["card_html"], report["ssid"]))
    path.rename(root / "done" / path.name)
    return report["status"]


def sweep(root, bundle):
    held = pending = 0
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for path in sorted((root / "inbox").glob("*.json")):
            label = path.stem if re.fullmatch(SERIAL, path.stem) else "(invalid filename)"
            try:
                message = take_job(root, path, bundle)
            except Offline:
                pending += 1
                message = "offline, still pending"
            except (Rejected, ValueError, OSError, RecursionError) as exc:
                held += 1
                reason = str(exc) if isinstance(exc, Rejected) else "check JSON, file ownership and paths"
                name = path.name if label != "(invalid filename)" else f"invalid-{time.time_ns()}.json"
                dest = root / "held" / name
                if os.path.lexists(dest):
                    dest = dest.with_name(f"{dest.stem}-{time.time_ns()}.json")
                path.rename(dest)
                publish(dest.with_suffix(".reason.txt"), reason + "\n")
                message = "held, " + reason
            print(label, message, flush=True)
    return 1 if held else 2 if pending else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("init", "probe", "approve", "once", "watch"):
        sub = actions.add_parser(action)
        sub.add_argument("--root", type=Path, default=DEFAULT_ROOT)
        if action in ("probe", "once", "watch"):
            sub.add_argument("--bundle", type=Path, default=DEFAULT_BUNDLE)
        if action in ("probe", "approve"):
            for field in TARGET + (INSTALL if action == "approve" else ()):
                sub.add_argument("--" + field.replace("_", "-"), required=True,
                                 choices=PROFILES if field == "profile" else None)
        if action == "watch":
            sub.add_argument("--interval", type=int, default=30)
    args = parser.parse_args(argv)
    root = args.root.expanduser()
    init(root)
    if args.action == "init":
        print(root)
        return 0
    if args.action in ("approve", "probe"):
        probe = args.action == "probe"
        job = {k: getattr(args, k) for k in (TARGET if probe else TARGET + INSTALL)}
        job["host_key"] = Path(job["host_key"]).expanduser().read_text(encoding="utf-8")
        job["identity"] = str(Path(job["identity"]).expanduser().absolute())
        validate(job, probe=probe)
        if probe:
            result = run_remote(job, load_bundle(args.bundle), probe=True)
            fields = ("hostname", "device_id", "arch", "wifi", "has_viam", "nm_version", "cpu")
            if "card_html" in result or "device_id" not in result:
                raise Rejected("unexpected probe response")
            print(json.dumps({k: result[k] for k in fields if k in result}, indent=2))
        else:
            name = job["serial"] + ".json"
            if os.path.lexists(root / "done" / name):
                raise Rejected("serial already completed")
            publish(root / "inbox" / name, json.dumps(job, indent=2) + "\n")
            print(job["serial"], "approved")
        return 0
    bundle = load_bundle(args.bundle)
    if args.action == "once":
        return sweep(root, bundle)
    if args.interval < 5:
        raise Rejected("minimum polling interval is 5 seconds")
    print("Watching approved jobs in", root / "inbox", flush=True)
    while True:
        sweep(root, bundle)
        time.sleep(args.interval)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Offline:
        sys.exit("Robot offline")
    except Rejected as exc:
        sys.exit(str(exc))
    except (OSError, ValueError):
        sys.exit("Check queue ownership, lock, approval, bundle and key paths")
