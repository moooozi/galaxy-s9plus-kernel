"""Check the Debian S9+ meta package declares Debian's kernel virtual packages."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[3]
CI = REPO / 'scripts/ci'


def load_packager():
    sys.path.insert(0, str(CI))
    spec = importlib.util.spec_from_file_location(
        'package_debian_flavour', CI / 'package-debian-flavour.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DebianPackageMetadata(unittest.TestCase):
    def test_handset_meta_provides_wireguard_modules(self):
        # Debian's wireguard package depends on the wireguard-modules virtual
        # package. The stock arm64 meta package provides it; the custom S9+
        # meta must do the same or apt pulls a stock Debian kernel.
        packager = load_packager()
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source'
            (source / 'debian').mkdir(parents=True)
            (source / 'debian/control').write_text('Source: linux\n')
            payload = Path(tmp) / 'payload'
            payload.mkdir()
            packager.configure_handset_package(source, payload, '7.3.10-r10')
            control = (source / 'debian/control').read_text()
            self.assertIn(
                'Depends: linux-base-7.3.10-r10 (= ${binary:Version}), '
                'linux-image-7.3.10-r10 (= ${binary:Version}), '
                'linux-modules-7.3.10-r10 (= ${binary:Version}), '
                'python3, udev, ${misc:Depends}\n', control)
            self.assertIn(
                'Provides: linux-image-generic, '
                'linux-latest-modules-7.3.10-r10, '
                'wireguard-modules (= 1.0.0)\n', control)
            self.assertNotIn('\n#', control)


if __name__ == '__main__':
    unittest.main()
