#!/usr/bin/env python3
"""Reconstruct the package input from published, signed GitHub releases."""
import hashlib
import html
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
TAG = re.compile(r'^v(7\.3(?:\.\d+)?)-r([1-9]\d*)$')


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def version(tag):
    match = TAG.fullmatch(tag)
    if not match:
        raise ValueError(f'Unsupported release tag: {tag}')
    return tuple(map(int, match.group(1).split('.'))) + (int(match.group(2)),)


def verify_release(directory, tag, keyring):
    match = TAG.fullmatch(tag)
    if not match:
        raise ValueError(f'Unsupported release tag: {tag}')
    ver, rev = match.groups()
    names = ['kernel-selection.json', f'linux-s9plus_{ver}-{rev}_arm64.deb',
             f'linux-s9plus-{ver}-r{int(rev)-1}.apk']
    run('gpg', '--batch', '--homedir', str(keyring), '--verify',
        str(directory / 'SHA256SUMS.asc'), str(directory / 'SHA256SUMS'))
    checksums = {}
    for line in (directory / 'SHA256SUMS').read_text().splitlines():
        item = re.fullmatch(r'([0-9a-f]{64})  \./([^/]+)', line)
        if not item or item.group(2) in checksums:
            raise ValueError(f'Invalid checksum entry in {tag}')
        checksums[item.group(2)] = item.group(1)
    for name in names:
        data = (directory / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != checksums.get(name):
            raise ValueError(f'Checksum mismatch: {tag}/{name}')
    selection = json.loads((directory / names[0]).read_text())
    if selection.get('version') != ver or selection.get('revision') != int(rev):
        raise ValueError(f'Selection does not match release tag {tag}')
    return names, selection


def main():
    repository = os.environ['REPOSITORY']
    raw = subprocess.check_output(['gh', 'api', '--paginate', '--slurp',
                                   f'/repos/{repository}/releases?per_page=100'], text=True)
    releases = [r for page in json.loads(raw) for r in page
                if not r['draft'] and not r['prerelease'] and TAG.fullmatch(r['tag_name'])]
    releases.sort(key=lambda r: version(r['tag_name']))
    if not releases:
        raise ValueError('No published supported kernel releases')
    requested = os.environ.get('RELEASE_TAG', '')
    if requested and requested not in [r['tag_name'] for r in releases]:
        raise ValueError(f'Requested release not published: {requested}')
    out = ROOT / 'dist' / 'packages'
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError('dist/packages must be empty')
    rows = []
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        keyring = temp / 'gnupg'
        keyring.mkdir(mode=0o700)
        run('gpg', '--batch', '--homedir', str(keyring), '--import', str(ROOT / 'keys/archive.asc'))
        for release in releases:
            tag = release['tag_name']
            directory = temp / tag
            directory.mkdir()
            run('gh', 'release', 'download', tag, '--repo', repository, '--dir', str(directory),
                '--pattern', 'SHA256SUMS', '--pattern', 'SHA256SUMS.asc',
                '--pattern', 'kernel-selection.json', '--pattern', '*.deb', '--pattern', '*.apk')
            names, selection = verify_release(directory, tag, keyring)
            for name in names[1:]:
                (out / name).write_bytes((directory / name).read_bytes())
            rows.append((tag, names[1], names[2]))
        (ROOT / 'dist/kernel-selection.json').write_text(json.dumps(selection, indent=2) + '\n')
    links = []
    for tag, deb, apk in reversed(rows):
        links.append(f'<li><a href="https://github.com/{html.escape(repository, quote=True)}/releases/tag/{html.escape(tag, quote=True)}">{html.escape(tag)}</a> — <a href="apt/pool/{html.escape(deb, quote=True)}">Debian</a> · <a href="apk/aarch64/{html.escape(apk, quote=True)}">Alpine</a></li>')
    page = '''<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Galaxy S9+ kernels</title><style> :root{color-scheme:light dark} body{font:1rem/1.6 system-ui,sans-serif;max-width:48rem;margin:3rem auto;padding:0 1rem} a{color:light-dark(#0645ad,#90bfff)} li{margin:.5rem 0} </style>
<h1>Galaxy S9+ kernels</h1><p>Signed packages for Debian and postmarketOS.</p><ul>''' + ''.join(links) + '''</ul><p><a href="keys/archive.asc">APT signing key</a> · <a href="keys/s9plus.rsa.pub">APK signing key</a> · <a href="https://github.com/moooozi/galaxy-s9plus-kernel">Source and documentation</a></p></html>\n'''
    (ROOT / 'dist/index.html').write_text(page)


if __name__ == '__main__':
    main()
