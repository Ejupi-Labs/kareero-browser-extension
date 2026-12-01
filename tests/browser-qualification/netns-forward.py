#!/usr/bin/env python3
"""Bound forwarding correction inside the freshly owned network namespace."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def namespace_id():
    info = os.stat('/proc/self/ns/net')
    return (info.st_dev, info.st_ino)


def topology():
    def query(*args):
        value = subprocess.run(['/usr/sbin/ip', '-j', *args], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3, check=False)
        if value.returncode != 0 or len(value.stdout) > 65536:
            raise ValueError('topology')
        data = json.loads(value.stdout)
        if type(data) is not list:
            raise ValueError('topology')
        return data
    links = query('link', 'show')
    routes = query('-4', 'route', 'show', 'table', 'all') + query('-6', 'route', 'show', 'table', 'all')
    return (len(links) == 1 and links[0].get('ifname') == 'lo' and 'UP' in links[0].get('flags', [])
            and all(route.get('dev') == 'lo' or (not route.get('dev') and
                    route.get('type') in ('unreachable', 'prohibit', 'blackhole')) for route in routes))


def apply(reference, expected, get_namespace, get_topology, read_forward, write_forward):
    """Return only fixed classes; never write until a distinct, bound scope qualifies."""
    try:
        initial = get_namespace()
        if (type(initial) is not tuple or len(initial) != 2 or any(type(x) is not int or x <= 0 for x in initial)
                or type(reference) is not tuple or len(reference) != 2 or any(type(x) is not int or x <= 0 for x in reference)):
            return 'UNAVAILABLE'
        if initial == reference:
            return 'NAMESPACE_NOT_DISTINCT'
        if initial != expected:
            return 'NAMESPACE_CHANGED'
        if not get_topology() or get_namespace() != initial:
            return 'TOPOLOGY_UNAVAILABLE'
        before = read_forward()
        if before not in ('0', '1'):
            return 'READ_INVALID'
        if get_namespace() != initial:
            return 'NAMESPACE_CHANGED'
        if before == '1':
            write_forward()
        after = read_forward()
        if get_namespace() != initial or initial == reference:
            return 'NAMESPACE_CHANGED'
        if after != '0':
            return 'POST_NOT_ZERO'
        return 'CHANGED_TO_DISABLED' if before == '1' else 'ALREADY_DISABLED'
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return 'UNAVAILABLE'


def main(args):
    if len(args) != 2 or os.geteuid() != 0 or any(re.fullmatch(r'[0-9]+:[0-9]+', x) is None for x in args):
        result = 'UNAVAILABLE'
    else:
        reference = tuple(map(int, args[0].split(':')))
        expected = tuple(map(int, args[1].split(':')))
        target = Path('/proc/sys/net/ipv4/ip_forward')
        def read_forward():
            value = target.read_bytes()
            if value not in (b'0\n', b'1\n'):
                raise ValueError('forwarding')
            return value[:1].decode('ascii')
        result = apply(reference, expected, namespace_id, topology, read_forward,
                       lambda: target.write_text('0\n', encoding='ascii'))
    print('BROWSER_QUALIFICATION_FORWARD:' + result, flush=True)
    return 0 if result in ('ALREADY_DISABLED', 'CHANGED_TO_DISABLED') else 23


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
