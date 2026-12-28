#!/usr/bin/python3 -I
"""Mark any native host entry and close without reading or answering a frame."""
import os


def record(directory):
    fd = os.open(directory + '/entered', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, b'entered\n')
    finally:
        os.close(fd)


if __name__ == '__main__':
    record('/visit/state')
