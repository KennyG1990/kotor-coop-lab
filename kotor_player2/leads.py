"""Leads that come to the player (GUIDE-3).

The galaxy reaches out instead of waiting in a menu. A lead is something in the world that points somewhere physical:
a faction emissary who walks up, a comlink call from a contact, a courier from the job board, a datapad on a fallen
enemy, or a bounty notice. Code decides when a lead fires and where it points; the model, through Player2 or
OpenRouter, only words it in character, and every lead has a written fallback line.

Rules kept here, so they hold whatever the model says:
- every lead names a real person and a real place the player can reach at their level;
- each lead is recorded on the player, fires once, and can be followed up (arrived, followed, done or withdrawn);
- leads are capped per player per hour, with a gap between them;
- leads vary between players and playthroughs: which faction reaches out depends on deeds, alignment, class,
  standing, where the player is, and a random draw;
- no lead uses a command name or a UI instruction.
"""
from __future__ import annotations

import re
import time

from . import factions as factions_mod
from . import quest_journal

LEADS_PER_HOUR = 3
MIN_GAP_SEC = 180.0
HOUR_SEC = 3600.0
LEVEL_SLACK = 2             # a lead may point to a zone up to this many levels above the player
KEEP_LEADS = 40
FIRST_WORK_DELAY_SEC = 75.0  # a fresh arrival hears about work this long after reaching a hub
SETTLE_SEC = 45.0            # no lead in a newcomer's first moments in a zone, while the greeter and locals speak
COURIER_STAY_SEC = 90.0      # an emissary or courier stays this long before walking off
LEVEL_MARKS_K1 = (3, 5, 8, 11, 14, 17)
LEVEL_MARKS_EXT = LEVEL_MARKS_K1 + (20, 24, 28, 32, 36, 40, 45)
NOTICED_REP = 50            # standing at which a faction the player has not joined notices them
DATAPAD_CHANCE = 0.10
DATAPAD_GAP_SEC = 900.0
SPOKEN_MAX = 240

FORMS = ('call', 'emissary', 'courier', 'datapad', 'notice')
OPEN_STATES = ('open', 'arrived', 'followed')

# Which kinds of player each faction notices. Trait weights read the chronicle's deed traits; `align` leans the
# score towards light (+) or dark (-) players; `classes` are the base classes the faction looks for.
FACTION_AFFINITY = {
    'jedi_order': dict(traits=dict(honorable=2.0, merciful=2.0, scholar=1.0), align=1.0,
                       classes=('consular', 'guardian', 'sentinel')),
    'sith_academy': dict(traits=dict(ruthless=2.0, corrupt=1.0, defector=1.0), align=-1.0,
                         classes=('consular', 'guardian', 'sentinel')),
    'hidden_beks': dict(traits=dict(merciful=1.0, diplomat=1.0), align=0.3, classes=('scoundrel', 'scout')),
    'black_vulkars': dict(traits=dict(ruthless=2.0), align=-0.5, classes=('soldier',)),
    'the_exchange': dict(traits=dict(corrupt=2.0, ruthless=1.0), align=-0.7, classes=('scoundrel',)),
    'hunters_lodge': dict(traits=dict(hunter=3.0), align=0.0, classes=('scout', 'soldier')),
    'czerka_corp': dict(traits=dict(corrupt=1.0, scholar=1.0), align=-0.3, classes=('scoundrel', 'scout')),
    'sand_people': dict(traits=dict(hunter=1.0, defector=1.0), align=0.0, classes=('soldier',)),
    'wookiee_resistance': dict(traits=dict(merciful=1.0, honorable=1.0), align=0.5, classes=('soldier', 'scout')),
    'genoharadan': dict(traits=dict(hunter=2.0, ruthless=1.0), align=0.0, classes=('scoundrel', 'scout')),
    'republic_fleet': dict(traits=dict(honorable=1.0, diplomat=2.0), align=0.5, classes=('soldier',)),
    'mandalorians': dict(traits=dict(hunter=1.0, honorable=1.0), align=0.0, classes=('soldier',)),
}

