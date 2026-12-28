# Copyright (c) 2026 HyprMini
"""Sequenced kiosk actions and target changes, with bounded long-poll fanout."""
from collections import deque
import threading
import time


class Kiosk:
    def __init__(self, target):
        self.target = target
        # A restart must also advance the sequence seen by an existing launcher.
        self.seq = time.time_ns() // 1_000_000
        self.events = deque(maxlen=64)
        self.cond = threading.Condition()
        self.stopped = False

    def notify(self, action=None):
        with self.cond:
            self.seq = max(self.seq + 1, time.time_ns() // 1_000_000)
            if action is not None:
                self.events.append({'seq': self.seq, 'action': action})
            self.cond.notify_all()

    def next(self, after, timeout):
        with self.cond:
            if after == self.seq:
                self.cond.wait_for(lambda: self.seq != after or self.stopped, timeout=timeout)
            return dict(seq=self.seq, events=[event for event in self.events if event['seq'] > after], target=self.target())

    def stop(self):
        with self.cond:
            self.stopped = True
            self.cond.notify_all()
