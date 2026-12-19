#!/usr/bin/env python3
"""Wait for the live Pages indexes to match the snapshot just deployed."""
import os
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request

owner, repository = os.environ['GITHUB_REPOSITORY'].split('/', 1)
base = f'https://{owner}.github.io/{repository}/'
paths = ('latest.json', 'apt/dists/stable/InRelease',
         'apt/dists/stable/main/binary-arm64/Packages', 'apk/aarch64/APKINDEX.tar.gz')
expected = {path: (Path('site') / path).read_bytes() for path in paths}
for attempt in range(12):
    try:
        for path in paths:
            request = urllib.request.Request(base + path + '?verify=' + str(time.time_ns()),
                                             headers={'Cache-Control': 'no-cache', 'User-Agent': 's9plus-deployment-check'})
            with urllib.request.urlopen(request, timeout=15) as response:
                if response.read() != expected[path]:
                    raise ValueError(f'Live {path} does not match deployed snapshot')
        print('Live package indexes match the deployed snapshot')
        break
    except (OSError, ValueError, urllib.error.URLError) as error:
        print(f'Waiting for Pages: {error}', flush=True)
        if attempt == 11:
            raise
        time.sleep(10)
