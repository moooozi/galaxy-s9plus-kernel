"""Validate shared package layout and BOOT hook without device access."""
import io
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[3]


@unittest.skipUnless(shutil.which('dpkg-deb'), 'dpkg-deb required')
class SharedPackage(unittest.TestCase):
    def test_one_package_contains_hardware_helpers_without_owning_image_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = root / 'bundle'
            bundle.mkdir()
            manifest = {'variant': 'unified', 'version': '7.3.4', 'revision': 2, 'release': '7.3.4-s9plus-r2', 'cpuidle_policy': 'kernel'}
            (bundle / 'kernel-manifest.json').write_text(json.dumps(manifest))
            for name in ('boot-s9plus.img', 'kernel.config', 'libwakelock-no-suspend.so'):
                (bundle / name).write_bytes(b'package test fixture')
            module_archive = bundle / 'modules.tar.gz'
            module_prefix = 'usr/lib/modules/7.3.4-s9plus-r2/'
            staged_prefix = 'usr/share/s9plus-kernel/unified/modules/7.3.4-s9plus-r2/'
            metadata = {
                'modules.order': b'extra/fixture.ko\n',
                'modules.builtin': b'',
                'modules.builtin.modinfo': b'',
            }
            with tarfile.open(module_archive, 'w:gz') as archive:
                module = root / 'fixture.ko'
                module.write_bytes(b'not a real module')
                archive.add(module, arcname=module_prefix + 'extra/fixture.ko')
                for name, data in metadata.items():
                    member = tarfile.TarInfo(module_prefix + name)
                    member.size = len(data)
                    archive.addfile(member, io.BytesIO(data))
            out = root / 'packages'
            subprocess.run(['python3', str(REPO / 'scripts/ci/package-distributions.py'), str(bundle), str(out)], check=True, capture_output=True)
            deb = next(out.glob('*.deb'))
            self.assertEqual(deb.name, 'linux-s9plus_7.3.4-2_arm64.deb')
            deb_payload = root / 'deb-payload'
            subprocess.run(['dpkg-deb', '--extract', str(deb), str(deb_payload)], check=True)
            with tarfile.open(out / 'apkbuild/payload.tar.gz') as archive:
                for name, data in metadata.items():
                    self.assertEqual((deb_payload / staged_prefix / name).read_bytes(), data)
                    self.assertEqual(archive.extractfile(staged_prefix + name).read(), data)
            self.assertFalse((deb_payload / module_prefix).exists())
            self.assertIn('--preserve-legacy-modules', (out / 'deb-root/DEBIAN/preinst').read_text())
            self.assertIn('--preserve-legacy-modules', (out / 'apkbuild/linux-s9plus.pre-upgrade').read_text())
            payload = out / 'payload'
            for name in ('s9plus-audio', 's9plus-bluetooth', 's9plus-sensorhub', 's9plus-sensors', 's9plus-battery-settings'):
                self.assertTrue((payload / f'usr/lib/systemd/system/{name}.service').is_file())
                self.assertFalse((payload / f'etc/systemd/system/{name}.service').exists())
            self.assertFalse((payload / 'usr/lib/systemd/system/s9plus-cpuidle.service').exists())
            self.assertFalse((payload / 'usr/sbin/s9plus-cpuidle').exists())
            self.assertFalse((payload / 'etc/s9plus/battery-preservation.json').exists())
            self.assertIn('pkgname=linux-s9plus\n', (out / 'apkbuild/APKBUILD').read_text())
            self.assertIn('/usr/share/s9plus-kernel/unified', (out / 'deb-root/DEBIAN/postinst').read_text())
            self.assertIn('linux-s9plus-full, linux-s9plus-embedding', (out / 'deb-root/DEBIAN/control').read_text())

            # Exercise the actual migration for both package formats without
            # touching systemd or block devices on the test host.
            for hook in (out / 'deb-root/DEBIAN/postinst', out / 'apkbuild/linux-s9plus.post-upgrade'):
                original = hook.read_text()
                link = root / 's9plus-cpuidle.service'
                script = original.replace('/etc/systemd/system/multi-user.target.wants/s9plus-cpuidle.service', str(link))
                script = script.replace('if [ -d /run/systemd/system ]; then systemctl daemon-reload || true; fi', ':')
                install = '/usr/libexec/s9plus-install-boot /usr/share/s9plus-kernel/unified'
                failed = script.replace(install, 'false')
                link.symlink_to('/usr/lib/systemd/system/s9plus-cpuidle.service')
                self.assertNotEqual(subprocess.run(['sh', '-c', failed, 'test', 'configure']).returncode, 0)
                self.assertTrue(link.is_symlink())
                link.unlink()
                script = script.replace(install, ':')
                link.symlink_to('/usr/lib/systemd/system/s9plus-cpuidle.service')
                subprocess.run(['sh', '-c', script, 'test', 'configure'], check=True)
                self.assertFalse(link.is_symlink())
                link.symlink_to('/custom/local.service')
                subprocess.run(['sh', '-c', script, 'test', 'configure'], check=True)
                self.assertEqual(link.readlink(), Path('/custom/local.service'))
                link.unlink()

            with tarfile.open(module_archive, 'w:gz') as archive:
                archive.add(module, arcname=module_prefix + 'extra/fixture.ko')
            broken = root / 'broken-packages'
            result = subprocess.run(['python3', str(REPO / 'scripts/ci/package-distributions.py'),
                                     str(bundle), str(broken)], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('missing module metadata: modules.order', result.stderr)
            self.assertFalse(list(broken.glob('*.deb')))
            self.assertFalse((broken / 'apkbuild').exists())

    def test_legacy_bundle_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'kernel-manifest.json').write_text(json.dumps({'variant': 'embedding', 'version': '7.3.4', 'revision': 1, 'release': '7.3.4-s9plus-embedding'}))
            result = subprocess.run(['python3', str(REPO / 'scripts/ci/package-distributions.py'), str(root), str(root / 'out')], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('invalid package metadata', result.stderr)

    def test_old_kernel_without_policy_cannot_lose_its_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'kernel-manifest.json').write_text(json.dumps({
                'variant': 'unified', 'version': '7.3.10', 'revision': 3,
                'release': '7.3.10-s9plus'}))
            result = subprocess.run(['python3', str(REPO / 'scripts/ci/package-distributions.py'),
                                     str(root), str(root / 'out')], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('invalid package metadata', result.stderr)
