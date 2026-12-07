"""Lazy Multi-Player NPC Cards, LRU Relations, Fading Prose Memory & On-Demand RoleRAG (`AILIVE-1`).

Ported from the `KennyG1990/x4_AiLive` architecture (`aic_uix.lua`, `aic_memory.lua`,
`aic_cardcodec.lua`, `SPEC-409`):
- Zero background LLM polling when shards or NPCs are idle (`0` calls/hour).
- Lazy on-demand NPC Card files (`<= 12 KB` JSON under `<state_dir>/npc_cards/`) minted
  only when a player actually interacts with that NPC.
- Multi-player Card split: shared NPC state (`traits`, `world_memories`, `mem_prose`,
  `ledger`, `receipts`) plus an LRU-capped `relations[player_name]` table (`<= 32` players)
  so independent players build distinct trust/fear/debt histories with every NPC.
"""
from __future__ import annotations

from collections import Counter, OrderedDict
import hashlib
import json
import math
import os
from pathlib import Path
import re
import threading
import time

MAX_CARD_BYTES = 12288          # 12 KB hard ceiling per serialized NPC Card
MAX_PLAYER_RELATIONS = 32       # LRU player relation cap per NPC Card
MAX_PROSE_MEMORIES = 16
MAX_WORLD_MEMORIES = 10
MAX_SECRETS_PER_CARD = 12
MAX_RECEIPTS = 6
MAX_DEEDS_PER_RELATION = 3

CARD_VERSION = 1
DEFAULT_MAX_CARD_CACHE = 256

_WORD_RE = re.compile(r'[a-z0-9]{2,}')

_HIGH_DUTY_FACTIONS: frozenset[str] = frozenset((
    'jedi_order', 'sith_academy', 'republic_fleet', 'mandalorians', 'genoharadan', 'czerka_corp',
))
_HIGH_GREED_FACTIONS: frozenset[str] = frozenset((
    'the_exchange', 'black_vulkars', 'czerka_corp', 'hunters_lodge',
))
_OPSEC_ROLES: frozenset[str] = frozenset(('secret', 'commander', 'officer', 'leader', 'agent'))


def sanitize_npc_key(raw_key: str) -> str:
    """Normalize an NPC key cleanly into a filesystem-safe identifier."""
    txt = str(raw_key or '').strip().lower()
    cleaned = re.sub(r'[^a-z0-9_.-]+', '_', txt).strip('._-')
    if cleaned:
        return cleaned[:80]
    digest = hashlib.sha256(txt.encode('utf-8', 'replace')).hexdigest()[:16]
    return f'npc_{digest}'


def default_traits_for_npc(npc_key: str, *, role: str = 'npc', faction_id: str = '') -> dict[str, int]:
    """Derive deterministic D&D traits `{duty, suspicion, greed, nerve}` (`1..10`) for an NPC."""
    digest = hashlib.sha256(str(npc_key or 'npc').lower().encode('utf-8', 'replace')).digest()
    duty = 3 + (digest[0] % 6)
    suspicion = 3 + (digest[1] % 6)
    greed = 2 + (digest[2] % 7)
    nerve = 3 + (digest[3] % 6)

    fid = str(faction_id or '').strip().lower()
    rl = str(role or 'npc').strip().lower()
    if fid in _HIGH_DUTY_FACTIONS or rl in _OPSEC_ROLES:
        duty = max(duty, 7)
    if rl == 'secret' or fid == 'genoharadan':
        suspicion = max(suspicion, 7)
        duty = max(duty, 8)
    if fid in _HIGH_GREED_FACTIONS or rl in ('quartermaster', 'merchant', 'vendor', 'smuggler'):
        greed = max(greed, 7)
    if rl in ('commander', 'leader', 'champion', 'boss'):
        nerve = max(nerve, 7)
    return {
        'duty': int(max(1, min(10, duty))),
        'suspicion': int(max(1, min(10, suspicion))),
        'greed': int(max(1, min(10, greed))),
        'nerve': int(max(1, min(10, nerve))),
    }