# Who would pay for what a fallen enemy carried: words in a camp's name -> factions at odds with them. Beasts carry
# no datapads, so camps that match nothing here drop none.
DATAPAD_BUYERS = (
    (('dark jedi', 'dark acolyte', 'inquisitor', 'rakata', 'trayus', 'temple guard'), ('jedi_order', 'republic_fleet')),
    (('sith',), ('republic_fleet', 'jedi_order')),
    (('czerka', 'slaver'), ('wookiee_resistance',)),
    (('exchange',), ('hidden_beks', 'hunters_lodge')),
    (('vulkar',), ('hidden_beks',)),
    (('bek',), ('black_vulkars',)),
    (('mandalorian',), ('republic_fleet',)),
    (('vaklu',), ('republic_fleet',)),
    (('gammorean', 'raider', 'gang', 'serocco', 'marauder'), ('hunters_lodge', 'czerka_corp')),
    (('droid',), ('czerka_corp',)),
)

COURIER_NAMES = ('Tavi', 'Moro', 'Seska', 'Jun Ralo', 'Pell', 'Ressa Vin', 'Dorn', 'Kael Brin', 'Ivra', 'Sollo',
                 'Bexa Tor', 'Orrin', 'Talla Vey', 'Gesh', 'Mira Coss', 'Vant', 'Nyle Ardo', 'Sefi', 'Corvan',
                 'Lisk Mabe', 'Ondra', 'Halm', 'Yeva Quill', 'Tobin Rusk', 'Asha Dren', 'Kip', 'Varra',
                 'Edda Lorn', 'Rhet', 'Zun Palo')

_META_RE = re.compile(
    r"(\bmenus?\b|\bbuttons?\b|\bclick|\bpress\b|\bcommand|\bjournal\b|\bquest ?log\b|\binventory\b|\bhotkey|"
    r"\bkeybind|\bUI\b|\bHUD\b|\btab\b|[!/]\w|\[|\])",
    re.IGNORECASE,
)
_STOP = {
    'the', 'of', 'on', 'at', 'and', 'a', 'an', 'to', 'master', 'lord', 'captain', 'chief', 'grand', 'district',
    'pad', 'landing', 'base', 'office', 'village', 'station', 'east', 'west', 'north', 'south', 'upper', 'lower',
}


def now_ts() -> float:
    return time.time()


# --- the record on the player ---

def book(prec: dict) -> dict:
    """The player's lead book, self-healing: `leads` (records, newest last) and `keys` (triggers already fired)."""
    if not isinstance(prec, dict):
        return dict(leads=[], keys=[])
    b = prec.get('lead_book')
    if not isinstance(b, dict):
        b = {}
        prec['lead_book'] = b
    leads = [r for r in (b.get('leads') or ()) if isinstance(r, dict) and r.get('id')]
    b['leads'] = leads[-KEEP_LEADS:]
    b['keys'] = [str(k) for k in (b.get('keys') or ()) if k][-200:]
    return b


def has_key(prec: dict, key: str) -> bool:
    return str(key) in book(prec)['keys']


def consume_key(prec: dict, key: str) -> None:
    b = book(prec)
    if str(key) not in b['keys']:
        b['keys'].append(str(key))


def can_fire(prec: dict, now: float) -> tuple[bool, str]:
    """The per-player cap: at most LEADS_PER_HOUR in any hour, and MIN_GAP_SEC between two leads."""
    times = sorted(float(r.get('at') or 0.0) for r in book(prec)['leads'])
    recent = [t for t in times if now - t < HOUR_SEC]
    if len(recent) >= LEADS_PER_HOUR:
        return False, 'hourly_cap'
    if times and now - times[-1] < MIN_GAP_SEC:
        return False, 'gap'
    return True, ''


def record(prec: dict, lead: dict) -> dict:
    b = book(prec)
    b['leads'].append(lead)
    del b['leads'][:-KEEP_LEADS]
    if lead.get('key'):
        consume_key(prec, lead['key'])
    return lead


def find(prec: dict, lead_id: str):
    return next((r for r in book(prec)['leads'] if r.get('id') == lead_id), None)


def open_leads(prec: dict) -> list:
    return [r for r in book(prec)['leads'] if r.get('status') in OPEN_STATES]


def set_status(lead: dict, status: str, now: float, note: str = '') -> dict:
    lead['status'] = status
    lead[f'{status}_at'] = float(now)
    if note:
        lead['note'] = str(note)[:160]
    return lead


def new_id(rng) -> str:
    return 'L' + ''.join(rng.choice('0123456789abcdef') for _ in range(6))


# --- where a lead may point ---

