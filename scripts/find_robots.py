#!/usr/bin/env python3
"""Print the addresses of one or more networks that accept a TCP connection on port 22, one per line.

Used by playbooks/scan.yml ("0. Scan") and by the rediscovery in "1. Setup Ubuntu": plain TCP
works from any host and from inside the Semaphore container, where mDNS does not. Standard
library only (runs inside the Semaphore image).

    find_robots.py 192.168.1.0/24 10.42.0.0/24     # each at most /22 (1024 addresses), about 2 s per /24
"""
import ipaddress
import socket
import sys
from concurrent.futures import ThreadPoolExecutor

PORT = 22
TIMEOUT = 0.7       # seconds per address; a silent address costs this once
MAX_ADDRESSES = 1024
THREADS = 64


def ssh_open(address):
    try:
        with socket.create_connection((str(address), PORT), timeout=TIMEOUT):
            return True
    except OSError:
        return False


def scan(networks):
    """Addresses with port 22 open, in address order, each once."""
    hosts, seen = [], set()
    for spec in networks:
        network = ipaddress.ip_network(spec, strict=False)
        if network.num_addresses > MAX_ADDRESSES:
            sys.exit(f"{network} has {network.num_addresses} addresses; use /22 or smaller")
        for host in list(network.hosts()) or [network.network_address]:
            if host not in seen:
                seen.add(host)
                hosts.append(host)
    with ThreadPoolExecutor(max_workers=THREADS) as pool:
        return [str(a) for a, is_open in zip(hosts, pool.map(ssh_open, hosts)) if is_open]


def main(argv):
    if len(argv) < 2:
        sys.exit("usage: find_robots.py <network, for example 192.168.1.0/24> [network ...]")
    try:
        for address in scan(argv[1:]):
            print(address)
    except ValueError as err:
        sys.exit(f"not a network: {err}")


if __name__ == "__main__":
    main(sys.argv)
