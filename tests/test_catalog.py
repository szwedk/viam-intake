"""Synthetic header data only. No tools execute and no robot is contacted."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import catalog
import station


class TestCatalog(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "catalog"
        self.binary = self.folder / "viewer"
        self.manifest = self.folder / "viewer.json"
        self.arch = "aarch64"
        self.job = object()
        mock = patch.object(station, "send_tool", create=True, return_value="installed")
        self.send = mock.start()
        self.addCleanup(mock.stop)

    def create(self, machine=183, extra=b""):
        self.folder.mkdir(mode=0o700, exist_ok=True)
        self.data = b"\x7fELF\x02\x01\x01" + bytes(9) + bytes([2, 0, machine, 0]) + bytes(44) + extra
        self.binary.write_bytes(self.data)
        self.binary.chmod(0o700)
        self.digest = hashlib.sha256(self.data).hexdigest()
        self.record = dict(name="viewer", arch=self.arch, sha256=self.digest)
        self.manifest.write_text(json.dumps(self.record))
        self.manifest.chmod(0o600)

    def options(self):
        return catalog.available(self.root, self.arch)

    def reject(self, action):
        with self.assertRaisesRegex(station.Rejected, "unavailable"):
            catalog.install(self.root, self.job, self.arch, action)
        self.send.assert_not_called()

    def test_missing_empty_wrong_arch_and_large_catalog(self):
        self.assertEqual(self.options(), {})
        self.folder.mkdir(mode=0o700)
        self.assertEqual(self.options(), {})
        self.create()
        for arch in ("x86_64", "armv7", None):
            self.assertEqual(catalog.available(self.root, arch), {})
        with patch.object(catalog, "MAX_FILES", 1):
            self.assertEqual(self.options(), {})

    def test_install_returns_checked_action_and_no_overwrite(self):
        self.create()
        action, = self.options()
        self.assertEqual(self.options()[action], "Install viewer")
        self.assertTrue(action.startswith("tool-" + self.digest[:12]))
        self.send.assert_not_called()
        for status, label in (("installed", "Installed"), ("already-installed", "already installed")):
            self.send.return_value = status
            self.assertIn(label, catalog.install(self.root, self.job, self.arch, action))
            self.send.assert_called_with(self.job, self.data, "viewer", self.digest)
        self.send.side_effect = station.Rejected("internal detail")
        with self.assertRaises(station.Rejected) as caught:
            catalog.install(self.root, self.job, self.arch, action)
        self.assertEqual(str(caught.exception), catalog.FAILED)

    def test_refresh_required_on_any_change(self):
        self.create()
        action, = self.options()
        self.binary.write_bytes(self.data + b"change")
        self.assertEqual(self.options(), {})
        self.reject(action)
        self.create(extra=b"replacement")
        self.reject(action)
        new, = self.options()
        self.manifest.write_text(json.dumps(self.record) + "\n")
        self.reject(new)
        for invalid in ("../viewer", "tool-viewer", None):
            self.reject(invalid)

    def test_rejects_unsafe_inputs(self):
        self.create()
        for bad in (dict(name="../viewer"), dict(url="example"), dict(command="unused"),
                    dict(sha256=[]), dict(sha256="0" * 64)):
            self.manifest.write_text(json.dumps({**self.record, **bad}))
            self.assertEqual(self.options(), {})
        for raw in ("{", " " * 2049, '{"name":"viewer",' + json.dumps(self.record)[1:]):
            self.manifest.write_text(raw)
            self.assertEqual(self.options(), {})
        self.create(machine=62)
        self.assertEqual(self.options(), {})
        self.arch = "x86_64"
        self.create(machine=62)
        self.assertEqual(len(self.options()), 1)
        with patch.object(catalog, "MAX_BYTES", 63):
            self.assertEqual(self.options(), {})
        self.binary.write_bytes(bytes(64))
        self.manifest.write_text(json.dumps({**self.record, "sha256": hashlib.sha256(bytes(64)).hexdigest()}))
        self.assertEqual(self.options(), {})

    def test_private_ownership_permissions_and_links(self):
        self.create()
        action, = self.options()
        for path in (self.binary, self.manifest, self.folder, self.root):
            mode = path.stat().st_mode
            path.chmod(mode | 0o004)
            self.reject(action)
            path.chmod(mode)
        with patch.object(catalog.os, "getuid", return_value=os.getuid() + 1):
            self.reject(action)
        for path in (self.binary, self.manifest, self.folder):
            original = path.with_suffix(".orig")
            path.rename(original)
            path.symlink_to(original)
            self.reject(action)
            path.unlink()
            original.rename(path)
        os.link(self.binary, self.folder / "extra")
        self.reject(action)