def zone_reachable(zone_id: str, level: int, galaxy_mode: str = 'k1', installed=None) -> bool:
    """A zone the player can travel to and survive: right game for the server, installed, and safe or near their level."""
    from . import sandbox as sandbox_mod
    zid = str(zone_id or '').strip().lower()
    spec = sandbox_mod.ZONE_BY_ID.get(zid)
    if spec is None:
        return False
    mode = str(galaxy_mode or 'k1').strip().lower()
    if mode == 'k1' and spec.game_id == 'k2':
        return False
    if mode == 'k2' and spec.game_id == 'k1':
        return False
    if installed is not None and not installed(zid):
        return False
    if spec.is_safe_zone:
        return True
    return sandbox_mod.zone_target_level(zid, mode) <= int(level) + LEVEL_SLACK


def faction_eligible(prec: dict, spec, level: int, *, jedi_unlock_level: int = 8) -> tuple[bool, str]:
    """Whether `spec` could take this player now: not joined, no rival in their affiliations, not barred."""
    affs = list((prec or {}).get('affiliations') or ())
    if spec.faction_id in affs:
        return False, 'member'
    if factions_mod.check_join_conflicts(spec, affs):
        return False, 'rival'
    ok_ex, _ = factions_mod.can_reinduct_after_excommunication(prec, spec.faction_id)
    if not ok_ex:
        return False, 'excommunicated'
    if spec.trial_required:
        if (prec or {}).get('nonforce_locked') or (prec or {}).get('advanced_class') in ('commando', 'bounty_hunter', 'tech_specialist'):
            return False, 'nonforce'
        if (prec or {}).get('awakened'):
            return False, 'awakened'
        if int(level) < int(jedi_unlock_level):
            return False, 'level'
        align = int((prec or {}).get('alignment', 50) or 50)
        if spec.faction_id == 'jedi_order' and align < 35:
            return False, 'alignment'
        if spec.faction_id == 'sith_academy' and align > 65:
            return False, 'alignment'
    if spec.faction_id == 'mandalorians' and (prec or {}).get('awakened'):
        return False, 'awakened'
    return True, ''


def faction_fit(prec: dict, spec, *, here_zone=None, rng=None) -> float:
    """How strongly this faction would notice this player; a random part keeps playthroughs from repeating."""
    aff = FACTION_AFFINITY.get(spec.faction_id, {})
    traits = (((prec or {}).get('chronicle') or {}).get('traits') or {})
    score = 0.0
    for t, w in (aff.get('traits') or {}).items():
        try:
            score += min(3, int(traits.get(t) or 0)) * float(w)
        except (TypeError, ValueError):
            pass
    try:
        lean = (int((prec or {}).get('alignment', 50) or 50) - 50) / 50.0
    except (TypeError, ValueError):
        lean = 0.0
    score += 2.0 * lean * float(aff.get('align') or 0.0)
    if str((prec or {}).get('class_key') or '').lower() in (aff.get('classes') or ()):
        score += 1.5
    rep = factions_mod._safe_rep_int((((prec or {}).get('reputation') or {}).get(spec.faction_id)), 0)
    score += min(3.0, max(0, rep) / 50.0)
    if here_zone is not None:
        hq = factions_mod.hq_zone_for_mode(spec.faction_id, getattr(here_zone, 'galaxy_mode', 'k1'))
        if hq == getattr(here_zone, 'zone_id', None):
            score += 3.0
        else:
            from . import sandbox as sandbox_mod
            hz = sandbox_mod.ZONE_BY_ID.get(hq)
            if hz is not None and hz.planet == getattr(here_zone, 'planet', None):
                score += 1.5
    if rng is not None:
        score += rng.uniform(0.0, 4.0)
    return score


class _Here:
    def __init__(self, zone, galaxy_mode):
        self.zone_id = getattr(zone, 'zone_id', '')
        self.planet = getattr(zone, 'planet', '')
        self.galaxy_mode = galaxy_mode


def _npc(spec, role):
    return next((n for n in spec.npcs if n.role == role), None)


def place_phrase(place: str) -> str:
    """'Davik's Estate (Exchange) on Taris' -> "Davik's Estate on Taris"; others get 'the'."""
    p = re.sub(r'\s*\([^)]*\)', '', str(place or '')).strip()
    p = ' '.join(p.split())
    if not p:
        return ''
    first = p.split()[0]
    if first.endswith("'s") or first.lower() == 'the':
        return p
    return 'the ' + p