def _fresh_card(
    npc_key: str,
    *,
    name: str,
    role: str,
    faction_id: str = '',
    zone_id: str = '',
    rank_tier: int = 1,
    traits: dict | None = None,
    now: float | None = None,
) -> dict:
    ts = float(time.time() if now is None else now)
    safe_key = sanitize_npc_key(npc_key)
    base_traits = default_traits_for_npc(safe_key, role=role, faction_id=faction_id)
    if isinstance(traits, dict):
        for tk in ('duty', 'suspicion', 'greed', 'nerve'):
            if tk in traits:
                try:
                    base_traits[tk] = max(1, min(10, int(traits[tk])))
                except (TypeError, ValueError):
                    pass
    return {
        'version': CARD_VERSION,
        'npc_key': safe_key,
        'name': ' '.join(str(name or 'Arbiter').split())[:48] or 'Arbiter',
        'role': str(role or 'npc').strip().lower()[:32] or 'npc',
        'faction_id': str(faction_id or '').strip().lower()[:32],
        'zone_id': str(zone_id or '').strip().lower()[:32],
        'rank_tier': max(1, min(5, int(rank_tier or 1))),
        'traits': base_traits,
        'world_memories': [],
        'mem_prose': [],
        'ledger': [],
        'receipts': [],
        'relations': {},
        'updated_at': round(ts, 2),
    }


def _prune_lru_relations(card: dict, *, keep_player: str = '', max_relations: int = MAX_PLAYER_RELATIONS) -> None:
    rels = card.get('relations')
    if not isinstance(rels, dict):
        card['relations'] = {}
        return
    if len(rels) <= max_relations:
        return
    keep_low = str(keep_player or '').strip().lower()
    ordered = sorted(
        rels.items(),
        key=lambda kv: (
            1 if str(kv[0]).strip().lower() == keep_low else 0,
            float((kv[1] or {}).get('last_seen') or 0.0),
            str(kv[0]),
        ),
        reverse=True,
    )
    card['relations'] = dict(ordered[:max_relations])


def _serialized_len(card: dict) -> int:
    return len(json.dumps(card, separators=(',', ':'), ensure_ascii=True).encode('utf-8'))


def compact_card_to_limit(card: dict, *, keep_player: str = '', max_bytes: int = MAX_CARD_BYTES) -> dict:
    """Enforce hard byte & list caps without losing core traits or active player relations."""
    if not isinstance(card, dict):
        return _fresh_card('unknown', name='Arbiter', role='npc')
    if not isinstance(card.get('traits'), dict):
        card['traits'] = default_traits_for_npc(card.get('npc_key', 'npc'), role=card.get('role', 'npc'), faction_id=card.get('faction_id', ''))
    else:
        for tk in ('duty', 'suspicion', 'greed', 'nerve'):
            if tk not in card['traits']:
                card['traits'][tk] = 5
            else:
                card['traits'][tk] = max(1, min(10, int(card['traits'][tk])))

    card['mem_prose'] = list(card.get('mem_prose') or ())[-MAX_PROSE_MEMORIES:]
    card['world_memories'] = list(card.get('world_memories') or ())[-MAX_WORLD_MEMORIES:]
    card['ledger'] = list(card.get('ledger') or ())[-MAX_SECRETS_PER_CARD:]
    card['receipts'] = list(card.get('receipts') or ())[-MAX_RECEIPTS:]
    _prune_lru_relations(card, keep_player=keep_player, max_relations=MAX_PLAYER_RELATIONS)

    keep_low = str(keep_player or '').strip().lower()
    while _serialized_len(card) > max_bytes:
        if card['mem_prose']:
            # Evict lowest-(strength * importance) then oldest prose entry first.
            worst_idx = min(
                range(len(card['mem_prose'])),
                key=lambda i: (
                    float((card['mem_prose'][i] or {}).get('strength', 1.0))
                    * float((card['mem_prose'][i] or {}).get('importance', 0.5)),
                    float((card['mem_prose'][i] or {}).get('ts', 0.0)),
                ),
            )
            card['mem_prose'].pop(worst_idx)
            continue
        if card['world_memories']:
            card['world_memories'].pop(0)
            continue
        if card['receipts']:
            card['receipts'].pop(0)
            continue
        if len(card['relations']) > 1:
            victim = min(
                (k for k in card['relations'] if str(k).strip().lower() != keep_low),
                key=lambda k: float((card['relations'].get(k) or {}).get('last_seen') or 0.0),
                default='',
            )
            if victim:
                card['relations'].pop(victim, None)
                continue
        if card['ledger']:
            card['ledger'].pop(0)
            continue
        break
    return card


