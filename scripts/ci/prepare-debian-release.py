#!/usr/bin/env python3
"""Decide whether a Debian kernel source selection needs a new release.

The selector never downgrades a published Debian source version and never
replaces an existing tag. A Debian packaging revision above -1 increments the
local revision for the same upstream version, keeping tag and package versions
unique without editing release-policy.json. New upstream patch versions use
release-policy.json's package_revision.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.request

REPO = Path(__file__).resolve().parents[2]
SOURCE_VERSION = re.compile(r'^([0-9]+\.[0-9]+\.[0-9]+)-([0-9]+)$')


def source_key(source_version):
    match = SOURCE_VERSION.fullmatch(str(source_version))
    if not match:
        raise ValueError(f'Unsupported Debian source version: {source_version}')
    return tuple(int(part) for part in match.group(1).split('.')) + (
        int(match.group(2)),)


def release_source_version(metadata):
    if metadata.get('debian_source_version'):
        return metadata['debian_source_version']
    packaging = metadata.get('debian_packaging', '')
    match = re.fullmatch(r'linux_(.+?)\.debian\.tar\.xz', packaging)
    if match:
        return match.group(1)
    raise ValueError('Published release metadata has no Debian source version')


def decide(selection, policy_revision, revision_input='', latest_source_version=None,
           existing_source_version=None, existing_draft=False):
    """Return the release decision for a resolved Debian source selection."""
    if not isinstance(policy_revision, int) or policy_revision < 1:
        raise ValueError('package_revision must be positive')
    source_version = selection['source_version']
    match = SOURCE_VERSION.fullmatch(str(source_version))
    if not match:
        raise ValueError(f'Unsupported Debian source version: {source_version}')
    upstream_version, debian_revision = match.groups()
    if selection['upstream_version'] != upstream_version \
            or selection['debian_revision'] != debian_revision:
        raise ValueError('Debian source selection fields disagree')
    if revision_input:
        if not re.fullmatch(r'[1-9][0-9]*', str(revision_input)):
            raise ValueError(f'invalid kernel revision: {revision_input}')
        revision = int(revision_input)
    else:
        # Debian -1 uses policy_revision; later Debian packaging revisions of the
        # same upstream version get distinct local revisions automatically.
        revision = policy_revision + int(debian_revision) - 1
    tag = f'v{upstream_version}-r{revision}'
    decision = {
        'source_version': source_version,
        'upstream_version': upstream_version,
        'debian_revision': int(debian_revision),
        'revision': revision,
        'tag': tag,
    }
    if existing_draft:
        raise RuntimeError(f'{tag} is an incomplete draft; inspect and recover it before retrying')
    if latest_source_version is not None:
        if source_key(source_version) < source_key(latest_source_version):
            raise ValueError(
                f'Refusing to downgrade Debian source {latest_source_version} '
                f'to {source_version}')
    if existing_source_version is not None:
        if existing_source_version == source_version:
            decision['build'] = False
            decision['reason'] = 'already released'
            return decision
        raise RuntimeError(
            f'{tag} already exists for Debian source {existing_source_version}, '
            f'not {source_version}; bump or clear the explicit revision')
    decision['build'] = True
    decision['reason'] = 'new Debian source release' if latest_source_version is None else (
        'new Debian source version' if source_key(source_version) >
        source_key(latest_source_version) else 'new local revision')
    return decision


def github_get(path):
    headers = {'Accept': 'application/vnd.github+json',
               'User-Agent': 's9plus-kernel-ci'}
    if os.environ.get('GH_TOKEN'):
        headers['Authorization'] = 'Bearer ' + os.environ['GH_TOKEN']
    request = urllib.request.Request(
        'https://api.github.com/repos/' + os.environ['REPOSITORY'] + path,
        headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def download_asset(url):
    # Release assets are public; do not forward the API token to storage hosts.
    request = urllib.request.Request(
        url, headers={'Accept': 'application/octet-stream',
                      'User-Agent': 's9plus-kernel-ci'})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def release_metadata(release):
    if release is None:
        return None
    for asset in release.get('assets', []):
        if asset.get('name') == 'release.json':
            return json.loads(download_asset(asset['browser_download_url']))
    raise ValueError(f"Release {release.get('tag_name', '?')} has no release.json asset")


def write_outputs(path, values):
    with open(path, 'a') as output:
        for key, value in values.items():
            output.write(f'{key}={value}\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('selection', type=Path)
    parser.add_argument('--policy', type=Path, default=REPO / 'release-policy.json')
    parser.add_argument('--revision', default='')
    parser.add_argument('--output', type=Path, default=Path('dist/kernel-selection.json'))
    args = parser.parse_args()
    selection = json.loads(args.selection.read_text())
    policy = json.loads(args.policy.read_text())
    revision_input = args.revision or os.environ.get('REVISION_INPUT', '')
    latest = github_get('/releases/latest')
    try:
        latest_metadata = release_metadata(latest)
        latest_source = (release_source_version(latest_metadata)
                         if latest_metadata is not None else None)
    except ValueError as error:
        # Without source metadata the downgrade floor is unknown; stop safely.
        if latest is None:
            latest_source = None
        else:
            raise RuntimeError(f'Cannot determine latest published Debian source: {error}')
    # Determine the candidate tag before querying an existing release by tag.
    probe = decide(selection, policy['package_revision'], revision_input)
    existing = github_get('/releases/tags/' + probe['tag'])
    if github_get('/git/ref/tags/' + probe['tag']) is not None and existing is None:
        raise RuntimeError(
            f"Tag {probe['tag']} exists without a GitHub release; inspect before retrying")
    existing_draft = bool(existing and existing.get('draft'))
    existing_source = None
    if existing is not None and not existing_draft:
        existing_source = release_source_version(release_metadata(existing))
    decision = decide(
        selection,
        policy['package_revision'],
        revision_input=revision_input,
        latest_source_version=latest_source,
        existing_source_version=existing_source,
        existing_draft=existing_draft)
    record = {'selection': selection, **decision}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(record, indent=2) + '\n')
    outputs = {
        'build': str(decision['build']).lower(),
        'tag': decision['tag'],
        'revision': str(decision['revision']),
        'source_version': selection['source_version'],
        'upstream_version': selection['upstream_version'],
        'orig_url': selection['orig']['url'],
        'orig_name': selection['orig']['filename'],
        'orig_sha256': selection['orig']['sha256'],
        'debian_url': selection['debian_tar']['url'],
        'debian_name': selection['debian_tar']['filename'],
        'debian_sha256': selection['debian_tar']['sha256'],
    }
    if os.environ.get('GITHUB_OUTPUT'):
        write_outputs(os.environ['GITHUB_OUTPUT'], outputs)
    print(f"{decision['tag']} ({selection['source_version']}): "
          f"{'building' if decision['build'] else 'skipping'}")
    print(decision['reason'])
    if not decision['build']:
        return
    print(json.dumps(decision, indent=2), file=sys.stderr)


if __name__ == '__main__':
    main()
