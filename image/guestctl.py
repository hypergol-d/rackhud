#!/usr/bin/env python3
# Copyright (c) 2026 HyprMini; MIT
"""Drive the QMP and serial sockets of a running RackHUD test VM."""
import argparse
import json
import os
import re
import shlex
import socket
import sys
import time
import uuid


def connect(name, timeout=5):
    sock = socket.socket(socket.AF_UNIX)
    sock.settimeout(timeout)
    try:
        sock.connect(name)
    except BaseException:
        sock.close()
        raise
    return sock


def qmp(command, **arguments):
    with connect('qmp.sock') as sock, sock.makefile('rb') as stream:
        json.loads(stream.readline())

        def request(name, args):
            sock.sendall(json.dumps({'execute': name, 'arguments': args}).encode() + b'\n')
            for line in stream:
                result = json.loads(line)
                if 'error' in result:
                    raise RuntimeError(f'{name}: {result["error"]}')
                if 'return' in result:
                    return result['return']
            raise EOFError('QMP disconnected')

        request('qmp_capabilities', {})
        return request(command, arguments)


def screenshot(name):
    if not re.fullmatch(r'[\w.-]+\.png', name):
        raise ValueError('expected a PNG filename, not a path')
    qmp('screendump', filename=f'/proof/{name}', format='png')


def key(qcode):
    qmp('send-key', keys=[{'type': 'qcode', 'data': qcode}], **{'hold-time': 100})


def tap(x, y):
    if not (0 <= x < 1024 and 0 <= y < 600):
        raise ValueError('coordinates must be inside the 1024x600 display')
    event = lambda down: {'type': 'btn', 'data': {'down': down, 'button': 'left'}}
    qmp('input-send-event', events=[
        {'type': 'abs', 'data': {'axis': 'x', 'value': x*32767//1023}},
        {'type': 'abs', 'data': {'axis': 'y', 'value': y*32767//599}},
        event(True),
    ])
    time.sleep(0.12)
    qmp('input-send-event', events=[event(False)])


def serial(command, timeout=20):
    marker = 'RACKHUD_CMD_' + uuid.uuid4().hex
    regex = re.compile(rb'\r?\n' + marker.encode() + rb' (\d+)\r?\n')
    command = f'bash -c {shlex.quote(command)}; printf "\\n%s %s\\n" {marker} "$?"\n'
    if len(command) > 3500 or '\n' in command[:-1]:
        raise ValueError('serial command must be one line under 3500 bytes')
    with connect('serial.sock', timeout) as sock:
        sock.sendall(command.encode())
        data = bytearray()
        while not (match := regex.search(data)):
            chunk = sock.recv(65536)
            if not chunk:
                raise EOFError('serial console disconnected')
            data.extend(chunk)
            if len(data) > 2 * 1024 * 1024:
                raise RuntimeError('serial response exceeded 2 MiB')
    return int(match[1]), data[:match.start()].decode(errors='replace')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('proof')
    sub = p.add_subparsers(dest='action', required=True)
    sub.add_parser('screen').add_argument('name')
    sub.add_parser('key').add_argument('qcode')
    t = sub.add_parser('tap')
    t.add_argument('x', type=int)
    t.add_argument('y', type=int)
    sub.add_parser('serial').add_argument('command')
    a = p.parse_args()
    os.chdir(a.proof)  # relative sockets avoid the Linux sockaddr_un path limit
    if a.action == 'screen':
        screenshot(a.name)
    elif a.action == 'key':
        key(a.qcode)
    elif a.action == 'tap':
        tap(a.x, a.y)
    else:
        rc, output = serial(a.command, timeout=float(os.environ.get('GUEST_TIMEOUT', '120')))
        print(output)
        sys.exit(rc)


if __name__ == '__main__':
    main()