def route_words(from_zone_id: str, to_zone_id: str) -> str:
    """How to get from here to there, in the world's own terms (transit, ship, docking bay), never a menu path."""
    from . import sandbox as sandbox_mod
    here = sandbox_mod.ZONE_BY_ID.get(str(from_zone_id or '').lower())
    there = sandbox_mod.ZONE_BY_ID.get(str(to_zone_id or '').lower())
    if there is None:
        return ''
    from . import world_news as news_mod
    short = news_mod.place_of(there.zone_id) or there.label.split(' \u2014 ')[-1].split(' - ')[-1].strip()
    if here is not None and here.zone_id == there.zone_id:
        return 'right here'
    if here is not None and here.planet == there.planet:
        return f'local transit to {short}'
    parts = []
    here_port = sandbox_mod.PLANET_SPACEPORT.get(here.planet) if here is not None else None
    if here is not None and here_port and here.zone_id != here_port and not sandbox_mod.is_ship_zone(here.zone_id):
        parts.append('local transit back to the spaceport')
    parts.append(f'your ship to {there.planet}' if here is None or not sandbox_mod.is_ship_zone(here.zone_id)
                 else f'set course for {there.planet}')
    if sandbox_mod.PLANET_SPACEPORT.get(there.planet) != there.zone_id:
        parts.append(f'local transit to {short}')
    return ', then '.join(parts)


def faction_target(spec, galaxy_mode: str, *, role: str = 'leader') -> dict:
    """The person and place a faction lead points to: someone who can actually take the player in."""
    from . import sandbox as sandbox_mod
    zid = factions_mod.hq_zone_for_mode(spec.faction_id, galaxy_mode)
    npc = _npc(spec, role) or _npc(spec, 'leader') or (spec.npcs[0] if spec.npcs else None)
    zs = sandbox_mod.ZONE_BY_ID.get(zid)
    return dict(
        zone_id=zid, zone_label=zs.label if zs else zid, planet=zs.planet if zs else '',
        place=place_phrase(factions_mod.hq_place_words(spec.faction_id, galaxy_mode)),
        npc_tag=npc.tag if npc else '', npc_name=npc.name if npc else spec.name, npc_title=npc.title if npc else '',
        faction_id=spec.faction_id,
    )


def courier_name(rng, taken=()) -> str:
    """A messenger's name that nobody already here goes by, so the player never mixes two people up."""
    used = {str(n).split()[0].lower() for n in taken if str(n or '').strip()}
    free = [n for n in COURIER_NAMES if n.split()[0].lower() not in used] or list(COURIER_NAMES)
    return rng.choice(free)


def envoy_contact(spec, rng, taken=()) -> dict:
    """A runner the faction sends in person; the leader stays at the faction's base."""
    return dict(name=courier_name(rng, taken), title=f'{spec.short_label} envoy', faction_id=spec.faction_id,
                faction=spec.name)


def faction_contact(spec) -> dict:
    """The faction member who makes the call or carries the word: an officer if there is one."""
    npc = _npc(spec, 'officer') or _npc(spec, 'leader') or (spec.npcs[0] if spec.npcs else None)
    return dict(name=npc.name if npc else spec.name, title=npc.title if npc else '', faction_id=spec.faction_id,
                faction=spec.name)


def pick_faction(prec: dict, level: int, galaxy_mode: str, *, here_zone=None, rng=None, installed=None,
                 jedi_unlock_level: int = 8, prefer=(), exclude_led: bool = True):
    """The faction most likely to reach out now, among those the player could join and reach; None if none."""
    here = _Here(here_zone, galaxy_mode) if here_zone is not None else None
    best, best_score = None, None
    pool = [factions_mod.FACTION_BY_ID[f] for f in prefer if f in factions_mod.FACTION_BY_ID] or list(factions_mod.FACTIONS)
    for spec in pool:
        if exclude_led and has_key(prec, f'recruit:{spec.faction_id}'):
            continue
        ok, _ = faction_eligible(prec, spec, level, jedi_unlock_level=jedi_unlock_level)
        if not ok:
            continue
        if not zone_reachable(factions_mod.hq_zone_for_mode(spec.faction_id, galaxy_mode), level, galaxy_mode, installed):
            continue
        s = faction_fit(prec, spec, here_zone=here, rng=rng)
        if best_score is None or s > best_score:
            best, best_score = spec, s
    return best


# --- triggers ---

