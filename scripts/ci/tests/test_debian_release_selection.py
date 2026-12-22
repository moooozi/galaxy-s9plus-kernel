"""Validate automatic Debian kernel release selection and no-downgrade rules."""
import importlib.util
from pathlib import Path
import unittest

PREPARE = Path(__file__).resolve().parents[1] / 'prepare-debian-release.py'
spec = importlib.util.spec_from_file_location('prepare_debian_release', PREPARE)
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)


def selection(source_version):
    upstream, debian_revision = source_version.split('-', 1)
    return {
        'source_version': source_version,
        'upstream_version': upstream,
        'debian_revision': debian_revision,
        'orig': {'filename': f'linux_{upstream}.orig.tar.xz', 'url': 'https://example/orig',
                 'sha256': 'a' * 64},
        'debian_tar': {'filename': f'linux_{source_version}.debian.tar.xz',
                       'url': 'https://example/debian', 'sha256': 'b' * 64},
    }


class ReleaseDecision(unittest.TestCase):
    def test_new_source_builds_with_policy_revision(self):
        decision = prepare.decide(selection('7.3.11-1'), 10)
        self.assertTrue(decision['build'])
        self.assertEqual(decision['revision'], 10)
        self.assertEqual(decision['tag'], 'v7.3.11-r10')

    def test_already_published_source_skips(self):
        decision = prepare.decide(
            selection('7.3.10-1'), 10,
            latest_source_version='7.3.10-1',
            existing_source_version='7.3.10-1')
        self.assertFalse(decision['build'])
        self.assertEqual(decision['reason'], 'already released')

    def test_newer_upstream_patch_builds(self):
        decision = prepare.decide(
            selection('7.3.11-1'), 10,
            latest_source_version='7.3.10-1')
        self.assertTrue(decision['build'])
        self.assertEqual(decision['tag'], 'v7.3.11-r10')
        self.assertEqual(decision['reason'], 'new Debian source version')

    def test_newer_debian_revision_gets_distinct_local_revision(self):
        decision = prepare.decide(
            selection('7.3.10-2'), 10,
            latest_source_version='7.3.10-1')
        self.assertTrue(decision['build'])
        self.assertEqual(decision['revision'], 11)
        self.assertEqual(decision['tag'], 'v7.3.10-r11')

    def test_explicit_revision_overrides_policy(self):
        decision = prepare.decide(selection('7.3.10-2'), 10, revision_input='17')
        self.assertEqual(decision['revision'], 17)
        self.assertEqual(decision['tag'], 'v7.3.10-r17')

    def test_downgrade_is_refused_even_with_existing_old_tag(self):
        with self.assertRaisesRegex(ValueError, 'Refusing to downgrade'):
            prepare.decide(
                selection('7.3.10-1'), 10,
                latest_source_version='7.3.11-1',
                existing_source_version='7.3.10-1')

    def test_existing_tag_for_different_source_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, 'already exists'):
            prepare.decide(
                selection('7.3.10-2'), 10,
                existing_source_version='7.3.10-1')

    def test_incomplete_draft_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, 'incomplete draft'):
            prepare.decide(selection('7.3.10-1'), 10, existing_draft=True)

    def test_invalid_revision_and_policy_are_rejected(self):
        with self.assertRaises(ValueError):
            prepare.decide(selection('7.3.10-1'), 0)
        with self.assertRaises(ValueError):
            prepare.decide(selection('7.3.10-1'), 10, revision_input='0')

    def test_release_source_version_supports_new_and_legacy_metadata(self):
        self.assertEqual(prepare.release_source_version(
            {'debian_source_version': '7.3.11-1'}), '7.3.11-1')
        self.assertEqual(prepare.release_source_version(
            {'debian_packaging': 'linux_7.3.10-1.debian.tar.xz'}), '7.3.10-1')
        with self.assertRaises(ValueError):
            prepare.release_source_version({'version': '7.3.10'})

    def test_source_version_numeric_order(self):
        self.assertLess(prepare.source_key('7.3.9-1'), prepare.source_key('7.3.10-1'))
        self.assertLess(prepare.source_key('7.3.10-1'), prepare.source_key('7.3.10-2'))


if __name__ == '__main__':
    unittest.main()
