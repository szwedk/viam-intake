#!/bin/sh
""":"
# Finder's Terminal session may not have Homebrew in PATH.
for py in /opt/homebrew/bin/python3 /usr/local/bin/python3 "$(command -v python3)"; do
    if [ -x "$py" ] && "$py" -I -c 'import sys; sys.exit(sys.version_info < (3,10))'; then
        exec "$py" -I "$0" "$@"
    fi
done
echo 'Install Python 3.10 or later, then reopen Receive Robot.command.'
exit 1
":"""
"""Guided enrollment for the private RoboStore intake queue."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import station

ROLES = {
    "h2-plus-pc2": "Unitree H2 Plus — Intel i7 PC2 development computer",
    "unitree-dev": "Another Unitree — approved development computer",
    "agibot-dev": "AgiBot — approved development computer",
    "unitree-companion": "Unitree — separate Linux companion",
    "agibot-companion": "AgiBot — separate Linux companion",
}


def ask(prompt):
    answer = input(prompt + "  ").strip()
    if not answer:
        raise EOFError
    return answer


def choose(title, options):
    print("\n" + title)
    for number, label in enumerate(options, start=1):
        print(f"  {number}. {label}")
    while True:
        value = ask("Enter a number")
        if value in map(str, range(1, len(options) + 1)):
            return int(value) - 1
        print("Choose a listed number or press Return to cancel.")


def local_file(prompt):
    raw = ask(prompt)
    path = Path(raw).expanduser()
    # Terminal escapes spaces when the user drags a file from Finder.
    if not path.is_file():
        parts = shlex.split(raw)
        if len(parts) == 1:
            path = Path(parts[0]).expanduser()
    if not path.is_file() or path.is_symlink():
        raise station.Rejected("Choose an existing regular file on this Mac.")
    return path.absolute()


def target():
    print("\nUse the authorized SSH address. Drag each key file from Finder when asked.")
    print("Enter file paths only. Never paste a password or private key.")
    host = ask("Computer address")
    user = ask("SSH username")
    identity = local_file("Station SSH identity file")
    public = local_file("Robot’s verified public host key file (.pub)")
    if public.stat().st_size > 8192:
        raise station.Rejected("Expected a single Ed25519 public key file.")
    job = station.validate(dict(host=host, user=user, identity=str(identity),
                                host_key=public.read_text(encoding="utf-8")), probe=True)
    blob = base64.b64decode(job["host_key"].split()[1])
    fingerprint = base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
    print(f"Host key for {host}    SHA256:{fingerprint}")
    if ask("Does this match the local console or trusted factory record? [y/N]").lower() not in ("yes", "y"):
        raise EOFError
    return job


def inspect(info):
    if not isinstance(info, dict) or "card_html" in info or info.get("has_viam") is not False:
        raise station.Rejected("Cannot confirm a fresh computer. Check for existing Viam setup.")
    # Reject terminal controls and unstructured responses. Display only inventory fields.
    for name in ("hostname", "cpu", "arch", "device_id", "nm_version"):
        if not isinstance(info.get(name), str) or not re.fullmatch(r"[ -~]{1,200}", info[name]):
            raise station.Rejected("Incomplete or invalid computer details.")
    if (not re.fullmatch(r"[a-f0-9]{12}", info["device_id"])
            or not isinstance(info.get("wifi"), list)):
        raise station.Rejected("Invalid computer ID or missing Wi-Fi details.")
    print(f"\n{info['hostname']}   ·   {info['arch']}   ·   ID {info['device_id']}")
    print(f"{info['cpu']}   ·   NetworkManager {info['nm_version']}")
    options = []
    for radio in info["wifi"]:
        if (not isinstance(radio, dict) or not isinstance(radio.get("interface"), str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,14}", radio["interface"])):
            raise station.Rejected("Invalid adapter details.")
        if radio.get("ap") is True and radio.get("state") in ("connected", "disconnected"):
            options.append(radio)
    if not options:
        raise station.Rejected("No available Wi-Fi adapter supports a hotspot on this computer.")
    index = 0 if len(options) == 1 else choose(
        "Select the approved hotspot adapter", [f"{w['interface']} ({w['state']})" for w in options])
    selected = options[index]
    print(f"Hotspot adapter    {selected['interface']} ({selected['state']})")
    return selected["interface"]


def check_profile(job, info):
    # Use the exact model and controller checks from the trusted installer.
    sys.path.insert(0, str(station.DEFAULT_BUNDLE))
    try:
        from intake import validate
        validate(job, info)
    except ValueError as exc:
        raise station.Rejected(str(exc)) from None
    finally:
        sys.path.pop(0)


def enroll():
    print("RoboStore   /   Receive a robot")
    print("Match the serial and board to the receiving record. Never use a motion controller.")
    print("Press Return at a blank prompt to cancel. The first step only checks the computer.")
    job = target()
    print("Checking the pinned computer…", flush=True)
    info = station.run_remote(job, station.load_bundle(station.DEFAULT_BUNDLE), probe=True)
    interface = inspect(info)
    index = choose("Which board did you verify against the receiving record?", list(ROLES.values()))
    profile = list(ROLES)[index]
    model = "H2 Plus" if profile == "h2-plus-pc2" else ask("Robot model on the label")
    serial = ask("Robot serial on the physical label")
    job.update(profile=profile, model=model, serial=serial, interface=interface,
               device_id=info["device_id"])
    station.validate(job)
    check_profile(job, info)
    root = station.DEFAULT_ROOT
    name = serial + ".json"
    if any(os.path.lexists(p) for p in (root / "done" / name, root / "inbox" / name,
                                        root / "cards" / (serial + ".html"))):
        raise station.Rejected("This serial is already queued or staged. Check existing records.")
    print(f"\n{model}   ·   Serial {serial}\n{ROLES[profile]}")
    print(f"{job['host']}   ·   ID {job['device_id']}   ·   {interface}")
    print("Approval lets the receiving station install Viam for customer setup on a later boot.")
    if ask("Type APPROVE to confirm the board, model and serial") != "APPROVE":
        raise EOFError
    station.init(root)
    station.publish(root / "inbox" / name, json.dumps(job, indent=2) + "\n")
    print(f"\nQueued {serial}. The station checks every 30 seconds while running.")
    print(f"After staging, print the private card from {root / 'cards' / (serial + '.html')}.")
    print("In Finder press Shift-Command-G to open that path. Check the held folder for issues.")


def main():
    try:
        enroll()
        return 0
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled.")
        return 130
    except station.Offline:
        print("Computer offline. Verify its address and connection, then reopen this tool.")
    except station.Rejected as exc:
        print("Stopped.", exc)
    except (OSError, RuntimeError, ValueError, ImportError, KeyError, TypeError):
        print("Stopped. Check the installer bundle, key files and private queue permissions.")
    return 1


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main())
