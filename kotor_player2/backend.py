"""Which model service answers the companion: the Player2 app (the default) or OpenRouter (the owner, 2026-11-19:
"build an open router gate for this ... use AI live open router implementation as a reference example").

Modelled on the owner's AiLive mod (x4_AiLive, ui/addons/ai_influence_chat/aic_uix.lua: BACKENDS, ActiveBackend,
sendNow). Both services serve the same OpenAI-shaped POST /v1/chat/completions; only the address, how a call says who
it is from, and the model differ:

  player2      the Player2 app on this PC; the call carries this game's Game Client ID (player2-game-key), and the
               player chooses the model in the app. Its play time is counted by the health ping.
  openrouter   https://openrouter.ai/api/v1; the call carries the player's own OpenRouter key (Authorization: Bearer).
               The model is the one the player names, or, when they name none, the default model of their OpenRouter
               account (OpenRouter's own rule for a call without one), so the mod still never picks the model.

As in AiLive, the mod carries no cloud key. The player's choice, key and model are theirs, kept on this PC only,
outside every repository, in local/player2/openrouter.json:

  {"use": true, "key": "sk-or-...", "model": "openai/gpt-oss-120b"}     model may be left out

"use" false, or no file, is Player2. The key is better kept in the key locker (locker.py: encrypted, and used for a
call without being handed to the program making it): python tools/key_locker.py add openrouter. A key in the locker
is used before one in the file. The environment overrides each for the test tools: KOTOR_PLAYER2_BACKEND
(player2 | openrouter), OPENROUTER_API_KEY (used before the locker), KOTOR_OPENROUTER_MODEL. (Not a row on the game's Options page: the engine's
page holds five rows and all five are taken; whether it should be one there is the owner's call.)
"""
import json
import os
from pathlib import Path
import re

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
PROVIDERS = ('player2', 'openrouter')
OPENROUTER_BASE = 'https://openrouter.ai/api/v1'
OPENROUTER_FILE = Path('local') / 'player2' / 'openrouter.json'
# Recall stores vectors by the name of the model that made them (player2.EMBED_MODEL). OpenRouter serves the same
# OpenAI model under its own name; asked for the same size, its vectors are the same model's.
OPENROUTER_EMBED_MODEL = 'openai/text-embedding-3-small'
TITLE = 'KotOR Player2 companion'      # OpenRouter's optional app name for a call (X-Title); nothing about the player
MODEL_NAME = re.compile(r'[A-Za-z0-9._:/@+-]{1,120}')
NO_KEY = ('OpenRouter is chosen as the model service, but no OpenRouter key is set. Put yours in the key locker '
          '(python tools/key_locker.py add openrouter), or in local/player2/openrouter.json as "key"; or set "use" '
          'to false for Player2.')


class Route:
    """Where one client's calls go and how they say who they are from. Never shows the key."""

    def __init__(self, provider, *, chat_url, embed_url, health_url, auth, key='', model='', name=None, no_key=None):
        """auth: player2 (this game's ID), bearer (the key itself) or locker (key is only the open locker's token
        for this run; the locker adds the real key). no_key: what to say when there is no key."""
        self.provider, self.chat_url, self.embed_url, self.health_url = provider, chat_url, embed_url, health_url
        self.auth, self.model = auth, model
        self.name = name or provider
        self.no_key = no_key or NO_KEY
        self._key = key

    @property
    def has_key(self):
        return bool(self._key)

    def headers(self, game_client_id, resource=None):
        """The headers a call carries: JSON both ways, and who it is from."""
        headers = {'Content-Type': 'application/json'}
        if self.auth == 'player2':
            headers['player2-game-key'] = game_client_id
            if resource:
                headers['player2-resource'] = resource
        elif self.auth == 'bearer':
            headers['Authorization'] = 'Bearer ' + self._key
            headers['X-Title'] = TITLE
        elif self.auth == 'locker':
            from .locker import TOKEN_HEADER
            headers[TOKEN_HEADER] = self._key
        return headers

    def scrub(self, text):
        """text with the key taken out, should a server ever echo it back in an error."""
        return text.replace(self._key, '[key]') if self._key else text

    def body(self, payload):
        """The request's body: the model goes in only when one is named (an empty name is no name, as in AiLive)."""
        payload = dict(payload)
        if self.model:
            payload['model'] = self.model
        return payload

    def __repr__(self):
        held = ('the locker' if self.auth == 'locker' else 'set') if self._key else 'none'
        return f'Route({self.provider!r}, model={self.model!r}, key={held})'


def player2_route():
    """The Player2 app on this PC. Its address is read at each call (player2.api_base: the app's port file can
    change when the app restarts), so the route holds none."""
    return Route('player2', chat_url=None, embed_url=None, health_url=None, auth='player2', name='Player2')


def openrouter_route(key, model=''):
    return Route('openrouter', chat_url=OPENROUTER_BASE + '/chat/completions',
                 embed_url=OPENROUTER_BASE + '/embeddings', health_url=OPENROUTER_BASE + '/key', auth='bearer',
                 key=key, model=model, name='OpenRouter')


def _kept(root):
    """local/player2/openrouter.json as a dict ({} when there is none or it is not one)."""
    try:
        path = Path(root or PACKAGE_ROOT) / OPENROUTER_FILE
        if path.stat().st_size < 16 * 1024:
            kept = json.loads(path.read_text(encoding='utf-8'))
            return kept if isinstance(kept, dict) else {}
    except (OSError, ValueError):
        pass
    return {}


def provider(root=None):
    """The chosen service: KOTOR_PLAYER2_BACKEND when it names one, else openrouter when the player's file says
    "use": true, else player2."""
    named = os.environ.get('KOTOR_PLAYER2_BACKEND', '').strip().lower()
    if named in PROVIDERS:
        return named
    return 'openrouter' if _kept(root).get('use') is True else 'player2'


def openrouter_choice(root=None):
    """(key, model) for OpenRouter: the environment first, then local/player2/openrouter.json. A model name that is
    not one is left out (the account's default answers)."""
    kept = _kept(root)
    key = os.environ.get('OPENROUTER_API_KEY') or kept.get('key') or ''
    model = os.environ.get('KOTOR_OPENROUTER_MODEL') or kept.get('model') or ''
    key = key.strip() if isinstance(key, str) else ''
    model = model.strip() if isinstance(model, str) else ''
    if key and not re.fullmatch(r'[\x21-\x7e]{8,200}', key):
        key = ''                                    # not a key: no line breaks or spaces get into a header
    if model and not MODEL_NAME.fullmatch(model):
        model = ''
    return key, model


def openrouter_key_set(root=None):
    """Whether an OpenRouter key is there to use (the locker counts even while it waits for its passphrase)."""
    from .locker import Locker
    return bool(openrouter_choice(root)[0]) or Locker(root).has('openrouter')


def active(root=None):
    """The route the chosen service gives, read afresh (a change to the file applies from the next call). For
    OpenRouter: a key in the environment (the test tools), else the key locker's, else the file's."""
    if provider(root) != 'openrouter':
        return player2_route()
    key, model = openrouter_choice(root)
    if not os.environ.get('OPENROUTER_API_KEY'):
        from . import locker
        via = locker.route('openrouter', root, model)
        if via is not None:
            return via
    return openrouter_route(key, model)
