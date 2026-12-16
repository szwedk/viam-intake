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


def checked(name):
    path = DIST / name
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if path.with_name(name + ".sha256").read_text().strip() != f"{digest}  {name}":
        raise SystemExit(f"Missing or invalid checksum for {name}")
    return path


def extract(name, dest, entry):
    with zipfile.ZipFile(checked(name)) as archive:
        names = archive.namelist()
        if archive.testzip() or len(names) != len(set(names)):
            raise SystemExit(f"Corrupt or duplicate entries in {name}")
        for item in names:
            path = PurePosixPath(item)
            if path.is_absolute() or ".." in path.parts or "\\" in item:
                raise SystemExit(f"Invalid path in {name}")
        archive.extractall(dest)
    candidates = list(dest.rglob(entry))
    if len(candidates) != 1:
        raise SystemExit(f"Expected exactly one {entry} in {name}")
    return candidates[0].parent


def compare(folder, names):
    for name in names:
        for suffix in ("", ".sha256"):
            filename = name + suffix
            if (folder / "dist" / filename).read_bytes() != (DIST / filename).read_bytes():
                raise SystemExit(f"Mismatch in embedded {filename}")
    if (folder / "receive_g1.py").read_bytes() != (DIST.parent / "receive_g1.py").read_bytes():
        raise SystemExit("Stale G1 setup helper")


def main():
    checked(ONLINE)
    checked(OFFLINE)
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        kit = extract("RoboStore-Viam-Kit.zip", work / "portable", "app.py")
        usb = extract("G1-Setup.zip", work / "usb", "receive_g1.py")
        compare(kit, (ONLINE, OFFLINE))
        compare(usb, (OFFLINE,))
        for path in ("app.py", "accounts.py", "intake_mcp.py", "station.py",
                     "web/index.html", "web/style.css", "web/app.js"):
            if (kit / path).read_bytes() != (DIST.parent / path).read_bytes():
                raise SystemExit(f"Stale portable app resource: {path}")
        if not (usb / "START-HERE.txt").read_bytes():
            raise SystemExit("Missing G1 operator instructions")
        # Ignore Python environment variables and installed pip packages. Use the kit alone.
        subprocess.run([sys.executable, "-E", "-S", "-B", kit / "app.py", "--self-test"],
                       cwd=work, check=True, timeout=60)
    print("Both payloads, checksums, extracted portable app and G1 USB files verified.")


if __name__ == "__main__":
    main()
