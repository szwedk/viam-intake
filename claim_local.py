"""Customer-only setup on the Linux development computer. No intake or station dependencies.

Run sudo /usr/bin/python3 -I claim_local.py --device-id YOUR_ID and paste the
machine credentials privately, or redirect the downloaded viam.json into stdin.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import sys
import tempfile
import termios


ROOT = Path("/")
SERVICE = "viam-agent.service"
DROP = "/etc/systemd/system/viam-agent.service.d/"
LEGACY = DROP + "40-robostore-wait.conf"
STANDALONE = DROP + "45-robostore-agent-only.conf"
AGENT = "/opt/viam/bin/viam-agent"
CACHE = "/opt/viam/cache/"
CONFIG = "/etc/viam.json"
LIMIT = 16384
# Exact v1.3.1 binaries, systemd fragments and credential guards.
PINS = {
    "aarch64": "607e8ed29928946ea4672a477f76250326e835b2ae263576df50c2e8c0b40306",
    "x86_64": "b4c4ab106a045b802ec5ca722b78e71acfd1980e410ac18dc33befa4548e0122",
    LEGACY: "4e1799c23be18e7ef69659e5a571512e9c6b0661d5905ca612551436029504a0",
    STANDALONE: "08674824241aee633b5cc5b94c23382ad9c8b6c10fa60409fb42478c56ad5e28",
    "/etc/systemd/system/" + SERVICE: "a5957257cf645603c82eb5b2f133ec27f7415b3063f5c6df03a88cf478fac56f",
    "/usr/local/lib/systemd/system/" + SERVICE: "36e003fb6cda6b45aecdc36abc35b70318a4fa25e7f7a9ab8268952c5f3c5765",
}


class Stop(Exception):
    """Only fixed, non-sensitive messages may reach the terminal."""


def check(ok, message="The installed service or computer could not be verified. Setup stopped."):
    if not ok:
        raise Stop(message)


def objects(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs), "Duplicate JSON fields are not allowed.")
    return result


def credentials(raw):
    error = "Use the complete machine credentials JSON for a new Viam machine."
    check(0 < len(raw) <= LIMIT, error)
    try:
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=objects)
    except (ValueError, RecursionError):
        raise Stop(error) from None
    check(type(obj) is dict, error)
    cloud = obj["cloud"] if set(obj) == {"cloud"} else obj
    check(type(cloud) is dict and {"id", "app_address"} <= set(cloud)
          <= {"id", "app_address", "secret", "api_key"}, error)
    check(isinstance(cloud["id"], str) and re.fullmatch(
        r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", cloud["id"])
        and int(cloud["id"].replace("-", ""), 16) != 0
        and cloud["app_address"] in ("https://app.viam.com", "https://app.viam.com:443"), error)
    # Match v1.3.1 CloudConfig's optional fields. Keep both valid credentials
    # and never discard a malformed API key in favor of the legacy secret.
    if cloud.get("secret") in (None, ""):
        cloud.pop("secret", None)
    if cloud.get("api_key") is None:
        cloud.pop("api_key", None)
    check("secret" in cloud or "api_key" in cloud, error)
    if "secret" in cloud:
        check(isinstance(cloud["secret"], str) and re.fullmatch(r"[!-~]{8,1024}", cloud["secret"]), error)
    if "api_key" in cloud:
        key = cloud["api_key"]
        check(type(key) is dict and set(key) == {"id", "key"} and isinstance(key["id"], str)
              and re.fullmatch(r"[A-Za-z0-9_-]{8,128}", key["id"]) and isinstance(key["key"], str)
              and re.fullmatch(r"[!-~]{8,1024}", key["key"]), error)
    return (json.dumps({"cloud": cloud}) + "\n").encode("ascii")


def read_private(stream):
    if not stream.isatty():
        return stream.read(LIMIT + 1)
    fd = stream.fileno()
    saved = termios.tcgetattr(fd)
    hidden = saved.copy()
    hidden[3] &= ~(termios.ECHO | termios.ECHONL)
    try:
        termios.tcsetattr(fd, termios.TCSAFLUSH, hidden)
        print("Paste your machine credentials now. Input is hidden. Finish with a blank line.",
              file=sys.stderr, flush=True)
        data = bytearray()
        while len(data) <= LIMIT:
            line = stream.readline(LIMIT + 1 - len(data))
            if not line.strip():
                break
            data.extend(line)
        return bytes(data)
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, saved)


def run(*args):
    proc = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=60, text=True,
                          env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "SYSTEMD_PAGER": "cat"})
    check(proc.returncode == 0)
    return proc.stdout.strip()


def prop(field, service=SERVICE):
    return run("systemctl", "show", service, "--property=" + field, "--value")


def local(name):
    return ROOT / name.lstrip("/")


def trusted(name, directory=False):
    path = local(name)
    info = path.lstat()
    check(info.st_uid == 0 and not info.st_mode & 0o022 and
          (stat.S_ISDIR(info.st_mode) if directory else
           stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 64 * 1024**2))
    return path


def tree(field):
    for prefix in ("/proc/device-tree/", "/sys/firmware/devicetree/base/"):
        try:
            return local(prefix + field).read_bytes().rstrip(b"\x00\n\r")
        except FileNotFoundError:
            pass
    return b""


def hardware(expected, legacy):
    arch = platform.machine()
    host = platform.node().split(".")[0]
    check(platform.system() == "Linux" and arch in PINS and arch in ("aarch64", "x86_64")
          and host and not re.search(r"pc[-_]?1|mcu|mdu|motion|controller|sport", host, re.I))
    orin = arch == "aarch64" and re.search(rb"\bOrin[ _-]+NX\b", tree("model"), re.I)
    if legacy or orin:
        check(orin and run("nmcli", "-g", "GENERAL.TYPE", "device", "show", "eth0") == "ethernet"
              and any(ip.split("/")[0] == "192.168.123.164" for ip in
                      run("nmcli", "-g", "IP4.ADDRESS", "device", "show", "eth0").splitlines()))
        identity = tree("serial-number")
        check(re.fullmatch(rb"[A-Za-z0-9]{8,32}", identity) and re.search(rb"\d", identity)
              and len(set(identity.lower())) > 1)
    else:
        identity = local("/etc/machine-id").read_bytes()
        check(re.fullmatch(rb"[0-9a-f]{32}", identity.strip()))
    check(hashlib.sha256(identity).hexdigest()[:12] == expected, "Device ID mismatch. Check the label.")
    return arch


def unclaimed():
    conflicts = ("/root/.viam/cached_cloud_config", "/opt/viam/bin/viam-server",
                 "/usr/local/bin/viam-server", "/usr/bin/viam-server",
                 "/var/lib/robostore-viam/receipt.json", "/var/lib/robostore-viam/customer-card.html")
    check(not any(os.path.lexists(local(p)) for p in conflicts)
          and not any(local("/etc").glob("viam*.json*"))
          and not any(local("/root/.viam").glob("cached_cloud_config*"))
          and prop("LoadState", "viam-server.service") == "not-found",
          "A previous setup or customer configuration exists. Nothing was replaced.")


def preflight(expected):
    unclaimed()
    override = prop("DropInPaths")
    check(override in (LEGACY, STANDALONE))
    legacy = override == LEGACY
    arch = hardware(expected, legacy)
    unit = ("/etc/systemd/system/" if legacy else "/usr/local/lib/systemd/system/") + SERVICE
    check(prop("FragmentPath") == unit and prop("LoadState") == "loaded"
          and prop("ActiveState") == "inactive" and prop("NeedDaemonReload") == "no")
    cmd = AGENT + " --config " + CONFIG
    check([v.strip() for v in re.findall(r"argv\[\]=([^;]+)", prop("ExecStart"))] == [cmd])
    for directory in ("/etc", "/opt/viam", "/opt/viam/bin", CACHE, DROP):
        trusted(directory, True)
    check(list(local(DROP).iterdir()) == [local(override)])
    target = CACHE + ("viam-agent-v1.3.1-" if legacy else "viam-agent-factory-") + arch
    link = local(AGENT)
    check(link.is_symlink() and link.lstat().st_uid == 0 and os.readlink(link) == target)
    for name, pin in ((unit, unit), (override, override), (target, arch)):
        check(hashlib.sha256(trusted(name).read_bytes()).hexdigest() == PINS[pin])
    allowed = {local(target)}
    if legacy and os.path.lexists(local(CACHE + "part")):
        partials = trusted(CACHE + "part", True)
        check(not any(partials.iterdir()), "A Viam transfer is pending. Check the PC2 before setup.")
        allowed.add(partials)
    if legacy and os.path.lexists(local(CACHE + "version_cache.json")):
        # Stock installation creates local version metadata before any cloud claim.
        meta = trusted(CACHE + "version_cache.json")
        version = json.loads(meta.read_bytes(), object_pairs_hook=objects)
        check(set(version) <= {"viam_server", "viam_agent", "last_cleaned"}
              and not any(version["viam_server"].values()))
        allowed.add(meta)
    check(set(local(CACHE).iterdir()) == allowed, "Unexpected Viam cache. Review the previous setup.")


def claim(expected, stream):
    check(os.geteuid() == 0, "Run locally as administrator on your development computer.")
    preflight(expected)
    data = credentials(read_private(stream))
    # Recheck after any time spent pasting and never replace another claimant's file.
    fd = os.open(str(local("/etc")), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        preflight(expected)
        with tempfile.NamedTemporaryFile(dir=str(local("/etc"))) as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
            os.link(out.name, local(CONFIG))
        os.fsync(fd)
        try:
            check(trusted(CONFIG).stat().st_mode & 0o777 == 0o600)
            run("systemctl", "start", SERVICE)
            check(prop("ActiveState") == "active")
        except (Stop, OSError, subprocess.SubprocessError):
            raise Stop("Credentials saved. Service start unconfirmed. Preserve the file and check locally.") from None
    finally:
        os.close(fd)
    print("Viam agent is active. Check Live separately in your Viam account after the server download.")


if __name__ == "__main__":
    try:
        check(sys.flags.isolated and len(sys.argv) == 3 and sys.argv[1] == "--device-id"
              and re.fullmatch(r"[0-9a-fA-F]{12}", sys.argv[2]),
              "Run sudo /usr/bin/python3 -I claim_local.py --device-id YOUR_12_DIGIT_HEX_ID")
        os.umask(0o077)
        claim(sys.argv[2].lower(), sys.stdin.buffer)
    except Stop as exc:
        sys.exit(str(exc))
    except KeyboardInterrupt:
        sys.exit("Interrupted. Check local setup before retrying.")
    except Exception:
        sys.exit("Could not confirm local setup. Preserve any existing credentials and check the PC2.")
