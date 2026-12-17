"""Validate the published directory layout and run the portable app without site packages."""
import hashlib
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile
import zipfile

DIST = Path(__file__).resolve().parents[1] / "dist"
ONLINE = "RoboStore-Viam.pyz"
OFFLINE = "RoboStore-Viam-offline.pyz"
RECEIVERS = ("receive_g1.py", "receive_auto.py", "Receive.sh")


def checked(name):
    path = DIST / name
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if path.with_name(name + ".sha256").read_text().strip() != f"{digest}  {name}":
        raise SystemExit(f"Missing or invalid checksum for {name}")
    return path


def extract(name, dest, entry, scripts=()):
    with zipfile.ZipFile(checked(name)) as archive:
        names = archive.namelist()
        if archive.testzip() or len(names) != len(set(names)):
            raise SystemExit(f"Corrupt or duplicate entries in {name}")
        if scripts:
            files = (*scripts, "START-HERE.txt", "dist/" + OFFLINE, "dist/" + OFFLINE + ".sha256")
            if set(names) != {f"{Path(name).stem}/{item}" for item in files}:
                raise SystemExit(f"Unexpected USB kit layout in {name}")
        for item in names:
            path = PurePosixPath(item)
            if path.is_absolute() or ".." in path.parts or "\\" in item:
                raise SystemExit(f"Invalid path in {name}")
        archive.extractall(dest)
    candidates = list(dest.rglob(entry))
    if len(candidates) != 1:
        raise SystemExit(f"Expected exactly one {entry} in {name}")
    return candidates[0].parent


def compare(folder, names, scripts):
    for name in names:
        for suffix in ("", ".sha256"):
            filename = name + suffix
            if (folder / "dist" / filename).read_bytes() != (DIST / filename).read_bytes():
                raise SystemExit(f"Mismatch in embedded {filename}")
    for script in scripts:
        if (folder / script).read_bytes() != (DIST.parent / script).read_bytes():
            raise SystemExit(f"Stale setup helper {script}")


def main():
    checked(ONLINE)
    checked(OFFLINE)
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        kit = extract("RoboStore-Viam-Kit.zip", work / "portable", "app.py")
        compare(kit, (ONLINE, OFFLINE), RECEIVERS)
        for folder, scripts in (("G1-Setup", ("receive_g1.py",)), ("Robot-Setup", RECEIVERS)):
            usb = extract(folder + ".zip", work / folder, "receive_g1.py", scripts)
            compare(usb, (OFFLINE,), scripts)
            if not (usb / "START-HERE.txt").read_bytes().strip():
                raise SystemExit(f"Missing {folder} operator instructions")
            if "Receive.sh" in scripts:
                subprocess.run(["sh", "-n", usb / "Receive.sh"], check=True)
                subprocess.run([sys.executable, "-I", "-S", "-B", usb / "receive_auto.py", "--help"],
                               stdout=subprocess.DEVNULL, cwd=work, check=True, timeout=15)
        for path in ("app.py", "prepare_customer.py", "accounts.py", "intake_mcp.py", "station.py",
                     "web/index.html", "web/style.css", "web/app.js"):
            if (kit / path).read_bytes() != (DIST.parent / path).read_bytes():
                raise SystemExit(f"Stale portable app resource: {path}")
        # Ignore Python environment variables and installed pip packages. Use the kit alone.
        subprocess.run([sys.executable, "-I", "-S", "-B", kit / "prepare_customer.py", "--help"],
                       cwd=work, check=True, stdout=subprocess.DEVNULL, timeout=15)
        subprocess.run([sys.executable, "-E", "-S", "-B", kit / "app.py", "--self-test"],
                       cwd=work, check=True, timeout=60)
    print("Both payloads, checksums, portable app, G1 setup and universal robot setup verified.")


if __name__ == "__main__":
    main()
