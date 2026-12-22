#!/usr/bin/env python3
"""Assemble the assets for a signed Debian-flavour star2lte kernel release."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEBIAN_BASE = 'https://deb.debian.org/debian/pool/main/l/linux/'


def sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def expected_packages(version, release, package_version):
    return {
        f'linux-base-{release}': f'linux-base-{release}_{package_version}_arm64.deb',
        f'linux-binary-{release}': f'linux-binary-{release}_{package_version}_arm64.deb',
        f'linux-image-{release}': f'linux-image-{release}_{package_version}_arm64.deb',
        f'linux-modules-{release}': f'linux-modules-{release}_{package_version}_arm64.deb',
        'linux-s9plus': f'linux-s9plus_{package_version}_arm64.deb',
    }


def deb_fields(path):
    raw = subprocess.check_output(
        ['dpkg-deb', '-f', str(path), 'Package', 'Version', 'Architecture'], text=True)
    fields = dict(line.split(': ', 1) for line in raw.splitlines() if ': ' in line)
    if set(fields) != {'Package', 'Version', 'Architecture'}:
        raise ValueError(f'incomplete package metadata: {path}')
    return fields


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--bundle-tar', type=Path, required=True)
    parser.add_argument('--packages', type=Path, required=True)
    parser.add_argument('--debian-tar', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text())
    version = manifest['version']
    revision = int(manifest['revision'])
    source_version = manifest.get('debian_source_version', '')
    release = manifest['release']
    if (not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version)
            or not re.fullmatch(re.escape(version) + r'-[0-9]+', source_version)
            or revision < 1
            or release != f'{version}-r{revision}'
            or manifest.get('cpuidle_policy') != 'kernel'):
        raise ValueError('invalid Debian kernel manifest')
    orig_name = f'linux_{version}.orig.tar.xz'
    debian_name = f'linux_{source_version}.debian.tar.xz'
    if manifest.get('port_dirty'):
        raise ValueError('release manifest was built from a dirty kernel tree')
    if not re.fullmatch(r'[0-9a-f]{40}', str(manifest.get('port_commit', ''))):
        raise ValueError('release manifest has no port commit')
    package_version = f'{version}-{revision}+star2lte1'
    tag = f'v{release}'
    if sha256(args.debian_tar) != manifest['debian_patch_archive_sha256']:
        raise ValueError('Debian packaging archive does not match the build manifest')
    boot = args.manifest.parent / 'boot-s9plus.img'
    if sha256(boot) != manifest['boot_sha256']:
        raise ValueError('extracted BOOT image does not match the build manifest')
    head = subprocess.check_output(['git', '-C', str(REPO), 'rev-parse', 'HEAD'],
                                   text=True).strip()
    if manifest['port_commit'] != head:
        raise ValueError('release manifest was built from a different commit')
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)

    packages = {}
    for name, filename in expected_packages(version, release, package_version).items():
        path = args.packages / filename
        if not path.is_file():
            raise ValueError(f'missing package: {filename}')
        fields = deb_fields(path)
        if fields != {'Package': name, 'Version': package_version, 'Architecture': 'arm64'}:
            raise ValueError(f'unexpected package metadata in {filename}: {fields}')
        shutil.copyfile(path, out / filename)
        packages[name] = filename
    unexpected = sorted(path.name for path in args.packages.glob('*.deb')
                        if path.name not in packages.values())
    if unexpected:
        raise ValueError(f'unexpected packages in build output: {unexpected}')

    shutil.copyfile(args.bundle_tar, out / 'boot-candidate.tar.gz')
    shutil.copyfile(args.manifest, out / 'kernel-manifest.json')
    shutil.copyfile(args.debian_tar, out / debian_name)
    port_source = out / 's9plus-port-source.tar.zst'
    archive = subprocess.Popen(['git', '-C', str(REPO), 'archive', '--format=tar', 'HEAD'],
                               stdout=subprocess.PIPE)
    try:
        subprocess.run(['zstd', '-T0', '-3', '-q', '-o', str(port_source)],
                       stdin=archive.stdout, check=True)
    finally:
        archive.stdout.close()
        if archive.wait() != 0:
            raise ValueError('git archive failed')

    files = {path.name: sha256(path) for path in sorted(out.iterdir()) if path.is_file()}
    metadata = {
        'version': version,
        'revision': revision,
        'release': release,
        'tag': tag,
        'package_version': package_version,
        'debian_source_version': source_version,
        'port_commit': manifest['port_commit'],
        'packages': packages,
        'files': files,
        'boot_bundle': 'boot-candidate.tar.gz',
        'boot_sha256': manifest['boot_sha256'],
        'kernel_config_sha256': manifest['kernel_config_sha256'],
        'debian_orig_url': DEBIAN_BASE + orig_name,
        'debian_orig_sha256': manifest['debian_orig_sha256'],
        'debian_packaging': debian_name,
        'debian_packaging_sha256': manifest['debian_patch_archive_sha256'],
        'port_source': 's9plus-port-source.tar.zst',
    }
    (out / 'release.json').write_text(json.dumps(metadata, indent=2) + '\n')
    print(f'Assembled {tag} with {len(packages)} packages and {len(files) + 1} files')


if __name__ == '__main__':
    main()
