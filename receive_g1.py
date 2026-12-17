"""Local G1 EDU setup and shared, dependency-free model and PC2 checks."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

BUNDLE = "RoboStore-Viam-offline.pyz"
CARD = "/var/lib/robostore-viam/customer-card.html"
ORIN_NX = re.compile(r"\bOrin[ _-]+NX\b", re.I)
PC2_ADDRESS = "192.168.123.164"

# These are intake choices, not evidence of board access. The operator must
# independently approve each development host or separate companion computer.
_PRODUCTS = {
    "Unitree": ("G1 EDU", "G1-D", "G1", "G1-A", "G1-Comp", "G1-Boxing",
                "H2 Plus", "H2", "H2-A", "H2-D", "H2-X", "H1", "H1-2",
                "R1", "R1-A", "R1-A-D", "Go2", "Go2-W", "Go1", "As2", "As2-W",
                "A2", "A2-W", "A1", "B2", "B2-W", "B1", "AlienGo", "Z1"),
    "AgiBot": ("G2", "G1", "G1 Max", "X2", "X2 EDU", "X2 Ultra", "X1",
               "D1 Max", "D1 MaxPro", "D1 Pro", "D1 Edu", "D1 Ultra",
               "A2", "A2 Ultra", "A3", "A3 Ultra", "C5"),
}


def _profiles(brand, model):
    companion = brand.lower() + "-companion"
    if (model.startswith(("G1", "X2", "A3")) and model not in ("G1 EDU", "G1-D")
            or model in ("Z1", "X1", "C5")):
        return [companion]
    development = "h2-plus-pc2" if model == "H2 Plus" else brand.lower() + "-dev"
    return [development, companion]


MODEL_PRESETS = tuple(dict(brand=brand, model=model, profiles=_profiles(brand, model))
                      for brand, models in _PRODUCTS.items() for model in models)
_CANONICAL = {row["model"].lower().replace(" ", "").replace("-", ""): row["model"]
              for row in MODEL_PRESETS}
_CANONICAL["h2+"] = "H2 Plus"
_FAMILIES = {brand: {model.lower().split()[0].split("-")[0] for model in models}
             for brand, models in _PRODUCTS.items()}
_FAMILY = re.compile(r"(?:^|[^a-z0-9]|unitree|agibot)(" +
                     "|".join(sorted(set.union(*_FAMILIES.values()))) + r")(?!\d)", re.I)


def compact(label):
    return re.sub("[^a-z0-9+]", "", label.lower())


def canonical_model(model):
    """Normalize known labels for display. Check brand before dropping its prefix."""
    return _CANONICAL.get(re.sub("^(unitree|agibot)", "", compact(model)), model)


def check_brand(profile, label):
    """Reject contradictory evidence. A matching name alone never qualifies a PC."""
    brand = "AgiBot" if profile.startswith("agibot-") else "Unitree"
    name = compact(label)
    # Treat G-1 and X_2 as the same family as G1 and X2, but keep token
    # boundaries between models and numeric suffixes (e.g. PC1-02 vs PC10).
    normalized = re.sub(r"([a-z])[ ._-]+(?=\d)", r"\1", label.lower())
    families = set(_FAMILY.findall(normalized))
    if (any(other.lower() in name for other in _PRODUCTS if other != brand)
            or not families <= _FAMILIES[brand]):
        raise ValueError("Manufacturer or model conflicts with the selected profile.")
    if len(families) > 1:
        raise ValueError("Conflicting product families. Verify the model and computer.")
    if re.search(r"pc0*1(?!\d)", normalized) or re.search(r"motion|controller|mcu|mdu|sport", name):
        raise ValueError("Platform or motion computer excluded.")
    return next(iter(families), "")


def validate_profile(profile, model):
    """Validate requested role before any device is contacted. Never authorize by name."""
    if profile not in ("unitree-dev", "agibot-dev", "unitree-companion",
                       "agibot-companion", "h2-plus-pc2"):
        raise ValueError("An approved development PC or companion is required.")
    if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._+-]{0,39}", model):
        raise ValueError("Invalid model.")
    family = check_brand(profile, model)
    brand = "AgiBot" if profile.startswith("agibot-") else "Unitree"
    canonical = canonical_model(model)
    # A2 and G1 exist under both manufacturers. Only the exact variants
    # belonging to the selected manufacturer may use their listed routes.
    if canonical in _CANONICAL.values() and canonical not in _PRODUCTS[brand]:
        raise ValueError("Manufacturer or model conflicts with the selected profile.")
    if profile.endswith("-companion"):
        return
    if profile == "h2-plus-pc2":
        if canonical != "H2 Plus":
            raise ValueError("The H2 Plus PC2 profile requires model H2 Plus.")
        return
    if family == "g1" and canonical not in ("G1 EDU", "G1-D"):
        raise ValueError("Only a verified G1 EDU or G1-D PC2 supports onboard G1 intake.")
    if re.search(r"h2(?:plus|\+)", compact(model)):
        raise ValueError("Use the specific H2 Plus PC2 profile.")
    if canonical not in _PRODUCTS[brand] or profile not in _profiles(brand, canonical):
        raise ValueError("Use an approved separate companion for this model.")


def tree_value(field):
    for directory in ("/proc/device-tree", "/sys/firmware/devicetree/base"):
        try:
            return (Path(directory) / field).read_bytes().rstrip(b"\0\n\r").decode("ascii")
        except (OSError, UnicodeError):
            continue
    return ""


def device_identity(arch, hardware):
    """Cloned Jetson images may share /etc/machine-id. Never export the raw serial."""
    if arch == "aarch64" and hardware["pc2_ethernet"] and ORIN_NX.search(hardware["board_model"]):
        serial = tree_value("serial-number")
        if (not re.fullmatch(r"[A-Za-z0-9]{8,32}", serial) or not re.search(r"\d", serial)
                or len(set(serial.lower())) == 1):
            raise ValueError("Missing or invalid Jetson serial on Orin NX PC2. Verify this computer locally.")
        value, source = serial.encode("ascii"), "jetson-serial"
    else:
        value = Path("/etc/machine-id").read_bytes()
        if not re.fullmatch(rb"[0-9a-f]{32}", value.strip()):
            raise ValueError("Missing Linux machine identity")
        source = "machine-id"
    return dict(device_id=hashlib.sha256(value).hexdigest()[:12], identity_source=source)


def hardware_fields(ethernet, run):
    """Read local board and wired interface evidence. Never contact a network peer."""
    board = tree_value("model").strip()
    if not re.fullmatch(r"[ -~]{1,200}", board):
        board = ""
    pc2 = False
    if ORIN_NX.search(board):
        for iface in ethernet:
            try:
                addresses = run("nmcli", "-g", "IP4.ADDRESS", "device", "show", iface)
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
            if any(addr.split("/")[0] == PC2_ADDRESS for addr in addresses.splitlines()):
                pc2 = True
                break
    return {"board_model": board, "pc2_ethernet": pc2}


def eligible(info):
    return [w for w in info.get("wifi", []) if isinstance(w, dict)
            and w.get("ap") is True and w.get("state") in ("connected", "disconnected")
            and isinstance(w.get("interface"), str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,14}", w["interface"])]


def g1_d_host(host):
    return bool(re.search(r"g1[-_]?d(?=$|[-_0-9]|pc[-_]?2)", host.split(".")[0], re.I))


def validate_g1(info: dict, model="G1 EDU", *, hardware_only=False):
    """Require a supported Jetson PC2. Physical SKU verification is separate."""
    host = info.get("hostname")
    if (not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,253}", host)
            or re.search(r"pc[-_]?1|mcu|mdu|motion|controller|sport|h[12]|go2|g2|agibot|b2|r1",
                         host.split(".")[0], re.I)):
        raise ValueError("Platform, motion or unrecognized computer. Verify the G1 EDU or G1-D PC2.")
    if model not in ("G1 EDU", "G1-D"):
        raise ValueError("Select a verified G1 EDU or G1-D development PC2.")
    if model == "G1-D":
        if re.search(r"g1[-_]?edu", host.split(".")[0], re.I):
            raise ValueError("G1 EDU computer name conflicts with G1-D selection.")
        if info.get("identity_source") != "jetson-serial":
            raise ValueError("G1-D requires a verified Jetson hardware identity.")
    elif g1_d_host(host):
        raise ValueError("G1-D computer detected. Use the G1-D workflow after checking the label.")
    board = info.get("board_model")
    if info.get("arch") != "aarch64" or not isinstance(board, str) or not ORIN_NX.search(board):
        raise ValueError("This workflow requires a verified ARM64 Jetson Orin NX board.")
    if info.get("pc2_ethernet") is not True:
        raise ValueError("Expected G1 PC2 wired address absent. Verify the board without changing its network.")
    if hardware_only:
        return
    if not isinstance(info.get("wifi"), list) or not eligible(info):
        raise ValueError("No available hotspot-capable Wi-Fi radio on this PC2.")
    version = re.match(r"^(\d+)\.(\d+)", str(info.get("nm_version", "")))
    if not version or tuple(map(int, version.groups())) < (1, 30):
        raise ValueError("This setup requires NetworkManager 1.30 or newer.")


def verified_copy(folder, work):
    """Check the transfer and keep one private snapshot for both privileged invocations."""
    source = folder / "dist" / BUNDLE
    checksum = source.with_suffix(".pyz.sha256")
    if (source.is_symlink() or checksum.is_symlink() or not source.is_file() or not checksum.is_file()
            or source.stat().st_size > 64 * 1024**2 or checksum.stat().st_size > 1024):
        raise ValueError("Use the complete extracted offline release, including dist and its checksum.")
    data = source.read_bytes()
    if checksum.read_text(encoding="ascii").split() != [hashlib.sha256(data).hexdigest(), BUNDLE]:
        raise ValueError("Offline bundle checksum mismatch. Replace the kit from the trusted release.")
    snapshot = work / BUNDLE
    with snapshot.open("xb") as out:
        out.write(data)
    with zipfile.ZipFile(snapshot) as z:
        names = z.namelist()
        if "receive_g1.py" not in names or "release.py" not in names:
            raise ValueError("Use a release with G1 EDU support.")
        version = re.search(rb"(?m)^VERSION = ['\"]([0-9.]+)['\"]$", z.read("release.py"))
        if not version or ("viam-agent-v" + version[1].decode() + "-aarch64") not in names:
            raise ValueError("The embedded ARM64 agent is missing. Use the offline release.")
    return snapshot


def invoke(bundle, *args):
    proc = subprocess.run([sys.executable, "-I", str(bundle), *args], stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=300)
    if proc.returncode:
        # Only show expected local check failures. Never dump full command output or credentials.
        message = proc.stderr.decode("utf-8", "replace").strip()
        if re.fullmatch(r"Intake stopped: [ -~]{1,200}", message):
            raise ValueError(message)
        raise ValueError("Installer check failed. Verify the release and local system requirements.")
    try:
        info = json.loads(proc.stdout)
    except ValueError:
        raise ValueError("Unexpected local installer response.") from None
    if not isinstance(info, dict) or "card_html" in info:
        raise ValueError("Invalid local installer report.")
    return info


def receive(bundle):
    info = invoke(bundle, "probe")
    validate_g1(info)
    if info.get("has_viam") is not False:
        raise ValueError("Existing Viam files detected. Check the prior receipt and preserve any customer claim.")
    device = info.get("device_id")
    if not isinstance(device, str) or not re.fullmatch(r"[0-9a-f]{12}", device):
        raise ValueError("Cannot verify the computer ID.")
    print(f"Verified Orin NX and local PC2 network checks on {info['hostname']}  ·  ID {device}")
    radios = eligible(info)
    if len(radios) == 1:
        radio = radios[0]
    else:
        for index, radio in enumerate(radios, 1):
            print(f"{index}. {radio['interface']} ({radio['state']})")
        number = input("Select the approved setup adapter by number, or Return to cancel  ").strip()
        if number not in map(str, range(1, len(radios) + 1)):
            raise EOFError
        radio = radios[int(number) - 1]
    print(f"Setup Wi-Fi   {radio['interface']} ({radio['state']})")
    if radio["state"] == "disconnected":
        print("No active factory Wi-Fi profile. Setup can start on the next boot.")
    print("Check the physical label and receiving record. Only G1 EDU development PC2 is eligible.")
    serial = input("Scan or enter the chassis serial, or Return to cancel  ").strip()
    if not serial:
        raise EOFError
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}", serial):
        raise ValueError("Invalid serial. Check the physical label.")
    print(f"G1 EDU  ·  {serial}  ·  PC2  ·  {radio['interface']}")
    if input("Type APPROVE to confirm this EDU board, radio and serial for installation  ").strip() != "APPROVE":
        raise EOFError
    result = invoke(bundle, "install", "--profile", "unitree-dev", "--model", "G1 EDU",
                    "--serial", serial, "--interface", radio["interface"], "--device-id", device)
    if result.get("status") not in ("staged", "already-staged") or result.get("card_path") != CARD:
        raise ValueError("Check the local receipt. Staging could not be confirmed.")
    print(f"G1 EDU {serial} staged. The installation did not start the agent or reboot the robot.")
    print(f"Print the private card using the approved receiving process. Location: {CARD}")


def main():
    if len(sys.argv) != 1:
        sys.exit("This interactive helper accepts no options. For G1-D use bash Receive.sh --g1-d.")
    if sys.platform != "linux" or os.geteuid() != 0 or sys.version_info < (3, 10):
        sys.exit("Run sudo /usr/bin/python3 -I receive_g1.py on the G1 EDU PC2 with Python 3.10+.")
    if not sys.stdin.isatty() or not sys.flags.isolated:
        sys.exit("Use an interactive authorized console with /usr/bin/python3 -I.")
    os.umask(0o077)
    os.environ.update(LC_ALL="C", PATH="/usr/sbin:/usr/bin:/sbin:/bin", SYSTEMD_PAGER="cat")
    try:
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="g1-intake-") as tmp:
            receive(verified_copy(Path(__file__).resolve().parent, Path(tmp)))
    except EOFError:
        sys.exit("Cancelled before installation.")
    except KeyboardInterrupt:
        sys.exit("Interrupted. Check for a staging receipt before retrying.")
    except ValueError as exc:
        sys.exit(str(exc))
    except (OSError, subprocess.SubprocessError, zipfile.BadZipFile):
        sys.exit("Check the trusted kit, available storage and local setup status before retrying.")


if __name__ == "__main__":
    main()
