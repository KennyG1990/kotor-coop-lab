"""Need-to-Know Knowledge Ledgers, OPSEC & Zero-Cost Hierarchical Gossip (`AILIVE-2`).

Ported from `KennyG1990/x4_AiLive` (`aic_knowledge.lua`, `aic_gossip.lua`, `aic_people.lua`):
- Real world events mint bounded secrets (`max 12` per knower Card) ONLY onto direct
  witnesses and faction superiors (`mint_secret`); uninvolved NPCs remain ignorant.
- Post-conversation `propagate_mess_talk` costs `$0` extra LLM calls, spreading upward to
  faction superiors (`0.6x` `HEARD` weight) and across to peers (`0.5x` `HEARD` weight)
  — NEVER downward to subordinates — with a deterministic threat/insult propagation floor.
- Covert/OPSEC NPCs (`duty >= 7` or `role == 'secret'`) block `operational+` secret leaks
  even under pressure unless `is_loose_lips(card)` (`duty <= 3 and suspicion <= 4`) holds.
"""
from __future__ import annotations

import time

from . import ailive_cards as cards_mod

SECRET_TIERS: dict[str, int] = {
    'routine': 1,
    'operational': 2,
    'strategic': 3,
    'crown': 4,
}


def is_loose_lips(card: dict) -> bool:
    """True only for undisciplined low-duty, low-suspicion NPCs who blurt secrets."""
    traits = (card or {}).get('traits') or {}
    return int(traits.get('duty', 5)) <= 3 and int(traits.get('suspicion', 5)) <= 4


def _add_secret_to_card(card: dict, secret_entry: dict) -> None:
    ledger = [s for s in (card.get('ledger') or ()) if isinstance(s, dict) and s.get('secret_id') != secret_entry['secret_id']]
    ledger.append(dict(secret_entry))
    card['ledger'] = ledger[-cards_mod.MAX_SECRETS_PER_CARD:]


def mint_secret(
    store: cards_mod.NpcCardStore,
    secret_id: str,
    summary: str,
    *,
    tier: str = 'operational',
    faction_id: str = '',
    witness_keys: list[str] | tuple[str, ...] = (),
    superior_keys: list[str] | tuple[str, ...] = (),
    subject_player: str = '',
    now: float | None = None,
) -> dict:
    """Record a compartmentalized secret (`max 12` per Card) strictly onto witnesses & superiors."""
    ts = float(time.time() if now is None else now)
    t_norm = str(tier or 'operational').strip().lower()
    if t_norm not in SECRET_TIERS:
        t_norm = 'operational'
    sid = cards_mod.sanitize_npc_key(secret_id or f'sec_{int(ts)}')[:48]
    entry = {
        'secret_id': sid,
        'tier': t_norm,
        'faction_id': str(faction_id or '').strip().lower()[:32],
        'subject_player': str(subject_player or '').strip()[:48],
        'summary': ' '.join(str(summary or '').split())[:130],
        'minted_at': round(ts, 2),
    }

    written_keys: list[str] = []
    targets = []
    for k in tuple(witness_keys or ()) + tuple(superior_keys or ()):
        sk = cards_mod.sanitize_npc_key(k)
        if sk not in targets:
            targets.append(sk)
    for sk in targets:
        card = store.load_or_mint(sk, name=sk, role='officer', faction_id=entry['faction_id'], now=ts)
        _add_secret_to_card(card, entry)
        cards_mod.append_prose_memory(card, f"Briefed secret [{t_norm}]: {entry['summary']}", importance=0.85, now=ts)
        store.save(card)
        written_keys.append(sk)

    return {'secret': entry, 'knowers': written_keys}