def level_marks(galaxy_mode: str) -> tuple:
    return LEVEL_MARKS_EXT if str(galaxy_mode or 'k1').lower() in ('k2', 'combined') else LEVEL_MARKS_K1


def due_level_mark(prec: dict, level: int, galaxy_mode: str):
    """The highest level mark reached and not yet used, consuming lower ones so a jump of levels gives one lead."""
    reached = [m for m in level_marks(galaxy_mode) if int(level) >= m and not has_key(prec, f'level:{m}')]
    if not reached:
        return None
    for m in reached[:-1]:
        consume_key(prec, f'level:{m}')
    return reached[-1]


def due_rep_mark(prec: dict):
    """A faction the player has not joined that now holds them in some regard: (faction_id, mark) or None."""
    rep_map = (prec or {}).get('reputation') or {}
    affs = set((prec or {}).get('affiliations') or ())
    for fid in sorted(rep_map):
        if fid in affs or fid not in factions_mod.FACTION_BY_ID:
            continue
        if factions_mod._safe_rep_int(rep_map.get(fid), 0) >= NOTICED_REP and not has_key(prec, f'rep:{fid}:{NOTICED_REP}'):
            return fid, NOTICED_REP
    return None


def due_rank_call(prec: dict):
    """A faction the player belongs to whose next rank they have just reached: (spec, rank_title) or None."""
    rep_map = (prec or {}).get('reputation') or {}
    for fid in (prec or {}).get('affiliations') or ():
        spec = factions_mod.FACTION_BY_ID.get(fid)
        if spec is None:
            continue
        rep = factions_mod._safe_rep_int(rep_map.get(fid), 0)
        idx, title = factions_mod.rank_for_reputation(spec, rep)
        if idx >= 1 and not has_key(prec, f'rank:{fid}:{idx}'):
            return spec, idx, title
    return None


def datapad_buyers(camp_name: str) -> tuple:
    low = str(camp_name or '').lower()
    for words, buyers in DATAPAD_BUYERS:
        if any(w in low for w in words):
            return buyers
    return ()


def fresh_for_work(prec: dict) -> bool:
    """Someone who has not taken or finished any work yet."""
    if int((prec or {}).get('quests_completed') or 0) > 0:
        return False
    if any(isinstance(q, dict) for q in ((prec or {}).get('active_dynamic_quests') or ())):
        return False
    if (prec or {}).get('active_quest') or (prec or {}).get('active_faction_quest'):
        return False
    return True


# --- building a lead ---

def recent_deed(prec: dict) -> str:
    deeds = (((prec or {}).get('chronicle') or {}).get('deeds') or ())
    for d in reversed(list(deeds)):
        if isinstance(d, dict):
            txt = str(d.get('summary') or d.get('title') or '').strip()
            if txt:
                return txt[:120]
    return ''


def make_lead(rng, now: float, *, key: str, kind: str, form: str, contact: dict, target: dict, reason: str,
              level: int, extra: dict | None = None) -> dict:
    lead = dict(id=new_id(rng), key=key, kind=kind, form=form, contact=dict(contact), target=dict(target),
                reason=str(reason or '')[:160], level=int(level), status='open', at=float(now), line='', source='')
    if extra:
        lead.update(extra)
    return lead


def recruit_lead(rng, now: float, prec: dict, spec, galaxy_mode: str, *, key: str, form: str, level: int,
                 reason: str) -> dict:
    return make_lead(rng, now, key=key, kind='recruit', form=form, contact=faction_contact(spec),
                     target=faction_target(spec, galaxy_mode, role='leader'), reason=reason, level=level,
                     extra=dict(faction_id=spec.faction_id, recruit_key=f'recruit:{spec.faction_id}'))


def rank_lead(rng, now: float, spec, galaxy_mode: str, idx: int, title: str, *, level: int) -> dict:
    return make_lead(rng, now, key=f'rank:{spec.faction_id}:{idx}', kind='rank', form='call',
                     contact=faction_contact(spec), target=faction_target(spec, galaxy_mode, role='quartermaster'),
                     reason=f'reached the rank of {title}', level=level,
                     extra=dict(faction_id=spec.faction_id, rank_title=title))


# --- words ---

def _first(name: str) -> str:
    return str(name or '').split(',')[0].strip()


