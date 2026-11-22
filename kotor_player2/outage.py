"""When the model service stops answering, the player is told so in the game, with what to do (shipping checklist
item 8, 2026-11-22). Seen 2026-11-21 to 22: Player2's Default model answered HTTP 500 to every call for a day, and a
player would have met only silence.

Every structured call a companion makes passes through watch(): one that a model answered clears the trouble, one
that got no answer at all is kept with what went wrong (player2.py marks each failure with its service and its HTTP
status, or 'unreachable', 'timeout', 'provider' or 'no_key'). A limit of the mod's own (budget.OverBudget) is not
trouble with the service and is left out, as is an answer that came but could not be used: a model did answer.

What the player sees is the game's own notice (engine.GameBridge.hint), not the companion. It is shown at the first
call that fails: a call is already tried again several times inside the client before it fails (player2.py), and a
player who spoke and got silence should know why. Only a busy service (HTTP 429), which clears by itself, waits for
two failures in a row. The same notice is not shown again for ten minutes; when a model answers after one was shown,
the player is told the companion can answer again.
"""
import threading
import time

AGAIN_SECONDS = 600
STREAK = 2
SETUP = "'Set up OpenRouter' in the mod's folder"
# Told only after this many failures in a row: a busy service clears by itself.
SLOW = ('busy',)
LINES = {
    ('Player2', 'no_app'): "Your companion can't answer: start the Player2 app and sign in.",
    ('Player2', 'signed_out'): "Your companion can't answer: sign in to the Player2 app.",
    ('Player2', 'no_credit'): "Your companion can't answer: Player2 is out of joules. Top up, or use OpenRouter.",
    ('Player2', 'busy'): 'Player2 is busy. Your companion will answer again shortly.',
    ('Player2', 'down'): "Player2's model isn't answering. Pick another model in the Player2 app, or use OpenRouter.",
    ('OpenRouter', 'no_key'): 'OpenRouter has no key. Run ' + SETUP + '.',
    ('OpenRouter', 'bad_key'): 'OpenRouter refused your key. Run ' + SETUP + '.',
    ('OpenRouter', 'no_credit'): 'Your OpenRouter credit has run out. Add credit at openrouter.ai.',
    ('OpenRouter', 'busy'): 'OpenRouter is busy. Your companion will answer again shortly.',
    ('OpenRouter', 'down'): "OpenRouter's model isn't answering. Wait, or pick another: " + SETUP + '.',
    ('OpenRouter', 'unreachable'): "Your companion can't reach OpenRouter. Check your internet connection.",
}
BACK = 'Your companion can answer again.'


def kind_of(error):
    """(service, kind) for a failure the player should hear about, or None. kind: no_app, signed_out, no_credit,
    no_key, bad_key, busy, unreachable or down."""
    from .budget import OverBudget
    service, status = getattr(error, 'service', None), getattr(error, 'status', None)
    if isinstance(error, OverBudget) or getattr(error, 'answered', False) or service not in ('Player2', 'OpenRouter') \
            or status is None:
        return None
    if status == 'no_key':
        kind = 'no_key'
    elif status == 'unreachable':
        kind = 'no_app' if service == 'Player2' else 'unreachable'
    elif status == 401:
        kind = 'signed_out' if service == 'Player2' else 'bad_key'
    elif status == 403 and service == 'OpenRouter':
        kind = 'bad_key'
    elif status == 402:
        kind = 'no_credit'
    elif status == 429:
        kind = 'busy'
    else:
        kind = 'down'                        # 5xx, a provider fault, a timeout, a request refused after every retry
    return service, kind


class Outage:
    """The trouble the companion's model service is in, shared by the companions in one game (company.py)."""

    def __init__(self, clock=time.monotonic):
        self.lock = threading.Lock()
        self.clock = clock
        self.trouble = None                  # (service, kind) of the last failure, while nothing has answered since
        self.streak = 0
        self.told = None                     # (service, kind) last shown, and when
        self.told_at = None
        self.back_due = False

    def failed(self, error):
        found = kind_of(error)
        if found is None:
            return
        with self.lock:
            self.streak = self.streak + 1 if self.trouble == found else 1
            self.trouble = found

    def answered(self):
        """A model answered: whatever was wrong is over."""
        with self.lock:
            if self.told is not None:
                self.back_due = True
            self.trouble, self.streak, self.told, self.told_at = None, 0, None, None

    def reachable(self):
        """The Player2 app answered its health ping: it is running and signed in. That says nothing of its model."""
        with self.lock:
            if self.trouble and self.trouble[1] in ('no_app', 'signed_out'):
                self.trouble, self.streak = None, 0
                if self.told and self.told[1] in ('no_app', 'signed_out'):
                    self.told, self.told_at, self.back_due = None, None, True

    def line(self, now=None):
        """The notice to show now, or None. Shown once it is on screen: call shown()."""
        now = self.clock() if now is None else now
        with self.lock:
            if self.back_due and self.trouble is None:
                return BACK
            if self.trouble is None or (self.trouble[1] in SLOW and self.streak < STREAK):
                return None
            if self.told == self.trouble and now - self.told_at < AGAIN_SECONDS:
                return None
            return LINES.get(self.trouble)

    def shown(self, line, now=None):
        now = self.clock() if now is None else now
        with self.lock:
            if line == BACK:
                self.back_due = False
            elif self.trouble is not None:
                self.told, self.told_at = self.trouble, now

    def watch(self, client):
        """The same client, with every structured call it makes reported here."""
        real = getattr(client, '_structured', None)
        if real is None or getattr(real, 'outage_watched', False):
            return client
        from .player2 import Player2Error

        def watched(*args, **named):
            try:
                answer = real(*args, **named)
            except Player2Error as error:
                self.failed(error)
                raise
            self.answered()
            return answer
        watched.outage_watched = True
        client._structured = watched
        return client
