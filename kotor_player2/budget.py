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

A day's allowance (the owner, 2026-11-16: "reduce joules consumption to less than 200j / real time day, so I can
recover them"): every companion in the game, and every test run, share DAILY_JOULES a calendar day. What a day has
spent is the larger of how far the balance has fallen since the day began and CALL_JOULES for every call made (the
balance can be read late). Background calls stop once DAY_BACKGROUND_SHARE of the day is spent; every call stops when
all of it is. The companions still follow and fight then (the engine does that); they only go quiet until tomorrow.
"""
from collections import deque
from datetime import date
import json
import os
from pathlib import Path
import threading
import time

from .player2 import Player2Error

PER_MINUTE = 6           # calls a minute, all companions together (20 before the day's allowance, 2026-11-16)
DAILY_JOULES = 200       # joules a calendar day for every companion together; KOTOR_PLAYER2_JOULES_PER_DAY overrides it
CALL_JOULES = 0.5        # what a call is counted as at least: measured over 1,380 calls on 2026-11-16, 0.49 on average
DAY_BACKGROUND_SHARE = 0.5   # background calls only while less than this share of the day is spent
BACKGROUND_SHARE = 0.5   # background calls only while the minute holds fewer than this share of PER_MINUTE
WAIT_SECONDS = 30        # how long a call the player is waiting on may wait for room
JOULES_LOOK_SECONDS = 30 # how often the balance is looked at, when there is a floor
BACKGROUND = frozenset(('companion_life_chapter', 'companion_life_bones', 'companion_life_asked', 'companion_life_told',
                        'companion_appraisal', 'companion_thread', 'companion_told', 'companion_weigh',
                        'companion_found_out', 'companion_goal', 'companion_refused', 'companion_stand'))


class OverBudget(Player2Error):
    """A call the shared limit would not let through."""


class CallBudget:
    def __init__(self, per_minute=PER_MINUTE, *, floor=None, joules=None, clock=time.monotonic, sleep=time.sleep,
                 daily=None, day_file=None, today=date.today):
        """floor and joules: a joule balance below which nothing is called, and how to read the balance.
        daily: joules a calendar day for all of them (None: no allowance); day_file: where the day is kept, so that
        a restart does not begin it again."""
        if type(per_minute) is not int or per_minute < 1:
            raise ValueError('per_minute must be a whole number of calls, at least 1.')
        self.per_minute, self.floor, self.joules = per_minute, floor, joules
        self.daily, self.day_file, self.today = daily, Path(day_file) if day_file else None, today
        self.day = None
        self.clock, self.sleep = clock, sleep
        self.lock = threading.Lock()
        self.calls = deque()                  # when each call in the last minute was let through
        self.counts = {}                      # who: dict(made, refused)
        self.balance, self.balance_at = None, float('-inf')

    def _forget_old(self, now):
        while self.calls and now - self.calls[0] >= 60:
            self.calls.popleft()

    def _poor(self, now):
        if self.joules is None:
            return False
        if now - self.balance_at >= JOULES_LOOK_SECONDS:
            self.balance_at = now
            try:
                self.balance = self.joules()
            except Exception:
                self.balance = None           # an unreadable balance does not stop the companions
        return self.floor is not None and self.balance is not None and self.balance < self.floor

    def _day(self, now):
        """Today's record: dict(date, start, calls), read from day_file when it is today's, begun afresh otherwise."""
        today = self.today().isoformat()
        if self.day and self.day['date'] == today:
            return self.day
        day = None
        if self.day_file:
            try:
                day = json.loads(self.day_file.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                day = None
        if not isinstance(day, dict) or day.get('date') != today:
            self.balance_at = float('-inf')
            self._poor(now)                                # the balance as the day begins
            day = dict(date=today, start=self.balance, calls=0)
        self.day = day
        return day

    def _keep_day(self):
        if self.day_file and self.day:
            try:
                self.day_file.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.day_file.with_suffix('.tmp')
                tmp.write_text(json.dumps(self.day), encoding='utf-8')
                os.replace(tmp, self.day_file)
            except OSError:
                pass                                       # kept in memory; a restart would begin the day again

    def spent_today(self, now=None):
        """Joules today has cost, as far as can be told (see the module's note). 0 without an allowance."""
        if not self.daily:
            return 0.0
        now = self.clock() if now is None else now
        day = self._day(now)
        if day.get('start') is None and self.balance is not None:
            day['start'] = self.balance                    # the balance could not be read when the day began
        fallen = (day['start'] - self.balance) if day.get('start') is not None and self.balance is not None else 0.0
        return max(float(fallen), day['calls'] * CALL_JOULES)

    def _over_day(self, now, background):
        if not self.daily:
            return None
        self._poor(now)                                    # keeps the balance fresh, floor or not
        spent = self.spent_today(now)
        if spent >= self.daily:
            return f"Today's Player2 allowance ({self.daily:g} joules) is used up; they are quiet until tomorrow."
        if background and spent >= self.daily * DAY_BACKGROUND_SHARE:
            return f"Background calls stop once half of today's {self.daily:g} joules is spent."
        return None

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
                over = self._over_day(now, background)
                if over:
                    self._count(who, 'refused')
                    raise OverBudget(over)
                room = self.per_minute * (BACKGROUND_SHARE if background else 1.0)
                if len(self.calls) < room:
                    self.calls.append(now)
                    self._count(who, 'made')
                    if self.daily:
                        self.day['calls'] += 1
                        self._keep_day()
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
                        balance=self.balance, floor=self.floor, daily=self.daily,
                        spent_today=round(self.spent_today(), 1) if self.daily else None)


_DAYS = {}
_DAYS_LOCK = threading.Lock()


def day_budget(root, *, per_minute=PER_MINUTE, floor=None):
    """The one budget everything in this program shares for the day, kept in local/player2/joules-today.json under
    root (a second companion, a test tool and play in one program all draw on the same day)."""
    day_file = Path(root) / 'local' / 'player2' / 'joules-today.json'
    with _DAYS_LOCK:
        budget = _DAYS.get(str(day_file))
        if budget is None:
            budget = _DAYS[str(day_file)] = CallBudget(per_minute, floor=floor, joules=joules_balance,
                                                       daily=daily_joules(), day_file=day_file)
        return budget


def daily_joules():
    """The day's allowance: KOTOR_PLAYER2_JOULES_PER_DAY when set to a number, DAILY_JOULES otherwise."""
    try:
        value = float(os.environ.get('KOTOR_PLAYER2_JOULES_PER_DAY', ''))
        return value if value > 0 else DAILY_JOULES
    except ValueError:
        return DAILY_JOULES


def joules_balance():
    """The player's Player2 joule balance, or None when the app cannot say."""
    from urllib.request import ProxyHandler, build_opener
    from .player2 import api_base
    try:
        with build_opener(ProxyHandler({})).open(api_base() + '/joules', timeout=5) as response:
            value = json.loads(response.read(4096)).get('joules')
            return value if type(value) in (int, float) else None
    except Exception:
        return None
