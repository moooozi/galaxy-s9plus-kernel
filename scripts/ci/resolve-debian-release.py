#!/usr/bin/env python3
"""Resolve the newest 7.3.x Debian linux source from a signed Debian archive.

The archive index is verified with the Debian archive keyring before any
version or checksum from it is trusted. Automatic series upgrades are disabled:
the tracked series comes from release-policy.json and is only changed on review.
"""
import argparse
import hashlib
import json
import lzma
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.request

REPO = Path(__file__).resolve().parents[2]
DEFAULT_ARCHIVE = 'https://deb.debian.org/debian'
DEFAULT_KEYRING = '/usr/share/keyrings/debian-archive-keyring.gpg'
SOURCES_PATH = 'main/source/Sources.xz'


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def signed_body(data):
    """Return the dash-unescaped text of a clearsigned Debian InRelease file."""
    lines = data.decode('utf-8').splitlines()
    if not lines or lines[0] != '-----BEGIN PGP SIGNED MESSAGE-----':
        raise ValueError('Not a clearsigned Debian release file')
    index = 1
    while index < len(lines) and lines[index] != '':
        index += 1
    if index == len(lines):
        raise ValueError('Clearsigned release file has no headers terminator')
    index += 1
    body = []
    while index < len(lines) and lines[index] != '-----BEGIN PGP SIGNATURE-----':
        line = lines[index]
        body.append(line[2:] if line.startswith('- ') else line)
        index += 1
    if index == len(lines):
        raise ValueError('Clearsigned release file has no signature block')
    return '\n'.join(body) + '\n'


def verify_inrelease(data, keyring):
    """Verify the Debian archive signature and return the signed text."""
    with tempfile.TemporaryDirectory(prefix='s9plus-debian-inrelease-') as temp:
        path = Path(temp) / 'InRelease'
        path.write_bytes(data)
        result = subprocess.run(
            ['gpgv', '--keyring', str(keyring), str(path)],
            capture_output=True, text=True)
        if result.returncode != 0:
            raise ValueError('Debian InRelease signature verification failed: ' +
                             result.stderr.strip())
    return signed_body(data)


def release_hashes(body, path=SOURCES_PATH):
    """Extract (SHA-256, size) for path from a signed Release/InRelease body."""
    in_sha256 = False
    for line in body.splitlines():
        stripped = line.strip()
        if stripped == 'SHA256:':
            in_sha256 = True
            continue
        if not in_sha256:
            continue
        if line and not line[0].isspace():
            break
        fields = line.split()
        if len(fields) == 3 and re.fullmatch(r'[0-9a-f]{64}', fields[0]) \
                and fields[1].isdigit() and fields[2] == path:
            return fields[0], int(fields[1])
    raise ValueError(f'Signed Debian release has no SHA-256 entry for {path}')


def parse_stanza(lines):
    fields = {}
    key = None
    for line in lines:
        if line[:1].isspace() and key is not None:
            fields[key].append(line.strip())
        elif ':' in line:
            key, value = line.split(':', 1)
            fields[key] = [value.lstrip()] if value.strip() else []
    return fields


def parse_sources(text, series, archive=DEFAULT_ARCHIVE):
    """Select the newest Debian source version in the configured 7.3.x series."""
    if not re.fullmatch(r'[0-9]+\.[0-9]+', series):
        raise ValueError(f'Unsupported kernel series: {series}')
    version_pattern = re.compile(
        r'^' + re.escape(series) + r'\.([0-9]+)-([0-9]+)$')
    candidates = []
    stanza = []
    for line in text.splitlines() + ['']:
        if line:
            stanza.append(line)
            continue
        if stanza:
            fields = parse_stanza(stanza)
            if fields.get('Package') == ['linux']:
                version = fields.get('Version', [''])[0]
                match = version_pattern.fullmatch(version)
                if match:
                    patch, debian_revision = match.groups()
                    directory = fields.get('Directory', [''])[0]
                    if (not re.fullmatch(r'[A-Za-z0-9._/-]+', directory)
                            or '..' in Path(directory).parts):
                        raise ValueError(f'Unsafe Debian source directory: {directory!r}')
                    checksums = {}
                    for entry in fields.get('Checksums-Sha256', []):
                        parts = entry.split()
                        if len(parts) == 3 and re.fullmatch(r'[0-9a-f]{64}', parts[0]) \
                                and parts[1].isdigit():
                            checksums[parts[2]] = parts[0]
                    upstream = f'{series}.{patch}'
                    source_version = f'{upstream}-{debian_revision}'
                    orig_name = f'linux_{upstream}.orig.tar.xz'
                    debian_name = f'linux_{source_version}.debian.tar.xz'
                    missing = [name for name in (orig_name, debian_name)
                               if name not in checksums]
                    if missing:
                        raise ValueError(
                            f'Debian source {source_version} lacks checksums for: '
                            + ', '.join(missing))
                    base = archive.rstrip('/') + '/' + directory.lstrip('/')
                    candidates.append({
                        'series': series,
                        'source_version': source_version,
                        'upstream_version': upstream,
                        'debian_revision': debian_revision,
                        'suite_version': version,
                        'directory': directory,
                        'orig': {
                            'filename': orig_name,
                            'url': base + '/' + orig_name,
                            'sha256': checksums[orig_name],
                        },
                        'debian_tar': {
                            'filename': debian_name,
                            'url': base + '/' + debian_name,
                            'sha256': checksums[debian_name],
                        },
                    })
            stanza = []
    if not candidates:
        raise ValueError(f'No Debian {series}.x source release found; '
                         'automatic series upgrades are disabled')
    return max(candidates, key=lambda item: (
        tuple(int(part) for part in item['upstream_version'].split('.')),
        int(item['debian_revision'])))


def download(url):
    request = urllib.request.Request(url, headers={'User-Agent': 's9plus-kernel-ci'})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def resolve(archive, suite, series, keyring, fetcher=download):
    inrelease_url = f"{archive.rstrip('/')}/dists/{suite}/InRelease"
    inrelease = fetcher(inrelease_url)
    body = verify_inrelease(inrelease, keyring)
    expected_sha, expected_size = release_hashes(body)
    sources_url = f"{archive.rstrip('/')}/dists/{suite}/{SOURCES_PATH}"
    compressed = fetcher(sources_url)
    if len(compressed) != expected_size or sha256(compressed) != expected_sha:
        raise ValueError('Debian Sources index does not match its signed InRelease')
    text = lzma.decompress(compressed).decode('utf-8')
    selection = parse_sources(text, series, archive)
    if selection['source_version'] != selection['suite_version']:
        raise ValueError('Selected source version disagrees with Debian index')
    selection.update({
        'archive': archive,
        'suite': suite,
        'keyring': str(keyring),
        'inrelease_sha256': sha256(inrelease),
        'sources_index_sha256': expected_sha,
    })
    return selection


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--policy', type=Path, default=REPO / 'release-policy.json')
    parser.add_argument('--keyring', type=Path, default=Path(DEFAULT_KEYRING))
    args = parser.parse_args()
    policy = json.loads(args.policy.read_text())
    selection = resolve(
        policy.get('archive', DEFAULT_ARCHIVE),
        policy.get('suite', 'sid'),
        policy['series'],
        args.keyring)
    print(json.dumps(selection, indent=2))


if __name__ == '__main__':
    main()
