#!/bin/bash
# Run as root inside a disposable Debian arm64 VM booted with the candidate
# Image and installed modules. This replaces the guest firewall policy.
set -euo pipefail
export LC_ALL=C
export PATH=/usr/sbin:/usr/bin:/sbin:/bin

if [[ ${1:-} != --disposable-guest ]]; then
    echo "Run inside a fresh Debian test guest with --disposable-guest" >&2
    exit 2
fi

uname -r
ufw --version
for tool in iptables ip6tables; do
    "$tool" --version | grep -F '(nf_tables)'
done
grep -qx 'IPV6=yes' /etc/default/ufw

ip link set lo up
ip netns add ufw-peer
trap 'ip netns delete ufw-peer' EXIT
ip link add ufw-host type veth peer name ufw-client netns ufw-peer
ip addr add 192.0.2.1/24 dev ufw-host
ip -6 addr add 2001:db8::1/64 dev ufw-host nodad
ip link set ufw-host up
ip -n ufw-peer addr add 192.0.2.2/24 dev ufw-client
ip -n ufw-peer -6 addr add 2001:db8::2/64 dev ufw-client nodad
ip -n ufw-peer link set ufw-client up

ufw default deny incoming
ufw allow 22/tcp
ufw allow 80,443/tcp
ufw allow 51820/udp
ufw limit 2222/tcp
ufw reject 2223/tcp
ufw logging low
ufw --force enable
ufw reload

for tool in iptables ip6tables; do
    if [[ $tool == iptables ]]; then
        prefix=ufw
    else
        prefix=ufw6
    fi
    "$tool" -S INPUT | grep -Fx -- '-P INPUT DROP'
    "$tool" -C INPUT -j "$prefix-before-input"
    "$tool" -C INPUT -j "$prefix-after-input"
    "$tool" -C "$prefix-user-input" -p tcp -m tcp --dport 22 -j ACCEPT
    "$tool" -S "$prefix-after-logging-input" | grep -F -- '--log-prefix'
done

python3 - <<'PY'
import socket
import subprocess
import sys

client = '''
import socket
import sys

address, port, policy = sys.argv[1:]
try:
    with socket.create_connection((address, int(port)), timeout=2):
        if policy == 'deny':
            raise SystemExit(f'Unexpected connection to {address} port {port}')
except TimeoutError:
    if policy == 'allow':
        raise
'''

for family, address in [(socket.AF_INET, '192.0.2.1'),
                        (socket.AF_INET6, '2001:db8::1')]:
    for port, policy in [(22, 'allow'), (2224, 'deny')]:
        with socket.socket(family, socket.SOCK_STREAM) as listener:
            listener.bind((address, port))
            listener.listen()
            subprocess.run(
                ['ip', 'netns', 'exec', 'ufw-peer', sys.executable,
                 '-c', client, address, str(port), policy],
                check=True,
            )
        print(f'{address} port {port}: {policy} verified', flush=True)
PY

echo 'Debian UFW IPv4 and IPv6 smoke test passed'