def propagate_mess_talk(
    store: cards_mod.NpcCardStore,
    speaker_key: str,
    *,
    player_name: str,
    rumor_text: str,
    trust_shift: float = 0.0,
    fear_shift: float = 0.0,
    tone: dict | None = None,
    tell_others: bool | None = None,
    secret_id: str = '',
    peer_keys: list[str] | tuple[str, ...] = (),
    superior_keys: list[str] | tuple[str, ...] = (),
    subordinate_keys: list[str] | tuple[str, ...] = (),
    now: float | None = None,
) -> dict:
    """Propagate post-conversation rumors upward & across a faction hierarchy (`$0` LLM calls)."""
    ts = float(time.time() if now is None else now)
    sp_key = cards_mod.sanitize_npc_key(speaker_key)
    speaker = store.load_or_mint(sp_key, name=speaker_key, now=ts)
    speaker_fid = str(speaker.get('faction_id') or '').strip().lower()
    t = tone or {}

    # Deterministic threat/insult floor propagates even if LLM omitted tell_others
    hostile_floor = int(t.get('threat') or 0) > 0 or int(t.get('insult') or 0) > 0 or int(t.get('hostility') or 0) >= 35
    should_spread = bool(tell_others) or hostile_floor
    if not should_spread:
        return {
            'propagated': False,
            'recipients': [],
            'blocked_subordinates': [cards_mod.sanitize_npc_key(k) for k in (subordinate_keys or ())],
            'secret_leaked': False,
            'opsec_blocked': False,
            'llm_calls': 0,
        }

    # Check OPSEC if a specific secret is being gossiped
    leaked_secret = None
    opsec_blocked = False
    if secret_id:
        sec_obj = next((s for s in (speaker.get('ledger') or ()) if s.get('secret_id') == secret_id), None)
        if sec_obj is not None:
            tier_rank = SECRET_TIERS.get(str(sec_obj.get('tier') or 'operational'), 2)
            duty = int((speaker.get('traits') or {}).get('duty', 5))
            sp_role = str(speaker.get('role') or 'npc').lower()
            if tier_rank >= 2 and (duty >= 7 or sp_role == 'secret') and not is_loose_lips(speaker):
                opsec_blocked = True
            else:
                leaked_secret = sec_obj

    base_trust = float(trust_shift or 0.0)
    if hostile_floor and base_trust == 0.0:
        base_trust = -14.0
    base_fear = float(fear_shift or 0.0)
    if int(t.get('threat') or 0) > 0 and base_fear == 0.0:
        base_fear = 8.0

    recipients: list[dict] = []
    # Never propagate downward to subordinates; only peers (0.5x) and superiors (0.6x) in same faction.
    targets = [(k, 'superior', 0.6) for k in (superior_keys or ())] + [(k, 'peer', 0.5) for k in (peer_keys or ())]
    seen: set[str] = {sp_key}
    clean_rumor = ' '.join(str(rumor_text or f'{player_name} made waves in mess talk.').split())[:120]

    for raw_k, rel_kind, weight in targets:
        tk = cards_mod.sanitize_npc_key(raw_k)
        if tk in seen:
            continue
        seen.add(tk)
        hearer = store.load_or_mint(tk, name=raw_k, faction_id=speaker_fid, now=ts)
        hearer_fid = str(hearer.get('faction_id') or '').strip().lower()
        if speaker_fid and hearer_fid and hearer_fid != speaker_fid:
            continue
        dt_trust = round(base_trust * weight) if base_trust else 0
        dt_fear = round(base_fear * weight) if base_fear else 0
        cards_mod.update_player_relation(
            hearer,
            player_name,
            trust_delta=dt_trust,
            fear_delta=dt_fear,
            deed=f"HEARD({speaker.get('name')}): {clean_rumor[:55]}",
            now=ts,
        )
        cards_mod.append_prose_memory(
            hearer,
            f"HEARD from {speaker.get('name')}: {clean_rumor}",
            importance=0.6,
            tags=('gossip', rel_kind),
            now=ts,
        )
        if leaked_secret is not None:
            _add_secret_to_card(hearer, leaked_secret)
        store.save(hearer, keep_player=player_name)
        recipients.append({'npc_key': tk, 'relation': rel_kind, 'trust_delta': dt_trust})

    return {
        'propagated': True,
        'recipients': recipients,
        'blocked_subordinates': [cards_mod.sanitize_npc_key(k) for k in (subordinate_keys or ())],
        'secret_leaked': leaked_secret is not None,
        'opsec_blocked': opsec_blocked,
        'llm_calls': 0,
    }


def resolve_known_intel(card: dict, *, max_tier: str = 'crown') -> list[dict]:
    """Return secrets known to `card` at or below `max_tier`, newest first."""
    cap_rank = SECRET_TIERS.get(str(max_tier or 'crown').strip().lower(), 4)
    out = [
        dict(s)
        for s in (card.get('ledger') or ())
        if isinstance(s, dict) and SECRET_TIERS.get(str(s.get('tier') or 'routine'), 1) <= cap_rank
    ]
    out.reverse()
    return out
