#!/usr/bin/env python3
"""Package prebuilt S9+ kernel files using Debian's arm64 flavour rules."""
import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tarfile

distribution_packaging = importlib.import_module('package-distributions')


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def configure_flavour(source, bundle, flavour, package_version):
    debian = source / 'debian'
    config = debian / 'config.local'
    (config / 'arm64').mkdir(parents=True)
    (config / 'arm64/defines.toml').write_text(f'''[[flavour]]
name = '{flavour}'
[flavour.build]
config = ['config.{flavour}']
enable_signed = false
enable_rust = false
[flavour.description]
hardware = 'Samsung Galaxy S9+ (Exynos9810)'
[flavour.packages]
meta = false
''')
    shutil.copyfile(bundle / 'kernel.config', config / f'config.{flavour}')
    # Keep the existing uname release and give the S9+ its own package namespace.
    definitions = debian / 'config/defines.toml'
    upstream = definitions.read_text()
    fallback = "[[debianrelease]]\nname_regex = '.*'"
    if upstream.count(fallback) != 1:
        raise ValueError('Debian release configuration changed')
    definitions.write_text(upstream.replace(
        fallback, "[[debianrelease]]\nname_regex = 's9plus'\n\n" + fallback))
    control_template = debian / 'templates/source.control.in'
    control_template.write_text(control_template.read_text().replace(
        'Maintainer: Debian Kernel Team <debian-kernel@lists.debian.org>',
        'Maintainer: moooozi <92719420+moooozi@users.noreply.github.com>').replace(
        'https://salsa.debian.org/kernel-team/linux', 'https://github.com/moooozi/galaxy-s9plus-kernel'))
    date = subprocess.check_output(['dpkg-parsechangelog', '-S', 'Date'], cwd=source, text=True).strip()
    changelog = debian / 'changelog'
    changelog.write_text(f'''linux ({package_version}) s9plus; urgency=medium

  * Package the prebuilt Galaxy S9+ arm64 kernel.

 -- moooozi <92719420+moooozi@users.noreply.github.com>  {date}

''' + changelog.read_text())
    subprocess.run(['debian/bin/gencontrol.py'], cwd=source, check=True)


def stage_kernel(source, bundle, objects, manifest, flavour):
    payload = distribution_packaging.assemble_payload(bundle, source, manifest)
    release = manifest['release']
    modules = payload / 'usr/share/s9plus-kernel/unified/modules' / release
    installed = source / f'debian/build/build_arm64_none_{flavour}/output/image/lib/modules/{release}'
    installed.parent.mkdir(parents=True)
    verified = set()
    for module in manifest['modules']:
        relative = Path(module['path']).relative_to(Path('usr/lib/modules') / release)
        if '..' in relative.parts or sha256(modules / relative) != module['sha256']:
            raise ValueError(f'Module does not match BOOT: {relative}')
        verified.add(modules / relative)
    actual = {p for p in modules.rglob('*') if p.is_file() and p.name.endswith(('.ko', '.ko.xz', '.ko.zst'))}
    if verified != actual:
        raise ValueError('Module archive and manifest contain different files')
    modules.rename(installed)
    modules.parent.rmdir()

    image = bytearray((objects / 'arch/arm64/boot/Image').read_bytes())
    if image[56:60] != b'ARM\x64':
        raise ValueError('Invalid arm64 Image')
    # uniLoader uses the same Image with its load offset set to 0x80000.
    struct.pack_into('<Q', image, 8, 0x80000)
    if hashlib.sha256(image).hexdigest() != manifest['Image_sha256']:
        raise ValueError('Linux Image does not match the uniLoader inputs')
    shutil.copyfile(objects / 'arch/arm64/boot/Image', installed / 'vmlinuz')
    shutil.copyfile(objects / 'System.map', installed / 'System.map')
    shutil.copyfile(bundle / 'kernel.config', installed / 'config')
    dtb = objects / 'arch/arm64/boot/dts/exynos/exynos9810-star2lte.dtb'
    if sha256(dtb) != manifest['dtb_sha256']:
        raise ValueError('DTB does not match the uniLoader inputs')
    (installed / 'dtb/exynos').mkdir(parents=True)
    shutil.copyfile(dtb, installed / 'dtb/exynos' / dtb.name)
    return payload


