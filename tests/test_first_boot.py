import contextlib
import hashlib
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

import first_boot as fb


class FirstBootTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / 'image'
        (self.root / 'etc/systemd/system').mkdir(parents=True)
        (self.root / 'etc/os-release').write_text('ID=ubuntu')
        (self.base / 'dist').mkdir()
        self.kit = self.base / 'dist' / fb.BUNDLE
        with zipfile.ZipFile(self.kit, 'w') as z:
            for arch in ('x86_64', 'aarch64'):
                z.writestr('viam-agent-test-' + arch, b'test')
        self.kit.with_suffix('.pyz.sha256').write_text(hashlib.sha256(self.kit.read_bytes()).hexdigest())
        here = patch.object(fb, 'HERE', self.base)
        here.start()
        self.addCleanup(here.stop)
        self.cfg = fb.config('h2-plus-pc2', 'H2 Plus', 'auto')

    def test_seed_only_arms_offline_unit_without_per_device_data(self):
        with contextlib.redirect_stdout(io.StringIO()):
            fb.seed(self.root, self.cfg)
        path = self.root / 'etc/systemd/system/multi-user.target.wants' / fb.NAME
        self.assertEqual(path.read_bytes(), fb.UNIT)
        app = self.root / 'usr/local/lib/robostore-receive'
        self.assertEqual((app / fb.BUNDLE).read_bytes(), self.kit.read_bytes())
        self.assertNotIn('password', (app / 'profile.json').read_text())
        self.assertFalse((self.root / 'etc/viam.json').exists())
        with self.assertRaises(ValueError):
            fb.seed(self.root, self.cfg)

    def test_refuses_running_system_claims_and_escaped_mounts(self):
        with self.assertRaises(ValueError):
            fb.seed(Path('/'), self.cfg)
        (self.root / 'etc/viam.json').touch()
        with self.assertRaises(ValueError):
            fb.seed(self.root, self.cfg)
        (self.root / 'etc/viam.json').unlink()
        (self.root / 'usr').symlink_to(self.base)
        with self.assertRaises(ValueError):
            fb.seed(self.root, self.cfg)

    def test_no_automatic_selection_of_ambiguous_boards_or_radios(self):
        with self.assertRaises(ValueError):
            fb.config('agibot-dev', 'X2 Ultra', 'auto')
        radio = dict(interface='wlan0', ap=True, state='disconnected')
        info = dict(device_id='123456abcdef', wifi=[radio], has_viam=False)
        args = fb.arguments(self.cfg, info)
        self.assertIn('ID-123456ABCDEF', args)
        self.assertIn('wlan0', args)
        for bad in (dict(has_viam=True), dict(wifi=[]), dict(wifi=[radio, radio])):
            with self.assertRaises(ValueError):
                fb.arguments(self.cfg, {**info, **bad})

    def test_g1_image_only_accepts_the_edu_pc2_role(self):
        for model in ('G1', 'H2 Plus', 'G1 Pro'):
            with self.assertRaises(ValueError):
                fb.config('unitree-dev', model, 'auto')
        cfg = fb.config('unitree-dev', 'G1 EDU', 'auto')
        info = dict(device_id='123456abcdef', has_viam=False, arch='aarch64',
                    pc2_ethernet=True, wifi=[dict(interface='wlan0', ap=True, state='connected')])
        args = fb.arguments(cfg, info)
        self.assertEqual(args[args.index('--model') + 1], 'G1 EDU')
        for bad in (dict(arch='x86_64'), dict(pc2_ethernet=False)):
            with self.assertRaises(ValueError):
                fb.arguments(cfg, {**info, **bad})

    def test_digest_checked_before_image_writes(self):
        self.kit.write_bytes(b'tampered')
        with self.assertRaises(ValueError):
            fb.seed(self.root, self.cfg)
        self.assertFalse((self.root / 'usr').exists())
