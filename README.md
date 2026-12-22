# star2lte Debian kernel

Kernel and uniLoader integration for Samsung star2lte (SM-G965F). The active
work moves the kernel to Debian sources and Debian's arm64 configuration.
Previous signed Debian packages and releases remain available during the
transition. No new APK packages are built or published.

The old automated release and repository publication pipelines have been
retired while the Debian-source replacement is developed and verified. Do not
assume that existing packages or repositories deliver the trial kernel.
The on-device BOOT updater retains and verifies a full BOOT backup and matching
modules before writing. Recovery still requires a usable TWRP installation.

## Battery preservation

The charger exposes standard power-supply `charge_control_start_threshold` and
`charge_control_end_threshold` attributes. Stop `100` disables preservation and
retains the existing charging policy. While preservation is enabled, missing or
invalid gauge capacity inhibits charging. The worker samples every two seconds;
this is a capacity-based software policy, not a hardware safety/termination
substitute. Bus failures are reported and retried; a failed write cannot
provide a guaranteed hardware stop. Existing voltage/current settings are not
increased. Manual `inhibit-charge` remains in force until `auto` is requested.

```
sudo s9plus-battery-preservation --stop 80 --start 78
sudo s9plus-battery-preservation --stop 65  # resume defaults to 63
sudo s9plus-battery-preservation --stop 100 # disable preservation
s9plus-battery-preservation               # show current thresholds
```

The tool saves `/etc/s9plus/battery-preservation.json`; the image enables the
service that reapplies it at boot. A desktop power tool can also write the
standard sysfs thresholds, but direct writes alone are volatile. A kernel update
retains the saved file. A fresh image provides its own saved defaults; package updates leave that file intact.
The old temporary 80% test on the Ubuntu validation phone is separate and is
not included here.

## Quiet startup

The S9+ uniLoader configuration prints only errors and preserves firmware
framebuffer contents until a message needs the console. Its initialization,
relocation, cache maintenance and charger-mode handoff remain intact. Linux uses
`quiet splash loglevel=4 systemd.show_status=false systemd.log_target=journal-or-kmsg`;
errors remain visible and normal messages stay available in the kernel/journal
logs. The small framebuffer console logo is suppressed. S-Boot's own display
and warnings are outside this configuration. Bundles include `loader.config`
with a manifest hash so the actual compiled loader settings can be inspected.
The matching userspace splash/theme settings are shipped separately by images.

## Build and validate

See the [Debian arm64 kernel baseline](DEBIAN-KERNEL-BASELINE.md) for the
release config comparison and the dual-stack UFW smoke test.

```sh
python3 scripts/ci/check-source.py
```

For the local Debian 7.3.10-1 trial, prepare the checksum-pinned Debian source
and patch series with `scripts/build/prepare-debian-star2lte.sh` in an
environment with `quilt`. Then run `scripts/build/build-debian-star2lte.sh`
in the ARM64 cross-build environment, setting `SOURCE`, `BUILD`, `BUSYBOX` and
`REVISION` to the prepared source, build directory, static ARM64 BusyBox and
positive local revision. The builder layers `src/configs/star2lte-debian.config`
over Debian's common and arm64 configuration, compiles the Image and DTB, and
installs matching in-tree and external modules. `package-debian-trial.sh`
creates a guarded BOOT bundle; it is not a signed Debian package.

The trial currently disables debug information to fit local disk space, keeps
`/dev/mem` recovery access, and uses the previously tested 48-bit virtual
address layout. These are explicit choices requiring further review. Debian's
module compression remains enabled.

## Release

The `Debian kernel release` workflow is a manual `workflow_dispatch` with an
optional revision (empty uses `release-policy.json`) and a publish input. It
prepares the checksum-pinned Debian 7.3.10-1 source, builds
`7.3.10-r<revision>` with the star2lte port, packages the uniLoader BOOT bundle
and Debian flavour packages, and when publishing signs a GitHub Release and
updates the signed APT repository on GitHub Pages. Debian source archives and
ccache are cached between runs. Automatic tracking of new Debian source or
security releases is not implemented yet; the pinned source version and patch
archive hashes are updated manually.

The parent port's [hardware validation](https://github.com/moooozi/galaxy-s9plus-mainline-linux/blob/kernel-driver-integration-20261112/docs/driver-validation-2026-11-12.md)
is for kernel 7.3.1, CPUs2/3 idle, guarded sensor startup and bounded audio
recovery. The new shared 7.3.4 kernel and the preservation worker need their own device
trial. Wider CPU/SoC idle, system suspend, camera, cellular/call audio and
microphones remain unsupported or unvalidated. The development driver makes C2
available for CPUs 2 and 3 after its hardware timer and idle driver initialize.
A locally built 7.3.10 test kernel booted on the S9+ and passed pinned wakeup
and idle-counter tests over multiple boots; long-term stability is not yet
established. For recovery,
`s9plus_cpuidle.cpus=0` on the kernel command line disables the driver (not
yet boot-tested), or restore the previous BOOT image from TWRP.

Driver/firmware/loader licenses and provenance remain in `THIRD-PARTY.md`,
individual source headers and the corresponding source release assets.

