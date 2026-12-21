# Debian arm64 kernel baseline

The reference for Debian 13 is the generic 4 KiB arm64 flavour. This audit used Debian's `linux-config-6.12` package version `6.12.122-1` and its `config.arm64_none_arm64.xz`. The uncompressed config SHA-256 is `ede792dea2237947ab3c0e7351127a60b60ce5b3ec522d883c24d34820c35342`. The comparison used the signed S9+ package `linux-s9plus 7.3.10-6`. Its packaged config matched the phone's `/proc/config.gz` after decompression. Both package hashes were checked against signed APT indexes.

## Findings

| Area | Published r6 and review decision |
| --- | --- |
| Netfilter | r6 has inet tables, IPv4/IPv6, connection tracking, NAT/masquerade and native reject support. The candidate adds Debian's native logging, rate-limit and FIB expressions as modules. |
| UFW | The phone's Debian UFW `0.36.2-9` uses `iptables-nft` and `ip6tables-nft`. The candidate adds the missing IPv4 address-type, IPv6 hop-limit and routing-header matches, rate-limit and logging support, and the extensions for multiport, reject and connection rate-limit rules. The target is the shared Debian UFW policy. The temporary native S9+ policy can be retired after the standard policy passes on hardware. |
| Memory and task isolation | r6 already has strict kernel/module memory permissions, stack canaries, vmapped stacks, stack randomization, hardened usercopy and seccomp. The candidate adds Debian's FORTIFY, slab freelist randomization and hardening, slab buckets, and allocation-time zeroing. Check memory use and CPU cost under a representative workload. |
| Service and container limits | r6 exposes cgroup v2 memory accounting. The candidate adds PSI and CFS bandwidth control for pressure metrics and CPU quotas. Exercise actual service limits after boot. |
| Logs and policy | r6 runs the AppArmor, Landlock and Yama LSMs, with unprivileged BPF defaulted off. The phone lacks the Debian AppArmor package and has zero loaded AppArmor profiles. The candidate makes kernel logs privileged by default, as Debian does. A runtime sysctl can override that default. |
| CPU and firmware | r6 reports KASLR and KPTI active, selects `firmware:rng` and logs CPU feature variation. Pointer authentication and BTI are enabled as build options, but neither is advertised in the phone's common CPU feature list. Keep the hardware-reported results separate from the Kconfig result. |
| Direct memory and diagnostics | Debian uses `STRICT_DEVMEM` and `IO_STRICT_DEVMEM`. r6's early init writes recovery registers via `/dev/mem`, and the image also uses it for diagnostics and charging-mode detection. Move or verify these dependencies before restricting access, and prove TWRP entry and fallback on hardware. Check debugfs consumers and SysRq recovery before tightening them. |
| Module trust and alternate boot paths | Debian builds module signature verification and lockdown support, with module signature enforcement off in this reference config. r6 lacks that support and enables both kexec interfaces. Review kexec requirements and the loader's trust model. Any signature enforcement needs to cover the separately built audio, Bluetooth and sensor modules, plus rollback and recovery. An APT signature authenticates the package during delivery. |
| ABI and device support | Debian enables 32-bit ARM compatibility and ships many drivers as modules. The S9+ uses a 64-bit userspace and needs its own boot-critical built-ins, DTB, initramfs and loader. Test real workloads before expanding compatibility or changing built-ins to modules. |

Debian configuration is a feature reference. Debian 13 uses a different kernel series and carries distribution patches. The S9+ release process must track the supported upstream stable series, the downstream patch set and relevant Debian security advisories independently of Debian userspace upgrades. [Debian Kernel Handbook](https://kernel-team.pages.debian.net/kernel-handbook/ch-common-tasks.html)

## Remaining kernel work

1. **Verify the candidate on the phone.** Boot with direct USB serial recovery available. Check the runtime settings and workload behavior below, then prove a signed package upgrade and a BOOT rollback with matching modules. Validate the shared Debian UFW policy with a fresh authenticated SSH connection over direct USB and the router path before switching away from the temporary firewall.
2. **Review kernel trust and recovery together.** Establish the loader's boot trust model and the need for each kexec interface. Design module verification around the full in-tree and external module sets and the old BOOT rollback path before requiring signatures or enabling lockdown. Audit the early recovery writes, charging-mode detection, debugfs and SysRq users. Test TWRP entry, watchdog recovery and offline charging before tightening direct device-memory access. [Linux module signing documentation](https://docs.kernel.org/admin-guide/module-signing.html)

AppArmor profile loading is tracked with the Debian headless image. The S9+ kernel already enables the LSM. The installed image needs the Debian `apparmor` package and runtime verification of the loaded profiles.

## Compare a release candidate

1. On a Debian system with the arm64 APT indexes configured, download the reference with `apt download linux-config-6.12:arm64`. Record the exact package version and hash. Extract with `dpkg-deb -x` and decompress `usr/src/linux-config-6.12/config.arm64_none_arm64.xz`.
2. Compare the Debian file to the candidate's packaged `kernel.config` with the kernel source's `scripts/diffconfig debian-arm64.config kernel.config`. Review enabled versus missing features, built-in versus module, and symbol renames across kernel series. Compare the candidate with the previous S9+ release the same way to spot unrelated changes from `olddefconfig`.
3. Use `scripts/ci/check-config.py` as the build gate for the selected common security, firewall and workload features. Verify any required module is shipped and loadable under the candidate's release string.
4. Boot the candidate Image and its modules in a disposable Debian arm64 VM with UFW, iptables and iproute2 installed. Run `bash scripts/ci/test-debian-ufw.sh --disposable-guest`. It enables and reloads the package's complete rules for both families, exercises common user rules, and probes allowed and denied TCP connections across a veth pair.
5. On the phone, confirm the running `/proc/config.gz` matches the candidate artifact. Check KASLR, RNG, CPU mitigation status, the active LSMs, AppArmor enforcement, key sysctls and cgroup controls. With USB serial recovery available, validate the standard UFW policy and verify a fresh authenticated SSH connection before retiring the temporary firewall. Test direct USB, router USB and a cold boot. Exercise storage, charging, idle, watchdog, and old BOOT/module rollback before publishing.

## Firewall recovery

On the temporary setup, `common-host-firewall` owns one inet table. The other tables can belong to UFW, fail2ban or container tooling. A cutover needs a recoverable copy of the active firewall policy and service state. Test the standard Debian role with a fresh authenticated SSH connection and with serial access available before removing the temporary service.

## Candidate verification

`7.3.10-s9plus-ufwtest` built locally using the cached source and objects. The Image, S9+ DTB, in-tree modules and four external S9+ modules built successfully, and all 523 modules matched the candidate's release. Debian 13 UFW `0.36.2-9` with iptables-nft `1.8.11` enabled and reloaded the full policy for IPv4 and IPv6 in the ARM64 VM. Both families allowed TCP 22 and dropped the connection to unlisted TCP 2224. The VM also passed the restricted kernel log, PSI and cgroup CPU quota checks. The handset still runs r6 with the temporary nftables policy. Hardware boot, serial recovery and the shared role's cutover are pending.
