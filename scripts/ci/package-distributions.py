#!/usr/bin/env python3
"""Turn a verified kernel bundle into Debian payload and Alpine abuild input."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile

REPO = Path(__file__).resolve().parents[2]


def assemble_payload(bundle, out, manifest):
    variant, version = manifest['variant'], manifest['version']
    revision = str(manifest['revision'])
    if (variant != 'unified' or not re.fullmatch(r'[1-9][0-9]*', revision)
            or not re.fullmatch(r'[0-9]+\.[0-9]+(?:\.[0-9]+)?', version)
            or manifest['release'] != f'{version}-s9plus-r{revision}'
            or manifest.get('cpuidle_policy') != 'kernel'):
        raise ValueError('invalid package metadata')
    name = 'linux-s9plus'
    payload = out / 'payload'
    payload.mkdir(parents=True)
    # Producer owns this archive; still reject traversal, links and special files.
    module_prefix = ('usr', 'lib', 'modules', manifest['release'])
    with tarfile.open(bundle / 'modules.tar.gz') as archive:
        for item in archive.getmembers():
            parts = PurePosixPath(item.name).parts
            if not item.isfile() or parts[:4] != module_prefix or len(parts) < 5 or '..' in parts:
                raise ValueError('invalid module archive member: ' + item.name)
        archive.extractall(payload, filter='data')
    modules = payload / 'usr/lib/modules' / manifest['release']
    for metadata in ('modules.order', 'modules.builtin', 'modules.builtin.modinfo'):
        if not (modules / metadata).is_file():
            raise ValueError(f'missing module metadata: {metadata}')
    target = payload / 'usr/share/s9plus-kernel' / variant
    target.mkdir(parents=True)
    (target / 'modules').mkdir()
    modules.rename(target / 'modules' / manifest['release'])
    modules.parent.rmdir()
    modules.parent.parent.rmdir()
    for file in ('boot-s9plus.img', 'kernel-manifest.json', 'kernel.config'):
        shutil.copyfile(bundle / file, target / file)
    shutil.copytree(REPO / 'packaging/runtime', payload, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    for kind in ('audio', 'bluetooth', 'sensors'):
        shutil.copytree(REPO / f'experiments/{kind}/rootfs', payload, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    compat = payload / 'usr/local/lib/s9plus-sensors/compat/libwakelock-no-suspend.so'
    compat.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(bundle / 'libwakelock-no-suspend.so', compat)
    # Distribution packages own /usr paths; adapt the tested local overlays.
    local = payload / 'usr/local'
    if local.exists():
        for path in list(local.iterdir()):
            shutil.copytree(path, payload / 'usr' / path.name, dirs_exist_ok=True)
        shutil.rmtree(local)
    # Vendor units live under /usr, leaving image-owned masks/overrides in /etc
    # intact when the kernel package is upgraded.
    units = payload / 'etc/systemd/system'
    if units.exists():
        shutil.copytree(units, payload / 'usr/lib/systemd/system', dirs_exist_ok=True)
        shutil.rmtree(units)
    for path in payload.rglob('*'):
        if path.is_file() and path.suffix not in ('.ko', '.so', '.img'):
            data = path.read_bytes()
            if b'\0' not in data and b'/usr/local/' in data:
                path.write_bytes(data.replace(b'/usr/local/', b'/usr/'))
    docs = payload / 'usr/share/doc' / name
    docs.mkdir(parents=True)
    shutil.copyfile(REPO / 'THIRD-PARTY.md', docs / 'copyright')
    # Publish source alongside the release, avoiding multi-hundred MB duplication
    # in every binary package.
    (docs / 'source').write_text('Corresponding source: GitHub release assets kernel-source.tar.zst and port-build-source.tar.zst.\n')
    return payload


def legacy_preinst(variant):
    updater = (REPO / 'packaging/runtime/usr/libexec/s9plus-install-boot').read_text()
    return f'''#!/bin/sh
set -eu
[ "${{S9PLUS_IMAGE_BUILD:-}}" != 1 ] || exit 0
[ -f /usr/share/s9plus-kernel/{variant}/kernel-manifest.json ] || exit 0
exec /usr/bin/python3 - --preserve-legacy-modules /usr/share/s9plus-kernel/{variant} <<'S9PLUS_UPDATER'
{updater}S9PLUS_UPDATER
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    bundle, out = args.bundle.resolve(), args.output.resolve()
    manifest = json.loads((bundle / 'kernel-manifest.json').read_text())
    payload = assemble_payload(bundle, out, manifest)
    variant, version, revision = manifest['variant'], manifest['version'], str(manifest['revision'])
    name = 'linux-s9plus'
    install = f'''#!/bin/sh
set -eu
/usr/libexec/s9plus-install-boot /usr/share/s9plus-kernel/{variant}
legacy=/etc/systemd/system/multi-user.target.wants/s9plus-cpuidle.service
if [ -L "$legacy" ]; then
    case "$(readlink "$legacy")" in
        /usr/lib/systemd/system/s9plus-cpuidle.service|/lib/systemd/system/s9plus-cpuidle.service) rm "$legacy" ;;
    esac
fi
if [ -d /run/systemd/system ]; then systemctl daemon-reload || true; fi
'''
    hook = install.replace(
        'set -eu\n',
        'set -eu\ncase "${1:-configure}" in configure|triggered) ;; *) exit 0 ;; esac\n',
        1,
    )
    preserve = legacy_preinst(variant)
    deb = out / 'deb-root'
    shutil.copytree(payload, deb)
    control = deb / 'DEBIAN'
    control.mkdir()
    (control / 'control').write_text(f'''Package: {name}
Version: {version}-{revision}
Architecture: arm64
Maintainer: moooozi <moooozi@users.noreply.github.com>
Depends: python3, kmod, util-linux
Conflicts: linux-s9plus-full, linux-s9plus-embedding
Section: kernel
Priority: optional
Description: Galaxy S9+ mainline kernel ({variant}) with matching uniLoader BOOT
 Includes verified modules and a guarded on-device BOOT update hook.
''')
    (control / 'postinst').write_text(hook)
    (control / 'postinst').chmod(0o755)
    (control / 'preinst').write_text(preserve)
    (control / 'preinst').chmod(0o755)
    subprocess.run(['dpkg-deb', '--root-owner-group', '--build', str(deb),
                    str(out / f'{name}_{version}-{revision}_arm64.deb')], check=True)
    alpine = out / 'apkbuild'
    alpine.mkdir()
    with tarfile.open(alpine / 'payload.tar.gz', 'w:gz') as archive:
        for path in sorted(payload.rglob('*')):
            if path.is_file():
                item = archive.gettarinfo(str(path), str(path.relative_to(payload)))
                item.uid = item.gid = 0
                item.uname = item.gname = 'root'
                with path.open('rb') as stream:
                    archive.addfile(item, stream)
    checksum = hashlib.sha512((alpine / 'payload.tar.gz').read_bytes()).hexdigest()
    for suffix in ('post-install', 'post-upgrade'):
        path = alpine / f'{name}.{suffix}'
        path.write_text(install)
        path.chmod(0o755)
    pre_upgrade = alpine / f'{name}.pre-upgrade'
    pre_upgrade.write_text(preserve)
    pre_upgrade.chmod(0o755)
    (alpine / 'APKBUILD').write_text(f'''# Maintainer: moooozi <moooozi@users.noreply.github.com>
# Precompiled in this repository's cross-kernel workflow; no compilation here.
pkgname={name}
pkgver={version}
pkgrel={int(revision)-1}
pkgdesc="Galaxy S9+ mainline kernel ({variant}) and matching uniLoader BOOT"
url="https://github.com/moooozi/galaxy-s9plus-kernel"
arch="aarch64"
license="GPL-2.0-only"
depends="python3 kmod util-linux merge-usr !linux-s9plus-full !linux-s9plus-embedding"
provides="linux-samsung-star2lte-mainline=$pkgver-r$pkgrel"
install="$pkgname.post-install $pkgname.pre-upgrade $pkgname.post-upgrade"
source="payload.tar.gz"
options="!check !strip !tracedeps !archcheck"
build() {{ :; }}
package() {{
    mkdir -p "$pkgdir"
    cp -a "$srcdir"/usr "$pkgdir"/
    if [ -d "$srcdir"/etc ]; then cp -a "$srcdir"/etc "$pkgdir"/; fi
}}
sha512sums="{checksum}  payload.tar.gz"
''')


if __name__ == '__main__':
    main()