def fade_memories(card: dict, *, now: float | None = None, half_life_sec: float = 7200.0) -> dict:
    """Apply time decay to ephemeral prose memories while preserving high-importance beats."""
    ts = float(time.time() if now is None else now)
    hl = max(60.0, float(half_life_sec))
    kept = []
    for item in card.get('mem_prose') or ():
        if not isinstance(item, dict) or not item.get('text'):
            continue
        entry = dict(item)
        prev_ts = float(entry.get('last_decay_at') or entry.get('ts') or ts)
        dt = max(0.0, ts - prev_ts)
        imp = max(0.05, min(1.0, float(entry.get('importance') or 0.5)))
        if dt > 0.0:
            decay_factor = math.pow(0.5, dt / (hl * (0.5 + imp)))
            entry['strength'] = round(float(entry.get('strength') or 1.0) * decay_factor, 4)
            entry['last_decay_at'] = round(ts, 2)
        if float(entry.get('strength') or 0.0) >= 0.08 or imp >= 0.9:
            kept.append(entry)
    card['mem_prose'] = kept[-MAX_PROSE_MEMORIES:]
    return card


def append_prose_memory(card: dict, text: str, *, importance: float = 0.5, tags=(), now: float | None = None) -> dict:
    """Record a bounded natural-prose memory item onto `card['mem_prose']`."""
    ts = float(time.time() if now is None else now)
    clean = ' '.join(str(text or '').split())[:160]
    if not clean:
        return card
    fade_memories(card, now=ts)
    mems = list(card.get('mem_prose') or ())
    mems.append({
        'text': clean,
        'importance': round(max(0.05, min(1.0, float(importance))), 2),
        'strength': 1.0,
        'tags': [str(t)[:24] for t in (tags or ()) if str(t).strip()][:4],
        'ts': round(ts, 2),
        'last_decay_at': round(ts, 2),
    })
    card['mem_prose'] = mems[-MAX_PROSE_MEMORIES:]
    card['updated_at'] = round(ts, 2)
    return compact_card_to_limit(card)


def append_world_memory(card: dict, text: str, *, now: float | None = None) -> dict:
    ts = float(time.time() if now is None else now)
    clean = ' '.join(str(text or '').split())[:140]
    if not clean:
        return card
    wm = list(card.get('world_memories') or ())
    if not wm or wm[-1].get('text') != clean:
        wm.append({'text': clean, 'ts': round(ts, 2)})
    card['world_memories'] = wm[-MAX_WORLD_MEMORIES:]
    card['updated_at'] = round(ts, 2)
    return compact_card_to_limit(card)


def record_rejection_receipt(card: dict, reason: str, *, action: str = '', now: float | None = None) -> dict:
    ts = float(time.time() if now is None else now)
    clean_reason = ' '.join(str(reason or '').split())[:140]
    if not clean_reason:
        return card
    rec = list(card.get('receipts') or ())
    rec.append({'action': str(action or '')[:32], 'reason': clean_reason, 'ts': round(ts, 2)})
    card['receipts'] = rec[-MAX_RECEIPTS:]
    card['updated_at'] = round(ts, 2)
    return compact_card_to_limit(card)


def get_player_relation(card: dict, player_name: str) -> dict:
    pname = str(player_name or '').strip()
    rels = card.get('relations') or {}
    if pname in rels and isinstance(rels[pname], dict):
        return rels[pname]
    low = pname.lower()
    for k, v in rels.items():
        if str(k).strip().lower() == low and isinstance(v, dict):
            return v
    return {'trust': 0, 'fear': 0, 'debt': 0, 'deeds': [], 'last_seen': 0.0}


