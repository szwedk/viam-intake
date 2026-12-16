"""Pause the stock v1.3.1 agent loop on an unclaimed legacy G1-D PC2.

To reverse this guard, remove only 40-robostore-wait.conf and run systemctl
daemon-reload. Keep the service stopped until the software is compatible.
"""
import argparse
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


ROOT = Path("/")
NAME = "viam-agent.service"
UNIT = "/etc/systemd/system/" + NAME
WAIT = UNIT + ".d/40-robostore-wait.conf"
AGENT = "/opt/viam/bin/viam-agent"
TARGET = "/opt/viam/cache/viam-agent-v1.3.1-aarch64"
AGENT_SHA = "607e8ed29928946ea4672a477f76250326e835b2ae263576df50c2e8c0b40306"
UNIT_SHA = "a5957257cf645603c82eb5b2f133ec27f7415b3063f5c6df03a88cf478fac56f"
COMMAND = AGENT + " --config /etc/viam.json"
STOCK = COMMAND + " --enable-syscfg --enable-networking"
GUARD = ("[Unit]\nConditionFileNotEmpty=/etc/viam.json\n\n"
         "[Service]\nExecStart=\nExecStart=" + COMMAND + "\n").encode()
CONFLICTS = (
    "/etc/viam.json", "/etc/viam.json.old", "/etc/viam-defaults.json",
    "/etc/viam-provisioning.json", "/etc/viam-agent.json", "/root/.viam/cached_cloud_config",
    "/opt/viam/bin/viam-server", "/usr/local/bin/viam-server", "/usr/bin/viam-server",
    "/etc/NetworkManager/dnsmasq-shared.d/80-viam.conf", "/etc/NetworkManager/conf.d/80-viam.conf",
    "/var/lib/robostore-viam",
)


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def local(path):
    return ROOT / path.lstrip("/")


def run(*args):
    p = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, timeout=60, text=True,
                       env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "SYSTEMD_PAGER": "cat"})
    check(p.returncode == 0, "Local system check or service operation failed.")
    return p.stdout.strip()


def prop(key):
    return run("systemctl", "show", NAME, "--property=" + key, "--value")


def tree(field):
    for base in ("/proc/device-tree/", "/sys/firmware/devicetree/base/"):
        try:
            return local(base + field).read_bytes().rstrip(b"\0\n\r")
        except FileNotFoundError:
            pass
    return b""


def hardware(device_id):
    check(platform.system() == "Linux" and platform.machine() == "aarch64"
          and re.search(rb"\bOrin[ _-]+NX\b", tree("model"), re.I)
          and not re.search(r"pc[-_]?1|mcu|mdu|motion|controller|sport|g1[-_]?edu|h[12]",
                            platform.node().split(".")[0], re.I), "Expected the G1-D Orin NX PC2.")
    serial = tree("serial-number")
    check(re.fullmatch(rb"[A-Za-z0-9]{8,32}", serial) and re.search(rb"\d", serial)
          and len(set(serial.lower())) > 1 and hashlib.sha256(serial).hexdigest()[:12] == device_id,
          "Jetson computer identity mismatch.")
    check(run("nmcli", "-g", "GENERAL.TYPE", "device", "show", "eth0") == "ethernet"
          and any(ip.split("/")[0] == "192.168.123.164" for ip in
                  run("nmcli", "-g", "IP4.ADDRESS", "device", "show", "eth0").splitlines()),
          "Expected the PC2 wired address on eth0.")
    version = re.match(r"^(\d+)\.(\d+)(?:\.|$)", run("nmcli", "-g", "VERSION", "general"))
    check(version and tuple(map(int, version.groups())) < (1, 30), "Legacy NetworkManager required.")


def trusted(path, directory=False):
    info = path.lstat()
    check(info.st_uid == os.geteuid() and not info.st_mode & 0o022 and
          (stat.S_ISDIR(info.st_mode) if directory else
           stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 64 * 1024**2),
          "Unexpected file ownership, permissions or link.")


def unclaimed():
    check(not any(os.path.lexists(local(p)) for p in CONFLICTS)
          and not list(local("/etc").glob("viam*.json*"))
          and run("systemctl", "show", "viam-server.service", "--property=LoadState", "--value") == "not-found",
          "Existing Viam configuration or provisioning state. Review locally.")


def inspect():
    unclaimed()
    unit, dest, link = local(UNIT), local(WAIT), local(AGENT)
    trusted(unit.parent, True)
    trusted(unit)
    trusted(local(TARGET))
    check(link.is_symlink() and link.lstat().st_uid == os.geteuid() and os.readlink(link) == TARGET
          and hashlib.sha256(local(TARGET).read_bytes()).hexdigest() == AGENT_SHA
          and hashlib.sha256(unit.read_bytes()).hexdigest() == UNIT_SHA
          and prop("FragmentPath") == UNIT and prop("LoadState") == "loaded",
          "Expected the original v1.3.1 agent and systemd unit.")
    installed = os.path.lexists(dest.parent)
    if installed:
        trusted(dest.parent, True)
        check(list(dest.parent.iterdir()) == [dest], "Unexpected local service overrides.")
        trusted(dest)
        check(dest.read_bytes() == GUARD, "Existing service override differs.")
    drops = prop("DropInPaths")
    check(drops == "" or (installed and drops == WAIT), "Unexpected effective service overrides.")
    commands = re.findall(r"argv\[\]=([^;]+)", prop("ExecStart"))
    check([c.strip() for c in commands] == [COMMAND if drops else STOCK],
          "Unexpected effective service command.")
    return installed, bool(drops)


def publish():
    dest = local(WAIT)
    dest.parent.mkdir(mode=0o755)
    try:
        with tempfile.NamedTemporaryFile(dir=str(dest.parent)) as temp:
            temp.write(GUARD)
            temp.flush()
            os.fchmod(temp.fileno(), 0o644)
            os.fsync(temp.fileno())
            os.link(temp.name, dest)
    except BaseException:
        if not any(dest.parent.iterdir()):
            dest.parent.rmdir()
        raise


def guard(device_id):
    check(os.geteuid() == 0, "Run on the authorized PC2 as root.")
    hardware(device_id)
    lock = os.open(str(local(UNIT).parent), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        installed, loaded = inspect()
        if loaded and prop("ActiveState") == "inactive":
            return "already-guarded"
        if not installed:
            publish()
        unclaimed()
        run("systemctl", "stop", NAME)
        run("systemctl", "daemon-reload")
        check(inspect() == (True, True) and prop("ActiveState") == "inactive",
              "Guard written. Check systemd before retrying.")
        return "guarded"
    finally:
        os.close(lock)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--guard", action="store_true", required=True)
    parser.add_argument("--device-id", required=True)
    args = parser.parse_args()
    try:
        check(sys.flags.isolated, "Run with /usr/bin/python3 -I.")
        print(json.dumps({"status": guard(args.device_id)}))
    except ValueError as exc:
        sys.exit("Guard stopped. " + str(exc))
    except (OSError, subprocess.SubprocessError):
        sys.exit("Guard stopped. Inspect the local service and permissions before retrying.")
