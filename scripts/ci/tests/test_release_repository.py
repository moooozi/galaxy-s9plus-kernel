import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location('stage_releases', Path(__file__).parents[1] / 'stage-releases.py')
stage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage)


class ReleaseVerification(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.tag = 'v7.3.9-r3'
        self.files = {
            'kernel-selection.json': json.dumps({'version': '7.3.9', 'revision': 3}).encode(),
            'linux-s9plus_7.3.9-3_arm64.deb': b'deb payload',
            'linux-s9plus-7.3.9-r2.apk': b'apk payload',
        }
        for name, content in self.files.items():
            (self.path / name).write_bytes(content)
        (self.path / 'SHA256SUMS').write_text(''.join(f'{hashlib.sha256(content).hexdigest()}  ./{name}\n' for name, content in self.files.items()))
        (self.path / 'SHA256SUMS.asc').write_text('fixture')

    @mock.patch.object(stage, 'run')
    def test_correct_release(self, run):
        names, metadata = stage.verify_release(self.path, self.tag, self.path)
        self.assertEqual(set(names), set(self.files))
        self.assertEqual(metadata['version'], '7.3.9')
        run.assert_called_once()

    @mock.patch.object(stage, 'run')
    def test_tampered_package_rejected(self, run):
        (self.path / 'linux-s9plus_7.3.9-3_arm64.deb').write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError, 'Checksum mismatch'):
            stage.verify_release(self.path, self.tag, self.path)

    @mock.patch.object(stage, 'run')
    def test_duplicate_checksum_rejected(self, run):
        checksums = self.path / 'SHA256SUMS'
        checksums.write_text(checksums.read_text() * 2)
        with self.assertRaisesRegex(ValueError, 'Invalid checksum'):
            stage.verify_release(self.path, self.tag, self.path)

    def test_bad_signature_stops_processing(self):
        with mock.patch.object(stage, 'run', side_effect=RuntimeError('bad signature')):
            with self.assertRaisesRegex(RuntimeError, 'bad signature'):
                stage.verify_release(self.path, self.tag, self.path)

    def test_release_versions_are_sorted_numerically(self):
        self.assertLess(stage.version('v7.3.9-r3'), stage.version('v7.3.10-r3'))


if __name__ == '__main__':
    unittest.main()