def fallback_line(lead: dict, player_name: str, rng=None) -> str:
    """A written line for every form, naming the same person and place the model is given."""
    c, t = lead.get('contact') or {}, lead.get('target') or {}
    who, where = _first(t.get('npc_name')), t.get('place') or 'there'
    form, kind = lead.get('form'), lead.get('kind')
    faction = c.get('faction') or 'my people'
    route = str(lead.get('route') or '')
    take = f" Take {route}." if route and route != 'right here' else ''
    if kind == 'work':
        return (f"{player_name}? {who} at the job board sent me. There's paying work posted for you, "
                f"{t.get('where') or 'just over there'}.")
    if kind == 'notice':
        return (f"Bounty posted: {lead.get('notice_title') or 'a wanted fugitive'}, last seen at "
                f"{lead.get('notice_place') or 'the wilds nearby'}. {who} at the job board has the details.")
    if kind == 'rank':
        return (f"{player_name}, {c.get('name')} here. You've made {lead.get('rank_title')}. "
                f"{who} has something for you at {where}.{take}")
    if form == 'datapad':
        return (f"Note on the body: \"{faction} agents are paying for our patrol routes. "
                f"Keep clear of {where} - {who} runs them from there.\"")
    if form == 'emissary':
        return (f"You're {player_name}? {who} sent me. The {faction} wants you with us: work, pay, people at your back. "
                f"Find {who} at {where}.{take}")
    return (f"{player_name}, {c.get('name')} of the {faction}. We want you with us; {who} will take you in at "
            f"{where}.{take}")


def _key_tokens(text: str) -> list:
    out = []
    for w in re.findall(r"[A-Za-z][A-Za-z'\-]+", str(text or '')):
        w2 = w.strip("'").lower()
        if w2.endswith("'s"):
            w2 = w2[:-2]
        if len(w2) >= 4 and w2 not in _STOP:
            out.append(w2)
    return out


def split_for_chat(text: str, budget: int, max_parts: int = 2) -> list:
    """Split a line at sentence ends so each part fits one chat line; a long call becomes two lines, not a cut one."""
    s = ' '.join(str(text or '').split())
    budget = max(40, int(budget))
    if len(s) <= budget:
        return [s] if s else []
    sentences = re.split(r'(?<=[.!?])\s+', s)
    parts, cur = [], ''
    for sent in sentences:
        while len(sent) > budget:
            cut = sent.rfind(' ', 0, budget)
            cut = cut if cut > budget // 2 else budget
            head, sent = sent[:cut].rstrip(), sent[cut:].lstrip()
            if cur:
                parts.append(cur)
                cur = ''
            parts.append(head)
        if not cur:
            cur = sent
        elif len(cur) + 1 + len(sent) <= budget:
            cur = f'{cur} {sent}'
        else:
            parts.append(cur)
            cur = sent
    if cur:
        parts.append(cur)
    if len(parts) > max_parts:
        parts = parts[:max_parts - 1] + [' '.join(parts[max_parts - 1:])[:budget]]
    return parts


def is_clean(text: str) -> bool:
    """No command names, UI words or bracket tags."""
    return bool(str(text or '').strip()) and not _META_RE.search(str(text or ''))


def points_to(text: str, lead: dict) -> bool:
    """The model's line must name the person and the place it was given, and nothing from outside the story."""
    low = str(text or '').lower()
    if not low or _META_RE.search(str(text or '')):
        return False
    t = lead.get('target') or {}
    who = _key_tokens(_first(t.get('npc_name')))
    if lead.get('kind') in ('work', 'notice'):
        who = who + ['job board', 'board']
    if who and not any(w in low for w in who):
        return False
    if lead.get('kind') == 'work':
        return True
    if lead.get('kind') == 'notice':
        place = _key_tokens(lead.get('notice_place'))
    else:
        place = _key_tokens(t.get('place')) + _key_tokens(t.get('planet'))
    return (not place) or any(p in low for p in place)


def route_in_order(text: str, route: str) -> bool:
    """A line that names the steps of the way there names them in the right order (spaceport before ship, or after)."""
    low, way = str(text or '').lower(), str(route or '').lower()
    steps = [w for w in ('spaceport', 'ship') if w in way]
    if len(steps) < 2:
        return True
    said = [low.find(w) for w in steps]
    if min(said) < 0:
        return True
    return (way.find(steps[0]) < way.find(steps[1])) == (said[0] < said[1])


def plain_text(text: str) -> str:
    """A model's line in the game's own typography: KotOR's fonts and chat are ASCII (dashes, quotes, ellipses)."""
    from . import story_director as story_mod
    return ' '.join(str(text or '').translate(story_mod._ASCII_TYPO_TRANS).split())


