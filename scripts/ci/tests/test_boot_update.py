"""Exercise BOOT validation and prove image assembly cannot write a partition."""
import hashlib
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
loader = importlib.machinery.SourceFileLoader('boot_update', str(REPO / 'packaging/runtime/usr/libexec/s9plus-install-boot'))
spec = importlib.util.spec_from_loader(loader.name, loader)
updater = importlib.util.module_from_spec(spec)
loader.exec_module(updater)


class BootUpdate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.blob = b'ANDROID!' + b'\0' * 4096 + b'SEANDROIDENFORCE'
        (self.root / 'boot-s9plus.img').write_bytes(self.blob)
        self.manifest = {'variant':'unified', 'version':'7.3.4', 'release':'7.3.4-s9plus',
                         'boot_sha256':hashlib.sha256(self.blob).hexdigest()}
        self.write_manifest()
    def tearDown(self):
        self.tmp.cleanup()
    def write_manifest(self):
        (self.root / 'kernel-manifest.json').write_text(json.dumps(self.manifest))
    def test_image_build_never_opens_boot_partition(self):
        with patch.dict(os.environ, {'S9PLUS_IMAGE_BUILD':'1'}), patch.object(sys, 'argv', ['hook',str(self.root)]), patch.object(updater,'boot_partition',side_effect=AssertionError('must never run')):
            updater.main()
    def test_corrupt_boot_is_rejected_before_image_skip(self):
        (self.root / 'boot-s9plus.img').write_bytes(self.blob[:-16] + b'!' * 16)
        with self.assertRaises(ValueError): updater.verify_candidate(self.root)
    def test_checksum_is_required(self):
        self.manifest['boot_sha256'] = '0' * 64
        self.write_manifest()
        with self.assertRaises(ValueError): updater.verify_candidate(self.root)
    def test_cross_variant_kernel_is_rejected(self):
        self.manifest['release'] = '7.3.4-s9plus-full'
        self.write_manifest()
        with self.assertRaises(ValueError): updater.verify_candidate(self.root)

    def test_revisioned_star2lte_release(self):
        self.manifest.update(release='7.3.4-r2', revision=2)
        self.write_manifest()
        updater.verify_candidate(self.root)
        self.manifest['revision'] = 3
        self.write_manifest()
        with self.assertRaises(ValueError): updater.verify_candidate(self.root)

    def test_legacy_variant_is_rejected_even_with_matching_release(self):
        for variant in ('full', 'embedding'):
            self.manifest.update(variant=variant, release='7.3.4-s9plus-' + variant)
            self.write_manifest()
            with self.assertRaises(ValueError): updater.verify_candidate(self.root)

    def test_interrupted_backup_leaves_no_final_file_and_retry_repairs_old_partial(self):
        boot = self.root / 'partition'
        original = b'original BOOT contents'
        boot.write_bytes(original)
        backups = self.root / 'backups'
        backup = backups / (hashlib.sha256(original).hexdigest() + '.img')
        digest = updater.digest

        def fail_verifying_copy(path, count=None):
            if path.name == 'boot.img':
                raise OSError('simulated I/O error')
            return digest(path, count)

        with patch.object(updater, 'digest', side_effect=fail_verifying_copy):
            with self.assertRaises(OSError):
                updater.backup_boot(boot, len(original), backups)
        self.assertFalse(backup.exists())

        backup.write_bytes(b'partial file left by older installer')
        updater.backup_boot(boot, len(original), backups)
        self.assertEqual(backup.read_bytes(), original)

    def test_legacy_modules_survive_package_replacement(self):
        modules, state = self.root / 'modules', self.root / 'state'
        legacy = modules / self.manifest['release']
        legacy.mkdir(parents=True)
        (legacy / 'fixture.ko').write_bytes(b'legacy module')
        (legacy / 'build').symlink_to('/missing')
        with patch.object(updater.os, 'sync'):
            updater.preserve_legacy_modules(self.root, modules, state)
            shutil.rmtree(legacy)
            legacy.mkdir()
            (legacy / 'build').symlink_to('/missing')
            updater.restore_legacy_modules(modules, state)
        self.assertEqual((legacy / 'fixture.ko').read_bytes(), b'legacy module')
        self.assertEqual((legacy / 'build').readlink(), Path('/missing'))

    @unittest.skipUnless(shutil.which('depmod'), 'depmod required')
    def test_same_version_upgrade_keeps_modules_when_boot_write_rolls_back(self):
        modules = self.root / 'modules'
        for revision in (2, 3):
            release = f'7.3.4-s9plus-r{revision}'
            source = self.root / release
            source.mkdir()
            for name in ('modules.order', 'modules.builtin', 'modules.builtin.modinfo'):
                (source / name).touch()
            module = f'module-r{revision}.fixture'
            data = f'kernel revision {revision}'.encode()
            (source / module).write_bytes(data)
            manifest = {'release': release, 'modules': [{
                'path': f'usr/lib/modules/{release}/{module}',
                'sha256': hashlib.sha256(data).hexdigest(),
            }]}
            with patch.object(updater.os, 'sync'):
                updater.install_modules(source, manifest, modules)

        target = self.root / 'partition'
        original = b'old BOOT' * 1024
        target.write_bytes(original)
        with self.assertRaisesRegex(RuntimeError, 'BOOT readback verification failed'):
            updater.write_boot(self.root / 'boot-s9plus.img', 'wrong hash',
                               target, len(original), self.root / 'backups')
        self.assertEqual(target.read_bytes(), original)
        for revision in (2, 3):
            tree = modules / f'7.3.4-s9plus-r{revision}'
            self.assertTrue((tree / 'modules.dep').exists())
            self.assertEqual((tree / f'module-r{revision}.fixture').read_bytes(),
                             f'kernel revision {revision}'.encode())
