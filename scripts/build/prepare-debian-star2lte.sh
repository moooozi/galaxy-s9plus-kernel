#!/bin/bash
# Prepare the verified Debian linux 7.3.10-1 source and patch series.
set -euo pipefail
original=${1:?Path to linux_7.3.10.orig.tar.xz}
packaging=${2:?Path to linux_7.3.10-1.debian.tar.xz}
destination=${3:?Path to a new source directory}
test ! -e "$destination"
printf '%s  %s\n' a45e2d74eb7657540f4a5a3c48364f4dfe609bb3342a60b52091821062cd39ea "$original" | sha256sum -c
printf '%s  %s\n' 3fe5f9eefaa5128780ddde083ac0aef2f1c53aa3ab7885c77665fb7ee2430093 "$packaging" | sha256sum -c
mkdir -p "$destination"
tar -xf "$original" --strip-components=1 -C "$destination"
tar -xf "$packaging" -C "$destination"
(cd "$destination" && QUILT_PATCHES=debian/patches quilt push -a)