WELCOME_DELAY = (10.0, 14.0)   # after arriving where a lead sent them: after the greeter has spoken, before they wander


def welcome_fallback(lead: dict, player_name: str, where: str = '') -> str:
    """The person a lead named calls the player over as they arrive. Blind testers reached the Hunting Lodge and walked
    straight past Fazil to the job board (2026-12-11): arriving was not enough to meet him."""
    c, t = lead.get('contact') or {}, lead.get('target') or {}
    me = _first(t.get('npc_name')) or 'me'
    sent = _first(c.get('name'))
    here = f", {where}" if where and where != 'right here' else ''
    why = 'I have something for you.' if lead.get('kind') == 'rank' else 'Come and talk with me.'
    said = f" {sent} said you'd come." if sent and sent != me else ''
    return f"{player_name}! Over here: I'm {me}{here}.{said} {why}"


def accept_welcome(text: str, lead: dict, player_name: str, fallback: str, ways=()) -> tuple[str, bool]:
    """(line, used_model): the model's call-over when it is clean and names the player and the one calling."""
    s = plain_text(text)[:SPOKEN_MAX]
    me = (_first((lead.get('target') or {}).get('npc_name')).split() or [''])[0].lower()
    low = s.lower()
    if (s and is_clean(s) and str(player_name or '').lower() in low and (not me or me in low)
            and not invents_a_way(s, ways)):
        return s, True
    return fallback[:SPOKEN_MAX + 60], False


_WAY_NAME_RE = re.compile(r"\b((?:[A-Z][\w'-]*\s+){1,3}(?:Transit|Shuttle|Terminal|Kiosk|Console|Speeder))\b")


def invents_a_way(text: str, known=()) -> bool:
    """True when a line names a transit, shuttle or terminal that does not stand here: the model made it up
    ("East Dune Transit", "Eastwind Transit", 2026-12-11). `known` is the names of the terminals in the zone."""
    names = [str(k).lower() for k in known or () if k]
    if not names:
        return False
    return any(not any(m.group(1).lower().endswith(n) for n in names) for m in _WAY_NAME_RE.finditer(str(text or '')))


def accept_line(text: str, lead: dict, fallback: str, ways=()) -> tuple[str, bool]:
    """(line, used_model): the model's words when they point true, otherwise the written fallback."""
    s = plain_text(text)[:SPOKEN_MAX]
    if s and points_to(s, lead) and route_in_order(s, lead.get('route')) and not invents_a_way(s, ways):
        return s, True
    return fallback[:SPOKEN_MAX + 60], False


def prefix_for(lead: dict) -> str:
    c, t = lead.get('contact') or {}, lead.get('target') or {}
    form = lead.get('form')
    if form == 'call':
        return f"[Comlink - {_first(c.get('name'))}] "
    if form == 'datapad':
        return '[Datapad] '
    if form == 'notice':
        return f"[{_first(t.get('npc_name')) or 'Job Board'}] "
    return f"[{_first(c.get('name'))}] "


# --- the journal entry a lead leaves behind ---

def journal_payload(lead: dict, *, notify: bool = True) -> dict:
    c, t = lead.get('contact') or {}, lead.get('target') or {}
    status = str(lead.get('status') or 'open')
    if lead.get('form') == 'datapad':
        title = f"Datapad: {c.get('faction') or 'a contact'}"
    elif lead.get('kind') == 'notice':
        title = f"Bounty notice: {lead.get('notice_title') or 'wanted'}"
    else:
        title = f"Word from {_first(c.get('name')) or 'a contact'}"
    lines = []
    if lead.get('line'):
        lines.append(f"\"{lead['line']}\"")
        lines.append('')
    if lead.get('kind') == 'notice':
        lines.append(f"Where: {lead.get('notice_place') or t.get('place')}")
    else:
        lines.append(f"Where: {t.get('place') or t.get('zone_label')}")
    lines.append(f"Ask for: {_first(t.get('npc_name'))}{', ' + t['npc_title'] if t.get('npc_title') else ''}")
    if lead.get('route') and lead.get('route') != 'right here':
        lines.append(f"Way there: {lead['route']}")
    state = dict(open=10, arrived=40, followed=70, done=100, withdrawn=100).get(status, 10)
    if status == 'arrived':
        lines += ['', 'You have reached the place.']
    elif status == 'followed':
        lines += ['', f"You found {_first(t.get('npc_name'))}."]
    elif status == 'done':
        lines += ['', 'Followed up.']
    elif status == 'withdrawn':
        lines += ['', str(lead.get('note') or 'The trail has gone cold.')]
    planet = str(t.get('planet') or '').strip().lower()
    return dict(
        plot_id=f"lead_{lead.get('id')}"[:32],
        title=title[:100],
        state=int(state),
        text='\n'.join(lines).strip()[:1500],
        completed=status in ('done', 'withdrawn'),
        planet_id=int(quest_journal.PLANET_IDS.get(planet, -1)),
        notify=bool(notify),
    )


