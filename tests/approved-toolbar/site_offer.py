#!/usr/bin/env python3
"""One-off synthetic native host; no page, document, or positive grant."""
import json
import os
import re
import select
import stat
import struct
import sys
import time

STATE = '/visit/state'
ORIGIN = 'https://careers.example.invalid'
READ = '11111111-1111-4111-8111-111111111111'
GOAL = '22222222-2222-4222-8222-222222222222'
LIMIT = 4096
HELLO = {'type': 'automatic_reader_hello', 'version': 2}
NEGATIVE = {'type': 'automatic_reader_ready', 'version': 2, 'readId': READ,
            'goalId': GOAL, 'grantRevision': 1, 'state': 'permission_required'}


def valid_origin(actual, expected):
    return (type(actual) is str and type(expected) is str and actual == expected
            and re.fullmatch(r'chrome-extension://[a-p]{32}/', actual) is not None)


def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('duplicate')
        result[key] = value
    return result


def decode(payload):
    value = json.loads(payload.decode('utf-8'), object_pairs_hook=pairs,
                       parse_constant=lambda _: (_ for _ in ()).throw(ValueError('constant')))
    if type(value) is not dict:
        raise ValueError('object')
    return value


def offer(now):
    return {'type': 'automatic_reader_offer', 'version': 2, 'readId': READ,
            'goalId': GOAL, 'grantRevision': 1, 'origin': ORIGIN,
            'selectionDigest': '0' * 64, 'expiresAt': int(now) + 55}


def exact(frame, reference):
    return (type(frame) is dict and frame.keys() == reference.keys()
            and all(type(frame[k]) is type(v) and frame[k] == v for k, v in reference.items()))


def marker(directory, name):
    if name not in ('entered', 'duplicate', 'offered', 'denied', 'closed', 'refused'):
        raise ValueError('marker')
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                 0o600, dir_fd=directory)
    try:
        os.fchmod(fd, 0o600)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise ValueError('marker')
        data = (name + '\n').encode('ascii')
        if os.write(fd, data) != len(data):
            raise ValueError('marker')
    finally:
        os.close(fd)


def enter(directory):
    try:
        marker(directory, 'entered')
        return True
    except FileExistsError:
        try:
            marker(directory, 'duplicate')
        except FileExistsError:
            pass  # The existing conflicting marker remains a permanent refusal.
        return False


def read_exact(fd, length, deadline, *, eof=False):
    data = b''
    while len(data) < length:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            raise TimeoutError()
        part = os.read(fd, length - len(data))
        if not part:
            if eof and not data:
                return None
            raise ValueError('truncated')
        data += part
    return data


def read_frame(fd, deadline):
    header = read_exact(fd, 4, deadline, eof=True)
    if header is None:
        return None
    size = struct.unpack('<I', header)[0]
    if not 0 < size <= LIMIT:
        raise ValueError('length')
    return decode(read_exact(fd, size, deadline))


def write_offer(fd, value, deadline):
    raw = json.dumps(value, separators=(',', ':'), ensure_ascii=True).encode('ascii')
    data = struct.pack('<I', len(raw)) + raw
    while data:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([], [fd], [], remaining)[1]:
            raise TimeoutError()
        written = os.write(fd, data)
        if not written:
            raise ValueError('write')
        data = data[written:]


def serve(source, destination, directory, actual, expected):
    deadline = time.monotonic() + 70
    try:
        if not valid_origin(actual, expected):
            raise ValueError('origin')
        first = read_frame(source, deadline)
        if first is None:
            marker(directory, 'closed')
            return
        if not exact(first, HELLO):
            raise ValueError('hello')
        sent = offer(time.time())
        write_offer(destination, sent, deadline)
        marker(directory, 'offered')
        denied = False
        while True:
            frame = read_frame(source, deadline)
            if frame is None:
                marker(directory, 'closed')
                return
            if denied or time.time() >= sent['expiresAt'] or not exact(frame, NEGATIVE):
                raise ValueError('response')
            marker(directory, 'denied')
            denied = True
    except (ValueError, UnicodeError, OSError, TimeoutError):
        marker(directory, 'refused')


def main():
    directory = os.open(STATE, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(directory)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('state')
        if not enter(directory):
            return
        valid_args = len(sys.argv) == 2 or (len(sys.argv) == 3 and
                     re.fullmatch(r'--parent-window=[0-9]{1,20}', sys.argv[2]))
        actual = sys.argv[1] if valid_args else ''
        serve(0, 1, directory, actual, os.environ.get('KAREERO_FIXTURE_EXTENSION_ORIGIN', ''))
    finally:
        os.close(directory)


if __name__ == '__main__':
    main()
