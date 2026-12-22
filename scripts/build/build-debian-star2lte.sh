#!/bin/bash
# Build a prepared Debian linux source tree with the star2lte port.
set -euo pipefail
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
source=${SOURCE:?Set SOURCE to the Debian source tree with its patches applied}
work=${BUILD:?Set BUILD to a fresh build directory}
busybox=${BUSYBOX:?Set BUSYBOX to a static arm64 BusyBox executable}
revision=${REVISION:?Set REVISION to a positive local kernel revision}
kernel_version=${KERNEL_VERSION:?Set KERNEL_VERSION to the expected upstream kernel version}
[[ "$revision" =~ ^[1-9][0-9]*$ ]]
[[ "$kernel_version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
test -s "$source/.pc/applied-patches"
test -f "$source/debian/config/arm64/config"
export ARCH=arm64
case "$(uname -m)" in
    aarch64|arm64) export CROSS_COMPILE="${CROSS_COMPILE-}" ;;
    *) export CROSS_COMPILE="${CROSS_COMPILE:-aarch64-linux-gnu-}" ;;
esac
# Allow ccache or another compiler wrapper in CI without changing the toolchain.
cc=${CC:-${CROSS_COMPILE}gcc}
host_cc=${HOSTCC:-gcc}
read -r -a cc_command <<< "$cc"
read -r -a host_cc_command <<< "$host_cc"

BUILD="$work" bash "$repo/scripts/build/apply_drivers.sh" "$source"
python3 "$repo/experiments/bluetooth/patch-btbcm-s9plus.py" "$source"
python3 "$repo/experiments/cpuidle/verify-suspend-hash.py" "$source"
install -m 644 "$repo/src/mainline-dts/exynos9810-star2lte.dts" "$source/arch/arm64/boot/dts/exynos/"
for device in UFS GPU DECON WLAN; do
    sed -i "s@status = \"disabled\"; /\* $device-STATUS \*/@status = \"okay\";@" \
        "$source/arch/arm64/boot/dts/exynos/exynos9810-star2lte.dts"
done

mkdir -p "$work/out" "$work/initramfs/bin" "$work/initramfs/dev" "$work/firmware/brcm"
install -m 755 "$busybox" "$work/initramfs/bin/busybox"
runner=("$work/initramfs/bin/busybox")
case "$(uname -m)" in aarch64|arm64) ;; *) runner=(qemu-aarch64-static "${runner[@]}");; esac
for applet in $("${runner[@]}" --list); do
    [ "$applet" = busybox ] || ln -sfn busybox "$work/initramfs/bin/$applet"
done
install -m 755 "$repo/device/mainline-init-boot" "$work/initramfs/init"
install -m 755 "$repo/device/mainline-extra-probe" "$work/initramfs/extra-probe"
cat > "$work/initramfs-nodes.list" <<'EOF'
nod /dev/console 0600 0 0 c 5 1
nod /dev/null 0666 0 0 c 1 3
nod /dev/kmsg 0600 0 0 c 1 11
nod /dev/mem 0600 0 0 c 1 1
EOF
cp "$repo/firmware/bcmdhd_sta.bin_b2" "$work/firmware/brcm/brcmfmac4361-pcie.bin"
cp "$repo/firmware/nvram.txt_r02a_b2" "$work/firmware/brcm/brcmfmac4361-pcie.txt"
cp "$repo/firmware/bcmdhd_clm.blob" "$work/firmware/brcm/brcmfmac4361-pcie.clm_blob"
cp "$repo/firmware/"regulatory.db* "$work/firmware/"
sed -i 's/\r$//' "$work/firmware/brcm/brcmfmac4361-pcie.txt"

if [ ! -f "$work/out/.config" ]; then
    (cd "$source" && scripts/kconfig/merge_config.sh -m -O "$work/out" \
        debian/config/config debian/config/arm64/config "$repo/src/configs/star2lte-debian.config")
else
    (cd "$source" && scripts/kconfig/merge_config.sh -m -O "$work/out" \
        "$work/out/.config" "$repo/src/configs/star2lte-debian.config")
fi
"$source/scripts/config" --file "$work/out/.config" \
    --set-str LOCALVERSION "-r$revision" -d LOCALVERSION_AUTO \
    --set-str INITRAMFS_SOURCE "$work/initramfs $work/initramfs-nodes.list" \
    --set-str EXTRA_FIRMWARE_DIR "$work/firmware"
make -C "$source" O="$work/out" CC="$cc" HOSTCC="$host_cc" olddefconfig
make -C "$source" O="$work/out" CC="$cc" HOSTCC="$host_cc" prepare
python3 "$repo/scripts/ci/check-config.py" "$work/out/.config"
test "$(make -s -C "$source" O="$work/out" kernelrelease)" = "$kernel_version-r$revision"
make -C "$source" O="$work/out" CC="$cc" HOSTCC="$host_cc" -j"${BUILD_JOBS:-4}" \
    Image exynos/exynos9810-star2lte.dtb modules
make -C "$source" O="$work/out" CC="$cc" HOSTCC="$host_cc" \
    INSTALL_MOD_PATH="$work/installed" modules_install
for kind in audio bluetooth sensors; do
    mkdir -p "$work/$kind-driver"
    cp -a "$repo/experiments/$kind/driver/." "$work/$kind-driver/"
    make -C "$source" O="$work/out" CC="$cc" HOSTCC="$host_cc" \
        M="$work/$kind-driver" -j"${BUILD_JOBS:-4}" modules
done
mkdir -p "$work/sensors-compat"
"${cc_command[@]}" -shared -nostdlib -fPIC -Wl,-soname,libwakelock-no-suspend.so \
    -o "$work/sensors-compat/libwakelock-no-suspend.so" \
    "$repo/experiments/sensors/compat/wakelock-no-suspend.c"
echo 'DEBIAN_STAR2LTE_BUILD_OK'