def update_player_relation(
    card: dict,
    player_name: str,
    *,
    trust_delta: float = 0.0,
    fear_delta: float = 0.0,
    debt_delta: float = 0.0,
    deed: str = '',
    now: float | None = None,
) -> dict:
    """Mutate an individual player's relation bucket and refresh LRU timestamp."""
    ts = float(time.time() if now is None else now)
    pname = ' '.join(str(player_name or 'Traveller').split())[:48] or 'Traveller'
    rels = card.setdefault('relations', {})
    # Preserve case-insensitive match if already stored under slightly different casing
    target_key = pname
    low = pname.lower()
    for existing_k in list(rels.keys()):
        if str(existing_k).strip().lower() == low:
            target_key = existing_k
            break
    cur = dict(rels.get(target_key) or {'trust': 0, 'fear': 0, 'debt': 0, 'deeds': [], 'last_seen': 0.0})
    cur['trust'] = max(-100, min(100, int(round(float(cur.get('trust') or 0) + float(trust_delta)))))
    cur['fear'] = max(0, min(100, int(round(float(cur.get('fear') or 0) + float(fear_delta)))))
    cur['debt'] = max(-10000, min(10000, int(round(float(cur.get('debt') or 0) + float(debt_delta)))))
    deeds = list(cur.get('deeds') or ())
    clean_deed = ' '.join(str(deed or '').split())[:96]
    if clean_deed:
        deeds = [d for d in deeds if d != clean_deed] + [clean_deed]
    cur['deeds'] = deeds[-MAX_DEEDS_PER_RELATION:]
    cur['last_seen'] = round(ts, 2)
    rels[target_key] = cur
    card['updated_at'] = round(ts, 2)
    _prune_lru_relations(card, keep_player=target_key, max_relations=MAX_PLAYER_RELATIONS)
    return compact_card_to_limit(card, keep_player=target_key)


class NpcCardStore:
    """Atomic, lazy on-demand NPC Card store under `<state_dir>/npc_cards/`."""

    def __init__(self, state_dir, *, lock=None, max_cache_entries: int = DEFAULT_MAX_CARD_CACHE):
        self.state_dir = Path(state_dir)
        self.cards_dir = self.state_dir / 'npc_cards'
        self.lock = lock if lock is not None else threading.RLock()
        self._max_cache_entries = max(1, int(max_cache_entries or DEFAULT_MAX_CARD_CACHE))
        self._cache: OrderedDict[str, dict] = OrderedDict()
        self.minted_count: int = 0
        self.corrupt_recovered: int = 0

    def _cache_put_unlocked(self, skey: str, card: dict) -> None:
        self._cache[skey] = card
        self._cache.move_to_end(skey)
        while len(self._cache) > self._max_cache_entries:
            self._cache.popitem(last=False)

    def path_for(self, npc_key: str) -> Path:
        return self.cards_dir / f'{sanitize_npc_key(npc_key)}.json'

    def existing_keys(self) -> list[str]:
        if not self.cards_dir.is_dir():
            return []
        return sorted(p.stem for p in self.cards_dir.glob('*.json') if p.is_file())

    def get_if_exists(self, npc_key: str) -> dict | None:
        skey = sanitize_npc_key(npc_key)
        with self.lock:
            if skey in self._cache:
                self._cache.move_to_end(skey)
                return json.loads(json.dumps(self._cache[skey]))
            path = self.path_for(skey)
            if not path.is_file():
                return None
            try:
                raw = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(raw, dict) and raw.get('npc_key'):
                    self._cache_put_unlocked(skey, raw)
                    return json.loads(json.dumps(raw))
            except (OSError, ValueError, TypeError):
                return None
        return None

    def load_or_mint(
        self,
        npc_key: str,
        *,
        name: str = 'Arbiter',
        role: str = 'npc',
        faction_id: str = '',
        zone_id: str = '',
        rank_tier: int = 1,
        traits: dict | None = None,
        now: float | None = None,
    ) -> dict:
        skey = sanitize_npc_key(npc_key)
        with self.lock:
            path = self.path_for(skey)
            loaded = None
            if path.is_file():
                try:
                    raw = json.loads(path.read_text(encoding='utf-8'))
                    if isinstance(raw, dict) and isinstance(raw.get('traits'), dict) and isinstance(raw.get('relations'), dict):
                        loaded = raw
                    else:
                        self.corrupt_recovered += 1
                except (OSError, ValueError, TypeError):
                    self.corrupt_recovered += 1
            elif skey in self._cache:
                loaded = json.loads(json.dumps(self._cache[skey]))

            if loaded is None:
                loaded = _fresh_card(
                    skey, name=name, role=role, faction_id=faction_id,
                    zone_id=zone_id, rank_tier=rank_tier, traits=traits, now=now,
                )
                self.minted_count += 1
                compact_card_to_limit(loaded)
                self._write_unlocked(skey, loaded)
            else:
                compact_card_to_limit(loaded)
            self._cache_put_unlocked(skey, loaded)
            return json.loads(json.dumps(loaded))

    def _write_unlocked(self, skey: str, card: dict) -> None:
        self.cards_dir.mkdir(parents=True, exist_ok=True)
        path = self.path_for(skey)
        compact_card_to_limit(card)
        text = json.dumps(card, separators=(',', ':'), ensure_ascii=True)
        tmp = self.cards_dir / f'.{skey}.tmp-{os.getpid()}'
        tmp.write_text(text, encoding='utf-8')
        os.replace(tmp, path)

    def save(self, card: dict, *, keep_player: str = '') -> dict:
        skey = sanitize_npc_key(card.get('npc_key') or 'npc')
        card['npc_key'] = skey
        with self.lock:
            compact_card_to_limit(card, keep_player=keep_player)
            self._write_unlocked(skey, card)
            self._cache_put_unlocked(skey, json.loads(json.dumps(card)))
            return json.loads(json.dumps(card))


