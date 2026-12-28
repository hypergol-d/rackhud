# Copyright (c) 2026 HyprMini
"""Short-lived LAN access, independent of the Lab enrollment code."""
import hmac
import secrets
import threading
import time
from urllib.parse import urlencode

ALPHABET = '23456789ABCDEFGHJKMNPQRSTVWXYZ'
COOKIE = 'rackhud_lan'


class LANError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Gate:
    def __init__(self, clock=time.time, ttl=1800):
        self.clock, self.ttl = clock, ttl
        self.lock = threading.RLock()
        self.code, self.token, self.deadline = None, None, 0
        self.failures, self.total = {}, 0

    def _rotate(self):
        old = self.code
        self.code = None
        while self.code is None or self.code == old:
            self.code = ''.join(secrets.choice(ALPHABET) for _ in range(4))
        self.token = secrets.token_urlsafe(32)
        self.total = 0

    def active(self):
        with self.lock:
            return self.code is not None and self.clock() < self.deadline

    def open(self):
        with self.lock:
            if not self.active():
                self._rotate()
                self.failures.clear()
            self.deadline = self.clock() + self.ttl

    def touch(self):
        with self.lock:
            if self.active():
                self.deadline = self.clock() + self.ttl

    def close(self):
        with self.lock:
            self.code, self.token, self.deadline = None, None, 0
            self.failures.clear()

    def _attempt(self, ip, code_type):
        now = self.clock()
        self.failures = {item: [at for at in times if at > now - 60] for item, times in self.failures.items()
                         if times[-1] > now - 60}
        errors = self.failures.get((ip, code_type), [])
        if len(errors) >= 5 or (len(self.failures) >= 4096 and not errors):
            raise LANError(429, 'Too many attempts. Wait a minute and try again.')
        return errors

    def test_attempt(self, ip, code_type):
        with self.lock:
            self._attempt(ip, code_type)

    def reject(self, ip, code_type):
        with self.lock:
            errors = self._attempt(ip, code_type)
            self.failures[(ip, code_type)] = [*errors, self.clock()]
            if code_type == 'page':
                self.total += 1
                if self.total >= 20:
                    self._rotate()
            raise LANError(403, 'That code is not valid. Check the code on the screen.')

    def exchange(self, value, ip):
        with self.lock:
            if not self.active():
                raise LANError(403, 'Open LAN access on the RackHUD screen first.')
            self._attempt(ip, 'page')
            if not isinstance(value, str) or len(value) != 4 or not value.isascii() or not hmac.compare_digest(value, self.code):
                self.reject(ip, 'page')
            self.touch()
            return self.token

    def authorize(self, token, *, extend=False):
        with self.lock:
            if (not self.active() or not isinstance(token, str) or len(token) != 43 or not token.isascii()
                    or not hmac.compare_digest(token, self.token)):
                return False
            if extend:
                self.touch()
            return True

    def status(self, url, local):
        with self.lock:
            active = self.active()
            code = self.code if active else None
            state = {'open': active, 'url': url if active else None,
                     'link': f'{url}/?{urlencode({"c": code})}' if active and url and local else None,
                     'expires': int(self.deadline) if active else None}
            if local:
                state['code'] = code
            return state
