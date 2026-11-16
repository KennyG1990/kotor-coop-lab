"""A limit on Player2 calls shared by every companion in the game, so that two of them cost no more than the player
allows (the owner, 2026-11-16: two companions, "with an LLM call limit so we don't blow through joules").

Calls are of two kinds:

  answering   what the player is waiting on or the game needs now: a reply, a reading of a line, a level, gear,
              a character being written. These wait for room (up to WAIT_SECONDS) and are never dropped for being
              many; the player would otherwise be left with no answer.
  background  what a companion does on its own time: chapters of its life, appraisals, the hidden thread, readings
              of whether something was told. These are taken only while the minute is less than half spent, and
              are otherwise refused at once; the companion program already treats a refused call as one to try
              later or let go.

Below the joule floor nothing is called at all. The counts are kept per companion for the panel and the logs.
"""
from collections import deque
import threading
import time

from .player2 import Player2Error

PER_MINUTE = 20          # calls a minute, all companions together
BACKGROUND_SHARE = 0.5   # background calls only while the minute holds fewer than this share of PER_MINUTE
WAIT_SECONDS = 30        # how long a call the player is waiting on may wait for room
JOULES_LOOK_SECONDS = 30 # how often the balance is looked at, when there is a floor
BACKGROUND = frozenset(('companion_life_chapter', 'companion_life_bones', 'companion_life_asked', 'companion_life_told',
                        'companion_appraisal', 'companion_thread', 'companion_told', 'companion_weigh',
                        'companion_found_out', 'companion_goal', 'companion_refused', 'companion_stand'))


class OverBudget(Player2Error):
    """A call the shared limit would not let through."""


class CallBudget:
    def __init__(self, per_minute=PER_MINUTE, *, floor=None, joules=None, clock=time.monotonic, sleep=time.sleep):
        """floor and joules: a joule balance below which nothing is called, and how to read the balance."""
        if type(per_minute) is not int or per_minute < 1:
            raise ValueError('per_minute must be a whole number of calls, at least 1.')
        self.per_minute, self.floor, self.joules = per_minute, floor, joules
        self.clock, self.sleep = clock, sleep
        self.lock = threading.Lock()
        self.calls = deque()                  # when each call in the last minute was let through
        self.counts = {}                      # who: dict(made, refused)
        self.balance, self.balance_at = None, float('-inf')

    def _forget_old(self, now):
        while self.calls and now - self.calls[0] >= 60:
            self.calls.popleft()

    def _poor(self, now):
        if self.floor is None or self.joules is None:
            return False
        if now - self.balance_at >= JOULES_LOOK_SECONDS:
            self.balance_at = now
            try:
                self.balance = self.joules()
            except Exception:
                self.balance = None           # an unreadable balance does not stop the companions
        return self.balance is not None and self.balance < self.floor

    def _count(self, who, key):
        self.counts.setdefault(who, dict(made=0, refused=0))[key] += 1

    def take(self, name, who=''):
        """Let one call through, or raise OverBudget. name: the call's kind (companion_decision and so on)."""
        background = name in BACKGROUND
        waited_from = self.clock()
        while True:
            with self.lock:
                now = self.clock()
                self._forget_old(now)
                if self._poor(now):
                    self._count(who, 'refused')
                    raise OverBudget(f'Player2 calls stopped: the balance is below {self.floor} joules.')
                room = self.per_minute * (BACKGROUND_SHARE if background else 1.0)
                if len(self.calls) < room:
                    self.calls.append(now)
                    self._count(who, 'made')
                    return
                if background or now - waited_from >= WAIT_SECONDS:
                    self._count(who, 'refused')
                    raise OverBudget(f'Player2 call limit reached ({self.per_minute} a minute for all companions); '
                                     f'{name} was not made.')
                wait = 60 - (now - self.calls[0])
            self.sleep(max(0.05, min(wait, WAIT_SECONDS - (now - waited_from), 1.0)))

    def guard(self, client, who=''):
        """The same client, with every structured call it makes counted against this budget."""
        real = client._structured

        def limited(messages, name, *rest, **named):
            self.take(name, who)
            return real(messages, name, *rest, **named)
        client._structured = limited
        client.budget = self
        return client

    def snapshot(self):
        with self.lock:
            self._forget_old(self.clock())
            return dict(per_minute=self.per_minute, last_minute=len(self.calls), counts={k: dict(v) for k, v in self.counts.items()},
                        balance=self.balance, floor=self.floor)
