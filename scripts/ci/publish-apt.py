#!/usr/bin/env python3
"""Add a verified kernel release to the Pages snapshot and rebuild the APT index."""
import argparse
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TAG = re.compile(r'^v(7\.3(?:\.\d+)?)-r([1-9]\d*)$')


def sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify_release(directory, tag):
    """Verify the release checksums and signature against the checked-in key."""
    if not TAG.fullmatch(tag):
        raise ValueError(f'Unsupported release tag: {tag}')
    checksums_path = directory / 'SHA256SUMS'
    signature = directory / 'SHA256SUMS.asc'
    if not checksums_path.is_file() or not signature.is_file():
        raise ValueError('release has no signed SHA256SUMS')
    with tempfile.TemporaryDirectory(prefix='s9plus-verify-') as temp:
        keyring = Path(temp) / 'gnupg'
        keyring.mkdir(mode=0o700)
        subprocess.run(['gpg', '--batch', '--homedir', str(keyring), '--import',
                        str(ROOT / 'keys/archive.asc')], check=True, capture_output=True)
        subprocess.run(['gpg', '--batch', '--homedir', str(keyring), '--verify',
                        str(signature), str(checksums_path)], check=True, capture_output=True)
    checksums = {}
    for line in checksums_path.read_text().splitlines():
        match = re.fullmatch(r'([0-9a-f]{64})  \./([^/]+)', line)
        if not match or match.group(2) in checksums:
            raise ValueError(f'Invalid checksum entry in {tag}: {line!r}')
        checksums[match.group(2)] = match.group(1)
    for name, digest in checksums.items():
        path = directory / name
        if not path.is_file() or sha256(path) != digest:
            raise ValueError(f'Checksum mismatch: {tag}/{name}')
    metadata_path = directory / 'release.json'
    if metadata_path.name not in checksums:
        raise ValueError('release.json is not covered by SHA256SUMS')
    metadata = json.loads(metadata_path.read_text())
    match = TAG.fullmatch(tag)
    ver, rev = match.groups()
    if (metadata.get('tag') != tag or metadata.get('version') != ver
            or metadata.get('revision') != int(rev)):
        raise ValueError(f'release.json does not describe {tag}')
    listed = metadata.get('files')
    if not isinstance(listed, dict) or set(listed) | {'release.json'} != set(checksums):
        raise ValueError('release.json and SHA256SUMS contain different files')
    for name, digest in listed.items():
        if checksums.get(name) != digest:
            raise ValueError(f'release.json checksum differs from SHA256SUMS: {name}')
    packages = metadata.get('packages')
    if not isinstance(packages, dict) or 'linux-s9plus' not in packages:
        raise ValueError('release.json has no package list')
    for name in packages.values():
        if name not in checksums or not name.endswith('.deb'):
            raise ValueError(f'missing Debian package in release: {name}')
    return metadata, packages


def update_index(site, repository, tag, metadata, packages):
    landing = site / 'index.html'
    page = landing.read_text() if landing.exists() else (
        '<!doctype html>\n<html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<title>Galaxy S9+ kernels</title><style> :root{color-scheme:light dark} '
        'body{font:1rem/1.6 system-ui,sans-serif;max-width:48rem;margin:3rem auto;'
        'padding:0 1rem} a{color:light-dark(#0645ad,#90bfff)} li{margin:.5rem 0} </style>\n'
        '<h1>Galaxy S9+ kernels</h1><p>Signed packages for Debian and postmarketOS.</p>'
        '<ul></ul><p><a href="keys/archive.asc">APT signing key</a> · '
        '<a href="keys/s9plus.rsa.pub">APK signing key</a> · '
        '<a href="https://github.com/moooozi/galaxy-s9plus-kernel">Source and documentation</a>'
        '</p></html>\n')
    if f'releases/tag/{tag}' in page:
        landing.write_text(page)
        return
    primary = html.escape(packages['linux-s9plus'], quote=True)
    entry = (f'<li><a href="https://github.com/{html.escape(repository, quote=True)}'
             f'/releases/tag/{html.escape(tag, quote=True)}">{html.escape(tag)}</a> — '
             f'<a href="apt/pool/{primary}">Debian</a></li>')
    if '<ul>' not in page:
        raise ValueError('index.html has no package list')
    landing.write_text(page.replace('<ul>', '<ul>' + entry, 1))


def rebuild_apt(site):
    apt = site / 'apt'
    pool = apt / 'pool'
    pool.mkdir(parents=True, exist_ok=True)
    dists = apt / 'dists/stable'
    binary = dists / 'main/binary-arm64'
    binary.mkdir(parents=True, exist_ok=True)
    packages = subprocess.run(['dpkg-scanpackages', '--multiversion', 'pool', '/dev/null'],
                              cwd=apt, check=True, capture_output=True).stdout
    (binary / 'Packages').write_bytes(packages)
    (binary / 'Packages.gz').write_bytes(subprocess.run(['gzip', '-n', '-c'],
                                                        input=packages, check=True,
                                                        capture_output=True).stdout)
    release = subprocess.run([
        'apt-ftparchive',
        '-o', 'APT::FTPArchive::Release::Origin=Galaxy S9+ kernels',
        '-o', 'APT::FTPArchive::Release::Suite=stable',
        '-o', 'APT::FTPArchive::Release::Codename=stable',
        '-o', 'APT::FTPArchive::Release::Architectures=arm64',
        '-o', 'APT::FTPArchive::Release::Components=main',
        'release', 'dists/stable'], cwd=apt, check=True, capture_output=True).stdout
    (dists / 'Release').write_bytes(release)
    wrapper = os.environ['GPG_SIGNING_WRAPPER']
    subprocess.run([wrapper, '--batch', '--armor', '--detach-sign',
                    '--output', 'dists/stable/Release.gpg', 'dists/stable/Release'],
                   cwd=apt, check=True)
    subprocess.run([wrapper, '--batch', '--clearsign',
                    '--output', 'dists/stable/InRelease', 'dists/stable/Release'],
                   cwd=apt, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('release', type=Path)
    parser.add_argument('site', type=Path)
    parser.add_argument('tag')
    parser.add_argument('repository')
    args = parser.parse_args()
    directory, site = args.release.resolve(), args.site.resolve()
    metadata, packages = verify_release(directory, args.tag)
    pool = site / 'apt/pool'
    pool.mkdir(parents=True, exist_ok=True)
    for name in packages.values():
        source = directory / name
        destination = pool / name
        if destination.exists() and sha256(destination) != sha256(source):
            raise ValueError(f'package already exists with different content: {name}')
        shutil.copyfile(source, destination)
    rebuild_apt(site)
    (site / 'latest.json').write_text(json.dumps(metadata, indent=2) + '\n')
    update_index(site, args.repository, args.tag, metadata, packages)
    print(f'Published {args.tag} to {site}')
    print(f'Updated {len(packages)} packages in apt/pool')


if __name__ == '__main__':
    main()