# --- when the person a lead names is gone ---

def repoint(lead: dict, present: list) -> dict | None:
    """Re-point a faction lead to another member present in the zone, or None to withdraw it.

    `present` holds the hub records of who is standing here now (dicts with tag, name, title, role, faction_id).
    """
    t = lead.get('target') or {}
    if any(isinstance(p, dict) and p.get('tag') == t.get('npc_tag') for p in present):
        return lead
    fid = lead.get('faction_id') or t.get('faction_id')
    order = ('leader', 'officer', 'quartermaster', 'secret')
    same = [p for p in present if isinstance(p, dict) and fid and p.get('faction_id') == fid]
    same.sort(key=lambda p: order.index(p.get('role')) if p.get('role') in order else 9)
    if not same:
        return None
    alt = same[0]
    t = dict(t, npc_tag=alt.get('tag'), npc_name=alt.get('name'), npc_title=alt.get('title') or '')
    lead['target'] = t
    lead['repointed'] = True
    return lead


def matches_npc(lead: dict, npc_rec: dict) -> bool:
    t = lead.get('target') or {}
    if not isinstance(npc_rec, dict):
        return False
    if t.get('npc_tag') and npc_rec.get('tag') == t.get('npc_tag'):
        return True
    return bool(lead.get('kind') in ('work', 'notice') and npc_rec.get('role') == 'quest_broker')


def note_for_npc(lead: dict) -> str:
    """What the person a lead points to knows about why the player came: for their dialogue, not for chat."""
    c = lead.get('contact') or {}
    name = _first(c.get('name'))
    kind, form = lead.get('kind'), lead.get('form')
    if kind == 'work':
        return f"came because you sent a runner, {name}, to tell them there is work for them on the job board"
    if kind == 'notice':
        return f"came about the bounty notice you posted: {lead.get('notice_title') or 'a bounty'}"
    if kind == 'rank':
        return f"came because {name} called them about their new rank of {lead.get('rank_title')}"
    if form == 'datapad':
        return f"came after finding a datapad naming you on a fallen {lead.get('camp') or 'enemy'}"
    if form == 'emissary':
        return f"came because your people sent an envoy, {name}, to find them"
    return f"came because {name} called them over the comlink on your behalf"


def messenger_brief(lead: dict, player_name: str) -> str:
    """What an envoy or courier knows: the message they carry and the way there, for their dialogue."""
    t = lead.get('target') or {}
    if lead.get('kind') == 'work':
        return (f"You carry word from {_first(t.get('npc_name'))}, who keeps the job board here: paying work is posted "
                f"for {player_name}. The job board is {t.get('where') or 'close by'}.")
    route = lead.get('route') or ''
    way = f" The way there from here: {route}." if route and route != 'right here' else ''
    if way and lead.get('first_step'):
        way += f" It starts at {lead['first_step']}."
    return (f"You carry word for {player_name}: {_first(t.get('npc_name'))} of the "
            f"{(lead.get('contact') or {}).get('faction') or 'your faction'} wants them at {t.get('place')}.{way}")


def message_rows(prec: dict, limit: int = 6) -> list:
    """The player's received leads for the comlink, newest first, in place words."""
    rows = []
    for r in reversed(book(prec)['leads']):
        t = r.get('target') or {}
        mark = dict(open='new', arrived='here', followed='met', done='done', withdrawn='cold').get(r.get('status'), '')
        who = _first((r.get('contact') or {}).get('name')) if r.get('form') != 'datapad' else 'Datapad'
        where = r.get('notice_place') if r.get('kind') == 'notice' else t.get('place')
        rows.append(dict(id=r.get('id'), label=f"{who}: {where or ''} ({mark})", line=r.get('line') or '', lead=r))
        if len(rows) >= limit:
            break
    return rows