def configure_handset_package(source, payload, release):
    debian = source / 'debian'
    control = debian / 'control'
    # Mirror Debian's unversioned arm64 kernel meta package (linux-image-arm64):
    # it depends on the base, image and modules packages and provides
    # linux-image-generic, linux-latest-modules-<abi>-arm64 and
    # wireguard-modules. Without the full set, apt resolves those virtual
    # dependencies from a stock Debian kernel package instead.
    with control.open('a') as stream:
        stream.write(f'''
Package: linux-s9plus
Architecture: arm64
Section: kernel
Depends: linux-base-{release} (= ${{binary:Version}}), linux-image-{release} (= ${{binary:Version}}), linux-modules-{release} (= ${{binary:Version}}), python3, udev, ${{misc:Depends}}
Provides: linux-image-generic, linux-latest-modules-{release}, wireguard-modules (= 1.0.0)
Conflicts: linux-s9plus-full, linux-s9plus-embedding
Description: Samsung Galaxy S9+ kernel and uniLoader integration
 Selects the S9+ Debian kernel flavour and installs its guarded BOOT updater.
''')
    (debian / 'linux-s9plus.install').write_text('payload/* /\n')
    # The versioned modules package owns and indexes the external modules too.
    modules_install = debian / f'linux-modules-{release}.install.arm64'
    with modules_install.open('a') as stream:
        stream.write(f'lib/modules/{release}/extra usr/lib/modules/{release}\n')

    hook = payload / 'etc/kernel/postinst.d/zz-s9plus'
    hook.parent.mkdir(parents=True)
    hook.write_text(f'''#!/bin/sh
set -eu
exec </dev/null >&2
[ "${{1:-}}" = '{release}' ] || exit 0
if [ "${{S9PLUS_IMAGE_BUILD:-}}" != 1 ]; then
    grep -zFxq samsung,star2lte /proc/device-tree/compatible 2>/dev/null || exit 0
fi
# The integration package postinst handles the initial install and upgrades.
if [ "${{DPKG_MAINTSCRIPT_PACKAGE:-}}" != linux-s9plus ]; then
    [ "$(dpkg-query -W -f='${{db:Status-Status}}' linux-s9plus 2>/dev/null || true)" = installed ] || exit 0
fi
exec /usr/libexec/s9plus-install-boot /usr/share/s9plus-kernel/unified
''')
    hook.chmod(0o755)
    postinst = debian / 'linux-s9plus.postinst'
    postinst.write_text(f'''#!/bin/sh
set -eu
if [ "$1" = configure ]; then
    /etc/kernel/postinst.d/zz-s9plus '{release}'
fi
#DEBHELPER#
''')
    postinst.chmod(0o755)


def build_packages(source, flavour, release, abi_version):
    env = {**os.environ, 'DEB_BUILD_OPTIONS': 'nostrip', 'DEB_RULES_REQUIRES_ROOT': 'no'}
    stamp = f'debian/stamps/build_arm64_none_{flavour}'
    for name, target in [(f'linux-base-{release}', 'base'), (f'linux-binary-{release}', 'binary'),
                         (f'linux-modules-{release}', 'modules'), (f'linux-image-{release}', 'meta'),
                         ('linux-s9plus', 'meta')]:
        args = ['dpkg-architecture', '-aarm64', '-c', 'make', '-f', 'debian/rules.real', '-o', stamp,
                f'binary_{target}', 'ARCH=arm64', 'FEATURESET=none', f'FLAVOUR={flavour}',
                f'ABINAME={abi_version}', f'LOCALVERSION=-{flavour}', f'PACKAGE_NAME={name}',
                f'DH_OPTIONS=-p{name}', f'DESTDIR={source}/debian/{name}']
        if name != 'linux-s9plus' and target != 'base':
            args.append(f'INSTALLDOCS_LINK_DOC=linux-base-{release}')
        subprocess.run(args, cwd=source, env=env, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('debian_packaging', 'bundle', 'objects', 'output'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    archive, bundle, objects, output = (getattr(args, name).resolve() for name in
                                       ('debian_packaging', 'bundle', 'objects', 'output'))
    manifest = json.loads((bundle / 'kernel-manifest.json').read_text())
    version = manifest['version']
    revision = int(manifest['revision'])
    source_version = manifest['debian_source_version']
    release = manifest['release']
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
        raise ValueError('Invalid upstream kernel version in manifest')
    if not re.fullmatch(re.escape(version) + r'-[0-9]+', source_version):
        raise ValueError('Kernel version does not match the Debian source version')
    if sha256(archive) != manifest['debian_patch_archive_sha256']:
        raise ValueError('Debian packaging archive does not match the build manifest')
    flavour = f'r{revision}'
    if revision < 1 or release != f'{version}-{flavour}':
        raise ValueError('Invalid star2lte kernel release')
    for name, field in [('boot-s9plus.img', 'boot_sha256'), ('kernel.config', 'kernel_config_sha256')]:
        if sha256(bundle / name) != manifest[field]:
            raise ValueError(f'Checksum mismatch: {name}')

    source = output / 'source'
    source.mkdir(parents=True, exist_ok=False)
    with tarfile.open(archive) as upstream:
        upstream.extractall(source, filter='data')
    changelog = subprocess.check_output(
        ['dpkg-parsechangelog', '-S', 'Version'], cwd=source, text=True).strip()
    if changelog != source_version:
        raise ValueError(
            f'Debian packaging archive is version {changelog}, expected {source_version}')
    configure_flavour(source, bundle, flavour, f'{version}-{revision}+star2lte1')
    payload = stage_kernel(source, bundle, objects, manifest, flavour)
    configure_handset_package(source, payload, release)
    build_packages(source, flavour, release, version)


if __name__ == '__main__':
    main()
