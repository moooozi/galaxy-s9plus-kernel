#!/usr/bin/env python3
"""Check the effective phone kernel configuration before compilation."""
from pathlib import Path
import sys
config = dict(line.split('=', 1) for line in Path(sys.argv[1]).read_text().splitlines()
              if line.startswith('CONFIG_') and '=' in line)
required = ['SCSI_UFS_EXYNOS9810', 'EXT4_FS', 'S9PLUS_CPUIDLE', 'USB_CONFIGFS',
            'CHARGER_MAX77705', 'BATTERY_MAX17042', 'S9PLUS_CHARGE_LIMIT',
            'DRM_S9P_DECON',
            'LEDS_CLASS_MULTICOLOR', 'LEDS_MAX77705', 'SECURITY_APPARMOR',
            'SECURITY_LANDLOCK', 'SECURITY_YAMA', 'SECURITY_DMESG_RESTRICT',
            'CPU_MITIGATIONS', 'MITIGATE_SPECTRE_BRANCH_HISTORY', 'UNMAP_KERNEL_AT_EL0',
            'RANDOMIZE_BASE', 'RANDOMIZE_KSTACK_OFFSET_DEFAULT', 'STACKPROTECTOR_STRONG',
            'VMAP_STACK', 'STRICT_KERNEL_RWX', 'STRICT_MODULE_RWX',
            'HARDENED_USERCOPY', 'FORTIFY_SOURCE', 'INIT_ON_ALLOC_DEFAULT_ON',
            'SLAB_FREELIST_RANDOM', 'SLAB_FREELIST_HARDENED', 'SLAB_BUCKETS',
            'BPF_UNPRIV_DEFAULT_OFF', 'SECCOMP_FILTER', 'PSI', 'MEMCG', 'CFS_BANDWIDTH']
for symbol in required:
    if config.get('CONFIG_' + symbol) != 'y':
        raise SystemExit(f'required built-in missing: {symbol}')
for symbol in ['SND', 'BT', 'IIO', 'DRM_PANFROST', 'TOUCHSCREEN_S6SY761', 'RFKILL',
               'NETFILTER', 'NF_CONNTRACK', 'NF_NAT',
               'NF_TABLES', 'NF_TABLES_INET', 'NF_TABLES_IPV4', 'NF_TABLES_IPV6',
               'NFT_CT', 'NFT_NAT', 'NFT_MASQ', 'NFT_REJECT_INET', 'NFT_COMPAT',
               'BRIDGE', 'BRIDGE_NETFILTER', 'VXLAN']:
    if config.get('CONFIG_' + symbol) not in ('y', 'm'):
        raise SystemExit(f'required subsystem missing: {symbol}')

# Debian UFW's dual-stack defaults, logging, reject, multiport and limit rules.
# Keep both native nft expressions and the xtables extensions used by iptables-nft.
ufw_features = (
    'NETFILTER_XTABLES', 'NETFILTER_XT_MATCH_CONNTRACK', 'NETFILTER_XT_MATCH_ADDRTYPE',
    'NETFILTER_XT_MATCH_HL', 'NETFILTER_XT_MATCH_LIMIT', 'NETFILTER_XT_MATCH_MULTIPORT',
    'NETFILTER_XT_MATCH_RECENT', 'NETFILTER_XT_TARGET_LOG', 'IP6_NF_MATCH_RT',
    'IP_NF_TARGET_REJECT', 'IP6_NF_TARGET_REJECT', 'NF_LOG_SYSLOG', 'NFT_LIMIT',
    'NFT_LOG', 'NFT_FIB_INET', 'NFT_FIB_IPV4', 'NFT_FIB_IPV6',
)
for symbol in ufw_features:
    if config.get('CONFIG_' + symbol) not in ('y', 'm'):
        raise SystemExit(f'Debian UFW kernel feature missing: {symbol}')

if config.get('CONFIG_S9PLUS_CHARGE_LIMIT_DEFAULT') != '100':
    raise SystemExit('charging profiles belong to images; kernel default must be 100')
lsms = config.get('CONFIG_LSM', '').strip('"').split(',')
for lsm in ('landlock', 'yama', 'apparmor'):
    if lsm not in lsms:
        raise SystemExit(f'LSM missing from default stack: {lsm}')

# Validate the effective post-olddefconfig command line, not only its source.
arguments = config.get('CONFIG_CMDLINE', '').strip('"').split()
for argument in ('quiet', 'splash', 'loglevel=4', 'systemd.show_status=false',
                 'systemd.log_target=journal-or-kmsg', 'logo.nologo=1'):
    if argument not in arguments:
        raise SystemExit('quiet boot argument missing: ' + argument)
if 'ignore_loglevel' in arguments:
    raise SystemExit('ignore_loglevel would defeat quiet boot')
