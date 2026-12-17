# PyInstaller spec. Use the console bootloader inside an app bundle so the same
# executable supports Finder launches and the MCP client's stdin/stdout pipes.
import os
from pathlib import Path
from importlib.metadata import distribution
import sysconfig
import sys

root = Path(SPECPATH).parent
art = Path(os.environ['INTAKE_ARTWORK'])
name = 'RoboStore Intake'
archives = ['RoboStore-Viam.pyz', 'RoboStore-Viam-offline.pyz']
resources = [(str(root / script), '.') for script in ('receive_g1.py', 'receive_auto.py', 'Receive.sh')]
for archive in archives:
    for suffix in ('', '.sha256'):
        resources.append((str(root / 'dist' / (archive + suffix)), 'dist'))
for path in sorted((root / 'web').rglob('*')):
    if any(p.startswith('.') for p in path.relative_to(root).parts):
        continue
    if path.is_symlink():
        raise ValueError(f'Unexpected symlink in web resources: {path.name}')
    if path.is_file():
        if path.name != 'OFL.txt' and path.suffix.lower() not in {'.html', '.css', '.js', '.svg', '.ico', '.png', '.webp', '.woff2', '.jpg'}:
            raise ValueError(f'Check unexpected web asset before distribution: {path.name}')
        resources.append((str(path), str(path.parent.relative_to(root))))
for package in ('segno', 'pyinstaller'):
    dist = distribution(package)
    license_file = next(file for file in dist.files if '/licenses/' in str(file))
    resources.append((str(dist.locate_file(license_file)), 'licenses/' + package))
python_license = Path(sysconfig.get_path('stdlib')) / 'LICENSE.txt'
if not python_license.is_file():
    python_license = Path(sys.base_prefix) / 'LICENSE.txt'
if not python_license.is_file():
    raise ValueError('Build with a Python distribution that includes LICENSE.txt.')
resources.append((str(python_license), 'licenses/python'))

analysis = Analysis(
    [str(root / 'app.py')], pathex=[str(root)], datas=resources,
    hiddenimports=['station', 'accounts', 'customer', 'intake', 'card', 'guard', 'release', 'receive_g1', 'intake_mcp',
                   'segno', 'segno.helpers'],
    excludes=['tkinter', 'pytest', 'unittest.test'],
)
pyz = PYZ(analysis.pure)
exe = EXE(pyz, analysis.scripts, [], exclude_binaries=True,
          name=name, console=True, upx=False, target_arch=os.environ['INTAKE_ARCH'])
folder = COLLECT(exe, analysis.binaries, analysis.datas, name=name, upx=False)
app = BUNDLE(
    folder, name=name + '.app', icon=str(art / 'Intake.icns'),
    bundle_identifier='com.robostore.intake', version=os.environ.get('INTAKE_VERSION', '1.5.0'),
    info_plist={
        'CFBundleVersion': os.environ.get('INTAKE_BUILD', '1'),
        'LSBackgroundOnly': False, 'LSUIElement': True, 'NSHighResolutionCapable': True,
        'NSLocalNetworkUsageDescription': 'Connect to the approved robot computer for Viam installation.',
        'LSApplicationCategoryType': 'public.app-category.utilities',
    },
)
