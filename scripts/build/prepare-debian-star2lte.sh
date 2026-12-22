#!/bin/bash
# Prepare the verified Debian linux source and patch series for star2lte.
set -euo pipefail
original=${1:?Path to the verified orig.tar.xz archive}
packaging=${2:?Path to the verified debian.tar.xz handset source package}
destination=${3:?Path to a new source directory}
orig_sha256=${DEBIAN_ORIG_SHA256:?Set DEBIAN_ORIG_SHA256 to the verified source archive hash}
packaging_sha256=${DEBIAN_PACKAGING_SHA256:?Set DEBIAN_PACKAGING_SHA256 to the verified packaging hash}
test ! -e "$destination"
printf '%s  %s\n' "$orig_sha256" "$original" | sha256sum -c
printf '%s  %s\n' "$packaging_sha256" "$packaging" | sha256sum -c
mkdir -p "$destination"
tar -xf "$original" --strip-components=1 -C "$destination"
tar -xf "$packaging" -C "$destination"
(cd "$destination" && QUILT_PATCHES=debian/patches quilt push -a)
