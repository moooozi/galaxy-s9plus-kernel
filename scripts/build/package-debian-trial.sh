#!/bin/bash
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
work=${BUILD:?Set BUILD to the completed build directory}
revision=${REVISION:?Set REVISION to the build revision}
kernel_version=${KERNEL_VERSION:?Set KERNEL_VERSION to the upstream kernel version}
source_version=${DEBIAN_SOURCE_VERSION:?Set DEBIAN_SOURCE_VERSION to the Debian source version}
orig_sha256=${DEBIAN_ORIG_SHA256:?Set DEBIAN_ORIG_SHA256 to the verified orig archive hash}
packaging_sha256=${DEBIAN_PACKAGING_SHA256:?Set DEBIAN_PACKAGING_SHA256 to the verified packaging hash}
[[ "$revision" =~ ^[1-9][0-9]*$ ]]
[[ "$kernel_version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
[[ "$source_version" =~ ^"$kernel_version"-[0-9]+$ ]]
[[ "$orig_sha256" =~ ^[0-9a-f]{64}$ ]]
[[ "$packaging_sha256" =~ ^[0-9a-f]{64}$ ]]
release=$kernel_version-r$revision
out=$work/out
installed=$work/installed/lib/modules/$release
destination=${DESTINATION:?Set DESTINATION to a new output directory}
mkdir -p "$destination"
reference=${TWRP_IMG:?set TWRP_IMG to the verified star2lte template}
test "$(cat "$out/include/config/kernel.release")" = "$release"
echo "5b5d2290940203316024a94581107ffad17670bb2f596fd27ef483d3d2685994  $reference" | sha256sum -c

stage=$(mktemp -d "$destination/.package.XXXXXXXX")
trap 'rm -rf "$stage"' EXIT
pack=$stage/pack
bundle=$stage/boot-candidate
module_tree=$bundle/modules/$release
mkdir -p "$pack/scripts/build" "$pack/bootloader" "$bundle" "$module_tree"
cp "$repo/scripts/build/"{env.sh,boot_parts.py,build_uniloader.sh,mkboot.py,mkdtbh.py,pack_uniloader.sh,stage_uniloader_inputs.py} "$pack/scripts/build/"
ln -s "$repo/bootloader/uniLoader" "$pack/bootloader/uniLoader"

python3 - "$out/arch/arm64/boot/Image" "$pack/Image" "$pack/ramdisk.gz" <<'PY'
import gzip
from pathlib import Path
import struct
import sys

image = bytearray(Path(sys.argv[1]).read_bytes())
assert image[56:60] == b"ARM\x64"
struct.pack_into("<Q", image, 8, 0x80000)
Path(sys.argv[2]).write_bytes(image)
Path(sys.argv[3]).write_bytes(gzip.compress(b"", mtime=0))
PY
python3 "$pack/scripts/build/mkdtbh.py" -s 2048 -o "$pack/dt.img" \
    "$out/arch/arm64/boot/dts/exynos/exynos9810-star2lte.dtb"
python3 "$pack/scripts/build/mkboot.py" --kernel "$pack/Image" --dt "$pack/dt.img" \
    --ramdisk "$pack/ramdisk.gz" --cmdline console=tty0 -o "$pack/boot.img"
BUILD="$work" TWRP_IMG="$reference" bash "$pack/scripts/build/pack_uniloader.sh" \
    "$pack/boot.img" boot-s9plus.img
cp "$pack/dist/uniloader/boot-s9plus.img" "$bundle/"
cp "$pack/dist/uniloader/boot-s9plus.img.loader.config" "$bundle/loader.config"
cp "$out/.config" "$bundle/kernel.config"
test -s "$work/sensors-compat/libwakelock-no-suspend.so"
cp "$work/sensors-compat/libwakelock-no-suspend.so" "$bundle/"
grep -Fx CONFIG_EXYNOS9810_KASLR_SEED=y "$bundle/loader.config"

cp -a "$installed/kernel" "$module_tree/"
cp "$installed/"{modules.builtin,modules.builtin.modinfo,modules.order} "$module_tree/"
install -Dm644 "$work/audio-driver/snd-zrn-abox.ko" "$module_tree/extra/s9plus-audio/snd-zrn-abox.ko"
install -Dm644 "$work/bluetooth-driver/zrn-bt.ko" "$module_tree/extra/s9plus-bluetooth/zrn-bt.ko"
install -Dm644 "$work/sensors-driver/zrn-bbd.ko" "$module_tree/extra/s9plus-sensors/zrn-bbd.ko"
install -Dm644 "$work/sensors-driver/s9plus-sensor-iio.ko" "$module_tree/extra/s9plus-sensors/s9plus-sensor-iio.ko"
(
    cd "$module_tree"
    find extra -name '*.ko' -type f | sort >> modules.order
)
mkdir -p "$stage/depmod/usr/lib"
ln -s usr/lib "$stage/depmod/lib"
ln -s "$bundle/modules" "$stage/depmod/usr/lib/modules"
depmod -e -F "$out/System.map" -b "$stage/depmod" "$release" 2> "$stage/depmod.log"
test ! -s "$stage/depmod.log" || { cat "$stage/depmod.log"; exit 1; }
# Debian flavour packaging consumes the shared archive layout.
python3 - "$module_tree" "$release" "$bundle/modules.tar.gz" <<'PY'
import sys
import tarfile
from pathlib import Path

tree, release, output = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
with tarfile.open(output, 'w:gz') as archive:
    for path in sorted(p for p in tree.rglob('*') if p.is_file()):
        info = archive.gettarinfo(str(path), 'usr/lib/modules/' + release + '/' + str(path.relative_to(tree)))
        info.uid = info.gid = 0
        info.uname = info.gname = 'root'
        with path.open('rb') as stream:
            archive.addfile(info, stream)
PY

port_commit=$(git -c safe.directory="$repo" -C "$repo" rev-parse HEAD)
port_dirty=$(git -c safe.directory="$repo" -C "$repo" status --porcelain)
python3 - "$bundle" "$release" "$repo/packaging/runtime/usr/libexec/s9plus-install-boot" \
    "$pack/dist/uniloader/boot-s9plus.img.inputs.json" "$port_commit" "$revision" "$port_dirty" \
    "$kernel_version" "$source_version" "$orig_sha256" "$packaging_sha256" <<'PY'
import json
from pathlib import Path
import runpy
import subprocess
import sys

bundle = Path(sys.argv[1])
release = sys.argv[2]
installer = runpy.run_path(sys.argv[3])
inputs = json.loads(Path(sys.argv[4]).read_text())
digest = installer["digest"]
tree = bundle / "modules" / release
modules = []
for path in sorted(p for p in tree.rglob("*") if p.is_file() and p.name.endswith((".ko", ".ko.xz", ".ko.zst"))):
    vermagic = subprocess.check_output(["modinfo", "-F", "vermagic", path], text=True).strip()
    if vermagic.split()[0] != release:
        raise ValueError(f"{path}: unexpected vermagic {vermagic}")
    relative = Path("usr/lib/modules") / release / path.relative_to(tree)
    modules.append({"path": str(relative), "sha256": digest(path), "vermagic": vermagic})
if len(modules) < 4:
    raise ValueError(f"Incomplete module set: found {len(modules)}")
manifest = {
    "variant": "unified",
    "version": sys.argv[8],
    "revision": int(sys.argv[6]),
    "release": release,
    "port_commit": sys.argv[5],
    "port_dirty": bool(sys.argv[7]),
    "cpuidle_policy": "kernel",
    "debian_source_version": sys.argv[9],
    "source_description": f"Debian linux {sys.argv[9]} with S9+ star2lte adaptations",
    "debian_orig_sha256": sys.argv[10],
    "debian_patch_archive_sha256": sys.argv[11],
    "boot_sha256": digest(bundle / "boot-s9plus.img"),
    "kernel_config_sha256": digest(bundle / "kernel.config"),
    "loader_config_sha256": digest(bundle / "loader.config"),
    "Image_sha256": inputs["Image_sha256"],
    "dtb_sha256": inputs["dtb_sha256"],
    "modules": modules,
}
(bundle / "kernel-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
installer["verify_candidate"](bundle)
installer["verify_modules"](manifest, tree)
print(f"Verified BOOT SHA-256 {manifest['boot_sha256']} and {len(modules)} modules")
PY

test ! -e "$destination/boot-candidate.tar.gz"
tar -C "$stage" -czf "$stage/boot-candidate.tar.gz" boot-candidate
mv "$stage/boot-candidate.tar.gz" "$destination/"
(cd "$destination" && sha256sum boot-candidate.tar.gz > SHA256SUMS)
