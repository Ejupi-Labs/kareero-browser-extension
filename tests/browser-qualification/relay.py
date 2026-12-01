#!/usr/bin/env python3
"""Draft fixed loopback/Unix relay; not an isolation controller.

Run only under a separately reviewed controller which establishes the scope,
namespace, gateway identity, descriptor and teardown prerequisites.
"""
import asyncio
import inspect
import ipaddress
import os
import re
import signal
import socket
import stat
import struct
import sys

PORT = 18669
HOST = '127.0.0.1'
GATEWAY_PORT = 8080
MAX_CONNECTIONS = 16
MAX_BYTES = 16 * 1024 * 1024
IDLE_SECONDS = 30
LIFETIME_SECONDS = 180
SOCKET_NAME = 'ingress.sock'
SCOPE_NAME = re.compile(r'browser-scope-[0-9a-f]{32}\Z')


def scope_path(root, scope, host_uid, browser_gid):
    if root != '/run' or not os.path.isabs(scope):
        raise ValueError('scope')
    if os.path.realpath(root) != root or os.path.realpath(scope) != scope:
        raise ValueError('scope')
    if os.path.dirname(scope) != root or not SCOPE_NAME.fullmatch(os.path.basename(scope)):
        raise ValueError('scope')
    parent = os.lstat(root)
    item = os.lstat(scope)
    if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != 0
            or stat.S_IMODE(parent.st_mode) & 0o022):
        raise ValueError('scope')
    if (not stat.S_ISDIR(item.st_mode) or item.st_uid != host_uid
            or item.st_gid != browser_gid or stat.S_IMODE(item.st_mode) != 0o2710):
        raise ValueError('scope')
    return os.path.join(scope, SOCKET_NAME)


def socket_identity(path, host_uid, browser_gid):
    item = os.lstat(path)
    if (not stat.S_ISSOCK(item.st_mode) or item.st_uid != host_uid
            or item.st_gid != browser_gid or stat.S_IMODE(item.st_mode) != 0o620):
        raise ValueError('socket')
    return (item.st_dev, item.st_ino)


def peer_matches(credentials, uid):
    if len(credentials) != struct.calcsize('3i'):
        return False
    pid, actual_uid, _ = struct.unpack('3i', credentials)
    return pid > 0 and actual_uid == uid


