"""Validate Debian 7.3.x source resolution and signed index parsing."""
import importlib.util
from pathlib import Path
import unittest

RESOLVER = Path(__file__).resolve().parents[1] / 'resolve-debian-release.py'
spec = importlib.util.spec_from_file_location('resolve_debian_release', RESOLVER)
resolver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(resolver)

HASH = {letter: letter * 64 for letter in 'abcdef0123456789'}


def stanza(version, upstream=None, package='linux', directory='pool/main/l/linux',
           include_orig=True, include_debian=True, suffix=''):
    upstream = upstream or version.split('-')[0]
    lines = [f'Package: {package}', f'Version: {version}',
             f'Directory: {directory}', 'Checksums-Sha256:']
    if include_orig:
        lines.append(f' {HASH["a"]} 100 linux_{upstream}.orig.tar.xz')
    if include_debian:
        lines.append(f' {HASH["b"]} 200 linux_{version}{suffix}.debian.tar.xz')
    return '\n'.join(lines)


def sources(*stanzas, separator='\n\n'):
    return separator.join(stanzas) + '\n\n'


class DebianSourceSelection(unittest.TestCase):
    def test_numeric_patch_order(self):
        text = sources(stanza('7.3.9-1'), stanza('7.3.10-1'))
        selected = resolver.parse_sources(text, '7.3')
        self.assertEqual(selected['source_version'], '7.3.10-1')
        self.assertEqual(selected['upstream_version'], '7.3.10')
        self.assertEqual(selected['debian_revision'], '1')

    def test_highest_debian_revision_wins(self):
        text = sources(stanza('7.3.10-1'), stanza('7.3.10-2'))
        self.assertEqual(resolver.parse_sources(text, '7.3')['source_version'], '7.3.10-2')

    def test_future_series_and_rc_are_ignored(self):
        text = sources(
            stanza('7.4~rc6-1~exp1', upstream='7.4~rc6'),
            stanza('7.3.11-1~exp1', upstream='7.3.11'),
            stanza('7.3.10-1~bpo13+1', upstream='7.3.10'),
            stanza('7.3.10-1'),
            stanza('7.2.12-1'))
        self.assertEqual(resolver.parse_sources(text, '7.3')['source_version'], '7.3.10-1')

    def test_no_supported_series_fails(self):
        text = sources(stanza('7.4-1'), stanza('7.3.1-1'))
        with self.assertRaisesRegex(ValueError, 'No Debian 7.3.x'):
            resolver.parse_sources(text.replace('7.3.1-1', '7.2.1-1'), '7.3')

    def test_missing_checksum_for_candidate_fails(self):
        text = sources(stanza('7.3.10-1', include_debian=False))
        with self.assertRaisesRegex(ValueError, 'lacks checksums'):
            resolver.parse_sources(text, '7.3')

    def test_other_packages_are_ignored(self):
        text = sources(stanza('7.3.10-1', package='linux-config'))
        with self.assertRaises(ValueError):
            resolver.parse_sources(text, '7.3')

    def test_source_urls_use_directory_and_verified_hashes(self):
        text = sources(stanza('7.3.10-1'))
        selected = resolver.parse_sources(text, '7.3', 'https://mirror.example/debian')
        self.assertEqual(selected['orig']['filename'], 'linux_7.3.10.orig.tar.xz')
        self.assertEqual(selected['orig']['url'],
                         'https://mirror.example/debian/pool/main/l/linux/linux_7.3.10.orig.tar.xz')
        self.assertEqual(selected['orig']['sha256'], HASH['a'])
        self.assertEqual(selected['debian_tar']['filename'],
                         'linux_7.3.10-1.debian.tar.xz')
        self.assertEqual(selected['debian_tar']['url'],
                         'https://mirror.example/debian/pool/main/l/linux/linux_7.3.10-1.debian.tar.xz')
        self.assertEqual(selected['debian_tar']['sha256'], HASH['b'])

    def test_unsafe_directory_is_rejected(self):
        text = sources(stanza('7.3.10-1', directory='pool/../../evil'))
        with self.assertRaisesRegex(ValueError, 'Unsafe Debian source directory'):
            resolver.parse_sources(text, '7.3')


class DebianSignedIndex(unittest.TestCase):
    def test_clear_signed_body_unescapes_dash_lines(self):
        data = ('-----BEGIN PGP SIGNED MESSAGE-----\nHash: SHA256\n\n'
                'Origin: Debian\n- --escaped\n-----BEGIN PGP SIGNATURE-----\n'
                'signature\n-----END PGP SIGNATURE-----\n').encode()
        self.assertEqual(resolver.signed_body(data),
                         'Origin: Debian\n--escaped\n')

    def test_release_hashes_extracts_sources_index(self):
        body = ('Origin: Debian\nSHA256:\n'
                ' ' + HASH['c'] + ' 1234 main/source/Sources.xz\n'
                ' ' + HASH['d'] + ' 4321 main/source/Sources.gz\n'
                'SHA512:\n'
                ' ' + HASH['e'] + ' 9999 main/source/Sources.xz\n')
        self.assertEqual(resolver.release_hashes(body), (HASH['c'], 1234))

    def test_missing_release_hash_fails(self):
        with self.assertRaisesRegex(ValueError, 'no SHA-256 entry'):
            resolver.release_hashes('Origin: Debian\nSHA256:\n')

    def test_archive_fetch_verifies_signed_index_and_source_hash(self):
        import lzma
        sources_text = sources(stanza('7.3.10-1'))
        compressed = lzma.compress(sources_text.encode())
        import hashlib
        digest = hashlib.sha256(compressed).hexdigest()
        body = ('Origin: Debian\nSHA256:\n'
                f' {digest} {len(compressed)} main/source/Sources.xz\n')
        inrelease = ('-----BEGIN PGP SIGNED MESSAGE-----\n\n' + body +
                     '-----BEGIN PGP SIGNATURE-----\nx\n-----END PGP SIGNATURE-----\n').encode()
        responses = {
            'https://mirror.example/dists/sid/InRelease': inrelease,
            'https://mirror.example/dists/sid/main/source/Sources.xz': compressed,
        }
        original_verify = resolver.verify_inrelease
        resolver.verify_inrelease = lambda data, keyring: resolver.signed_body(data)
        try:
            selected = resolver.resolve(
                'https://mirror.example', 'sid', '7.3', Path('/unused'),
                fetcher=lambda url: responses[url])
        finally:
            resolver.verify_inrelease = original_verify
        self.assertEqual(selected['source_version'], '7.3.10-1')
        self.assertEqual(selected['sources_index_sha256'], digest)

    def test_tampered_sources_index_is_rejected(self):
        responses = {
            'https://mirror.example/dists/sid/InRelease':
                b'-----BEGIN PGP SIGNED MESSAGE-----\n\nSHA256:\n ' +
                b'0' * 64 + b' 1 main/source/Sources.xz\n'
                b'-----BEGIN PGP SIGNATURE-----\nx\n-----END PGP SIGNATURE-----\n',
            'https://mirror.example/dists/sid/main/source/Sources.xz': b'tampered',
        }
        original_verify = resolver.verify_inrelease
        resolver.verify_inrelease = lambda data, keyring: resolver.signed_body(data)
        try:
            with self.assertRaisesRegex(ValueError, 'does not match'):
                resolver.resolve('https://mirror.example', 'sid', '7.3',
                                 Path('/unused'), fetcher=lambda url: responses[url])
        finally:
            resolver.verify_inrelease = original_verify


if __name__ == '__main__':
    unittest.main()
