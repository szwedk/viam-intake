"""Build credential-free station and USB releases from explicit file lists."""
import hashlib
from pathlib import Path
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

import app

ROOT = Path(__file__).resolve().parent
DIST = ROOT / 'dist'
FILES = (
    'README.md', 'STATION.md', 'VALIDATION.md', 'G1.md', 'MCP.md', 'HANDOFF.md',
    'station.py', 'mac_station.py', 'app.py', 'prepare_customer.py', 'accounts.py', 'intake_mcp.py',
    'devices.py', 'catalog.py', 'CATALOG.md', 'legacy_pc2.py', 'deliverables.py', 'claim_local.py',
    'Receive Robot.command', 'Receive on PC2.sh', 'first_boot.py',
    'Receive.sh', 'receive_auto.py', 'receive_g1.py',
    'web/index.html', 'web/app.js', 'web/style.css', 'web/favicon.svg',
    'web/g1.jpg', 'web/robostore-logo-black.png', 'web/OFL.txt',
    'web/poppins-bold.woff2', 'web/poppins-regular.woff2',
    'dist/RoboStore-Viam.pyz', 'dist/RoboStore-Viam.pyz.sha256',
    'dist/RoboStore-Viam-offline.pyz', 'dist/RoboStore-Viam-offline.pyz.sha256',
)


def publish(source):
    with ZipFile(source) as bundle:
        if bundle.testzip() or not all(entry.file_size for entry in bundle.infolist()):
            raise ValueError('Damaged kit. Rebuild from a complete checkout.')
    out = DIST / source.name
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    source.replace(out)
    out.with_suffix('.zip.sha256').write_text(f'{digest}  {out.name}\n')
    print(digest, out.name)


def package():
    app.checked(app.ONLINE)
    offline = app.checked(app.OFFLINE)
    with tempfile.TemporaryDirectory(dir=DIST) as temp:
        portable = Path(temp) / 'RoboStore-Viam-Kit.zip'
        usb = Path(temp) / 'G1-Setup.zip'
        robot = Path(temp) / 'Robot-Setup.zip'
        usb.write_bytes(app.usb_kit(offline))
        robot.write_bytes(app.auto_kit(offline))
        with ZipFile(portable, 'x', compression=ZIP_DEFLATED, compresslevel=5) as kit:
            for name in FILES:
                p = ROOT / name
                if p.resolve() != p or not p.is_file() or not p.stat().st_size:
                    raise ValueError('Missing or invalid file ' + name)
                kit.write(p, 'RoboStore Viam Intake/' + name)
        publish(portable)
        publish(usb)
        publish(robot)


if __name__ == '__main__':
    package()