def verified_peer(writer, uid):
    peer = writer.get_extra_info('socket')
    return bool(peer and peer_matches(peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i')), uid))


def validate_identity(mode, host_uid, browser_uid, browser_gid, uid, gid, groups):
    if (mode not in ('host', 'browser') or min(host_uid, browser_uid, browser_gid) <= 0
            or host_uid == browser_uid or uid != (host_uid if mode == 'host' else browser_uid)):
        raise ValueError('mode')
    if mode == 'browser' and (gid != browser_gid or set(groups) - {browser_gid}):
        raise ValueError('groups')


def private_gateway(value):
    try:
        address = ipaddress.IPv4Address(value)
    except (ValueError, TypeError):
        raise ValueError('gateway')
    allowed = ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')
    if str(address) != value or not any(address in ipaddress.IPv4Network(block) for block in allowed):
        raise ValueError('gateway')
    return str(address)


def unix_server_options(loop, path):
    options = {'path': path, 'backlog': MAX_CONNECTIONS}
    if 'cleanup_socket' in inspect.signature(loop.create_unix_server).parameters:
        options['cleanup_socket'] = False
    return options


async def pump(reader, writer):
    total = 0
    while True:
        chunk = await asyncio.wait_for(reader.read(65536), IDLE_SECONDS)
        if not chunk:
            if writer.can_write_eof():
                writer.write_eof()
                await writer.drain()
            return
        total += len(chunk)
        if total > MAX_BYTES:
            raise ValueError('limit')
        writer.write(chunk)
        await asyncio.wait_for(writer.drain(), IDLE_SECONDS)


async def bridge(client_r, client_w, connect):
    remote_w = None
    pumps = []
    try:
        remote_r, remote_w = await asyncio.wait_for(connect(), IDLE_SECONDS)
        pumps = [asyncio.create_task(pump(client_r, remote_w)), asyncio.create_task(pump(remote_r, client_w))]
        await asyncio.wait_for(asyncio.gather(*pumps), LIFETIME_SECONDS)
    except (OSError, ValueError, asyncio.TimeoutError):
        pass
    finally:
        for task in pumps:
            if not task.done():
                task.cancel()
        if pumps:
            await asyncio.gather(*pumps, return_exceptions=True)
        for writer in (remote_w, client_w):
            if writer is not None:
                writer.close()
        for writer in (remote_w, client_w):
            if writer is not None:
                try:
                    await asyncio.wait_for(writer.wait_closed(), 2)
                except (OSError, asyncio.TimeoutError):
                    pass


async def serve(mode, root, scope, host_uid, browser_uid, browser_gid, gateway=None):
    uid = os.geteuid()
    validate_identity(mode, host_uid, browser_uid, browser_gid, uid, os.getegid(), os.getgroups())
    if mode == 'host':
        gateway = private_gateway(gateway)
    elif gateway is not None:
        raise ValueError('gateway')
    path = scope_path(root, scope, host_uid, browser_gid)
    limit = asyncio.Semaphore(MAX_CONNECTIONS)
    tasks = set()

    async def accept(reader, writer):
        if len(tasks) >= MAX_CONNECTIONS:
            writer.close()
            return
        task = asyncio.current_task()
        tasks.add(task)
        try:
            async with limit:
                if mode == 'host':
                    try:
                        allowed = verified_peer(writer, browser_uid)
                    except OSError:
                        allowed = False
                    if not allowed:
                        writer.close()
                        return
                    async def connect():
                        return await asyncio.open_connection(gateway, GATEWAY_PORT, family=socket.AF_INET)
                else:
                    address = writer.get_extra_info('peername')
                    if not address or address[0] != HOST:
                        writer.close()
                        return
                    async def connect():
                        identity = socket_identity(path, host_uid, browser_gid)
                        pair = await asyncio.open_unix_connection(path)
                        if socket_identity(path, host_uid, browser_gid) != identity or not verified_peer(pair[1], host_uid):
                            pair[1].close()
                            raise ValueError('socket')
                        return pair
                await bridge(reader, writer, connect)
        finally:
            tasks.discard(task)

    identity = None
    if mode == 'host':
        # Refuse pre-existing entries, including dangling links; never replace one.
        if os.path.lexists(path):
            raise ValueError('socket')
        old_umask = os.umask(0o157)
        try:
            kwargs = unix_server_options(asyncio.get_running_loop(), path)
            server = await asyncio.start_unix_server(accept, **kwargs)
        finally:
            os.umask(old_umask)
        try:
            identity = socket_identity(path, host_uid, browser_gid)
        except (OSError, ValueError):
            server.close()
            await server.wait_closed()
            raise
    else:
        socket_identity(path, host_uid, browser_gid)
        server = await asyncio.start_server(accept, HOST, PORT, family=socket.AF_INET, backlog=MAX_CONNECTIONS)
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stopped.set)
    try:
        async with server:
            await asyncio.wait_for(stopped.wait(), LIFETIME_SECONDS)
    except asyncio.TimeoutError:
        pass
    finally:
        server.close()
        await server.wait_closed()
        for task in tuple(tasks):
            task.cancel()
        if tasks:
            await asyncio.gather(*tuple(tasks), return_exceptions=True)
        if identity is not None and socket_identity(path, host_uid, browser_gid) == identity:
            os.unlink(path)


def main(argv):
    if len(argv) != 2 or argv[1] not in ('host', 'browser'):
        return 2
    try:
        gateway = os.environ.get('BROWSER_QUALIFICATION_GATEWAY_IPV4')
        asyncio.run(serve(argv[1], '/run', os.environ['BROWSER_QUALIFICATION_SCOPE_DIR'],
                          int(os.environ['BROWSER_QUALIFICATION_HOST_UID']), int(os.environ['BROWSER_QUALIFICATION_BROWSER_UID']),
                          int(os.environ['BROWSER_QUALIFICATION_BROWSER_GID']), gateway))
    except (KeyError, OSError, ValueError):
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
