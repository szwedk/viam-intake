"""Build a small online installer or a self-contained, offline factory kit."""
import argparse
import importlib.metadata
import io
from pathlib import Path
import tarfile
import subprocess
import sys
import zipfile

import segno
from release import VERSION, SHA, SOURCE_SHA, SOURCE_URL, fetch, checked, binary, digest

ROOT = Path(__file__).resolve().parent


def build(offline=False, cache=None):
    if segno.__version__ != '1.6.6':
        raise ValueError('Install the pinned requirements.txt first')
    out = ROOT / 'dist' / ('RoboStore-Viam-offline.pyz' if offline else 'RoboStore-Viam.pyz')
    out.parent.mkdir(exist_ok=True)
    source = (checked((cache / 'source.tar.gz').read_bytes(), SOURCE_SHA)
              if cache else fetch(SOURCE_URL, SOURCE_SHA))
    with tarfile.open(fileobj=io.BytesIO(source)) as archive:
        license_text = archive.extractfile(f'agent-{VERSION}/LICENSE').read()
    with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr('__main__.py', 'from intake import main\nmain()\n')
        for name in ('intake.py', 'customer.py', 'card.py', 'release.py', 'guard.py', 'receive_g1.py', 'claim_local.py'):
            z.write(ROOT / name, name)
        for path in sorted(Path(segno.__file__).parent.glob('*.py')):
            z.write(path, 'segno/' + path.name)
        dist = importlib.metadata.distribution('segno')
        lic = next(f for f in dist.files if str(f).endswith('/licenses/LICENSE'))
        z.write(dist.locate_file(lic), 'segno/LICENSE')
        z.writestr('viam-agent.LICENSE', license_text)
        z.writestr('viam-agent-source.tar.gz', source)
        if offline:
            for arch in SHA:
                data = checked((cache / arch).read_bytes(), SHA[arch]) if cache else binary(arch)
                z.writestr(f'viam-agent-v{VERSION}-{arch}', data)
    with zipfile.ZipFile(out) as z:
        if z.testzip() or any(not x.file_size for x in z.infolist()):
            raise ValueError('Incomplete package. Build outside cloud-synced site-packages.')
    subprocess.run([sys.executable, '-I', str(out), '--help'], stdout=subprocess.DEVNULL, check=True)
    sha = digest(out.read_bytes())
    out.with_suffix('.pyz.sha256').write_text(f'{sha}  {out.name}\n')
    print(sha, out)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--cache', type=Path, help='Pre-fetched x86_64, aarch64, source.tar.gz')
    args = parser.parse_args()
    build(args.offline, args.cache)