def load_or_mint_card(
    store: NpcCardStore,
    npc_key: str,
    *,
    name: str = 'Arbiter',
    role: str = 'npc',
    faction_id: str = '',
    zone_id: str = '',
    rank_tier: int = 1,
    traits: dict | None = None,
    now: float | None = None,
) -> dict:
    return store.load_or_mint(
        npc_key, name=name, role=role, faction_id=faction_id,
        zone_id=zone_id, rank_tier=rank_tier, traits=traits, now=now,
    )


def _cosine_vectors(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (na * nb)


def _token_cosine(query_txt: str, item_txt: str) -> float:
    qa = _WORD_RE.findall(str(query_txt or '').lower())
    qb = _WORD_RE.findall(str(item_txt or '').lower())
    if not qa or not qb:
        return 0.0
    ca = Counter(qa)
    cb = Counter(qb)
    overlap = sum(ca[w] * cb[w] for w in (ca.keys() & cb.keys()))
    if overlap <= 0:
        return 0.0
    na = math.sqrt(sum(v * v for v in ca.values()))
    nb = math.sqrt(sum(v * v for v in cb.values()))
    return overlap / max(1e-6, na * nb)


class NpcRoleRag:
    """On-demand memory & secret retriever using Player2 embeddings with offline lexical fallback."""

    def __init__(self, embed_fn=None):
        self.embed_fn = embed_fn
        self.embed_calls = 0

    def retrieve(self, card: dict, query: str, *, top_k: int = 3, embed_fn=None) -> list[dict]:
        """Rank relevant prose, world memories, and ledger summaries strictly on active interaction."""
        fn = embed_fn or self.embed_fn
        candidates: list[dict] = []
        for m in card.get('mem_prose') or ():
            if isinstance(m, dict) and m.get('text'):
                candidates.append({
                    'kind': 'prose',
                    'text': str(m['text']),
                    'weight': float(m.get('strength') or 1.0) * (0.6 + float(m.get('importance') or 0.5)),
                })
        for w in card.get('world_memories') or ():
            if isinstance(w, dict) and w.get('text'):
                candidates.append({'kind': 'world', 'text': str(w['text']), 'weight': 1.0})
        for s in card.get('ledger') or ():
            if isinstance(s, dict) and s.get('summary'):
                candidates.append({'kind': 'secret', 'text': str(s['summary']), 'weight': 1.15})
        if not candidates:
            return []

        qtxt = str(query or '').strip()
        vectors = None
        if callable(fn) and qtxt:
            try:
                texts = [qtxt] + [c['text'] for c in candidates]
                vecs = fn(texts)
                if isinstance(vecs, list) and len(vecs) == len(texts):
                    vectors = vecs
                    self.embed_calls += 1
            except Exception:
                vectors = None

        scored = []
        for idx, cand in enumerate(candidates):
            if vectors is not None:
                sim = max(0.0, _cosine_vectors(vectors[0], vectors[idx + 1]))
            else:
                sim = _token_cosine(qtxt, cand['text']) if qtxt else 0.0
            score = (sim + 0.08) * cand['weight']
            scored.append((score, idx, cand))
        scored.sort(key=lambda it: (it[0], -it[1]), reverse=True)
        k = max(1, int(top_k or 3))
        return [{'kind': it[2]['kind'], 'text': it[2]['text'], 'score': round(it[0], 4)} for it in scored[:k]]
