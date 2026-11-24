"""Hidden Force-sensitivity roll, unlabelled signs, per-level lessons, and Jedi class training (F7 / KCP-67).

Rules (approved on Roadmap & Gameplay Features Spec):
  - 1-in-10 hidden roll at character creation (`life.SENSITIVE_ODDS`), persisted in profile, NEVER exposed in
    `controller.snapshot()` or any model prompt.
  - Rare unlabelled stage-direction signs only when `sensitive` is True (arriving at Dantooine Jedi Enclave `danm13`,
    surviving a fight near death, or standing near a Force cast), with zero mention of "Force-sensitive" or "Jedi".
  - Once the player's own character has at least 1 level in a Jedi class (`companionstate.playerClasses`), the
    conversation screen offers one lesson per companion level while training is still open (`untried` / `trying`).
  - The companion decides willingness (`JEDI_LESSON_SCHEMA`) from trust and convictions (without knowing `sensitive`).
    Below trust 20 code enforces refusal; a refusal spends no lesson roll.
  - Willing lesson roll: `0%` when not sensitive; `40%` to `55%` (by Wisdom modifier and player Jedi level) when
    sensitive. 3 successes before 3 failures -> `'unlocked'`; 3 failures -> `'closed'` permanently for this run.
    Failed lessons cost zero trust or alignment.
  - When `'unlocked'`, their next level-up chooses Jedi Guardian (3), Jedi Consular (4), or Jedi Sentinel (5) via
    `cooplevelupoptions <class_id>`, unlocking Force points, powers, and lightsaber discipline.
"""
import random

from .build import modifier

JEDI_GUARDIAN = 3
JEDI_CONSULAR = 4
JEDI_SENTINEL = 5
JEDI_BASE_CLASSES = {
    JEDI_GUARDIAN: ('Jedi Guardian', 'front-line lightsaber combat, leaping into fights and standing between allies and harm'),
    JEDI_CONSULAR: ('Jedi Consular', 'deeper command of the Force, mending, warding and bending the fight through will and wisdom'),
    JEDI_SENTINEL: ('Jedi Sentinel', 'balance of blade, practical skills and steady focus, relying on neither brute force nor mysticism alone'),
}
# All KotOR 1 & 2 Force/Jedi class IDs on the host leader that qualify the player to test & teach the Force.
PLAYER_FORCE_CLASS_IDS = frozenset({3, 4, 5, 11, 12, 13, 14, 15, 16})

SUCCESSES_TO_UNLOCK = 3
FAILURES_TO_CLOSE = 3
BASE_CHANCE = 0.40
MAX_CHANCE = 0.55
HARD_REFUSE_TRUST = 20
CAUTIOUS_TRUST = 40
SIGN_COOLDOWN_PLAYED = 1800  # 30 minutes of play between near-death signs

TEST_LABEL = '[Test whether they can feel the Force]'
TEST_SAID = 'Stand still a moment. Let me see whether you can feel the Force.'
LESSON_LABEL = '[Teach them a lesson in the Force]'
LESSON_SAID = 'Quiet your mind a moment. Let us try another lesson in feeling the Force.'

RULE = (
    '- Jedi training: if your partner speaks of testing you in the Force or training you as a Jedi, speak from your '
    'own beliefs, trust, and experience so far. Never claim to know for certain whether you are Force-sensitive unless '
    'your own training record already shows a Jedi class or Force powers; until training proves it in the game, nobody knows.\n'
)

JEDI_LESSON_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['willing', 'reply', 'thought'],
    properties=dict(
        willing=dict(type='boolean'),
        reply=dict(type='string', maxLength=420),
        thought=dict(type='string', maxLength=260),
    ),
)

JEDI_CLASS_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['class_id', 'adopt_lightsaber', 'why'],
    properties=dict(
        class_id=dict(type='integer', enum=sorted(JEDI_BASE_CLASSES)),
        adopt_lightsaber=dict(type='boolean'),
        why=dict(type='string', maxLength=260),
    ),
)

SIGN_LINES = dict(
    danm13=(
        'As you stepped onto these grounds, the air seemed to hum behind your eyes for a single heartbeat — '
        'a strange, quiet stillness you have no name for.'
    ),
    near_death=(
        'In the last instant of that fight, when it nearly took you down, your hands moved a fraction of a second '
        'before you knew why — a cold, sudden certainty with no name to it.'
    ),
    force_near=(
        'A moment ago, standing close by when the air shifted, a faint prickle ran behind your ribs like static '
        'before a storm and was gone.'
    ),
)


def default_state():
    """Observable training state stored on `profile['jedi']` (never holds `sensitive`)."""
    return dict(
        status='untried',        # 'untried' | 'trying' | 'unlocked' | 'closed' | 'jedi'
        successes=0,
        failures=0,
        last_lesson_level=0,
        chosen_class=None,       # 3, 4, or 5 once chosen for the upcoming Jedi level
        adopt_lightsaber=True,
        chosen_why='',
    )


def clean_state(raw):
    """Sanitize `profile['jedi']`, guaranteeing no hidden keys can ever sit inside it."""
    base = default_state()
    if not isinstance(raw, dict):
        return base
    status = raw.get('status')
    if status in ('untried', 'trying', 'unlocked', 'closed', 'jedi'):
        base['status'] = status
    for key in ('successes', 'failures', 'last_lesson_level'):
        val = raw.get(key)
        if type(val) is int and val >= 0:
            base[key] = val
    cls = raw.get('chosen_class')
    if cls in JEDI_BASE_CLASSES:
        base['chosen_class'] = cls
    if isinstance(raw.get('adopt_lightsaber'), bool):
        base['adopt_lightsaber'] = raw['adopt_lightsaber']
    if isinstance(raw.get('chosen_why'), str):
        base['chosen_why'] = ' '.join(raw['chosen_why'].split())[:260]
    return base


def panel_view(raw):
    """Read-only summary safe for `controller.snapshot()` (never leaks `sensitive`)."""
    state = clean_state(raw)
    return dict(
        status=state['status'],
        successes=state['successes'],
        failures=state['failures'],
        last_lesson_level=state['last_lesson_level'],
        chosen_class=JEDI_BASE_CLASSES[state['chosen_class']][0] if state['chosen_class'] in JEDI_BASE_CLASSES else None,
    )


def player_jedi_level(place):
    """Total Jedi / Force class levels on the host's player character from `companionstate.playerClasses`."""
    if not isinstance(place, dict):
        return 0
    total = 0
    for entry in place.get('playerClasses') or []:
        if not isinstance(entry, dict):
            continue
        cid = entry.get('id')
        cname = str(entry.get('name') or '').lower()
        lvl = entry.get('level')
        if type(lvl) is int and lvl > 0 and (cid in PLAYER_FORCE_CLASS_IDS or 'jedi' in cname or 'sith' in cname):
            total += lvl
    return total


def companion_level(own_sheet, profile=None):
    """Current total character level of the companion."""
    if isinstance(own_sheet, dict):
        lvl = own_sheet.get('level')
        if type(lvl) is int and lvl > 0:
            return lvl
        classes = [c.get('level') for c in (own_sheet.get('classes') or []) if isinstance(c, dict) and type(c.get('level')) is int]
        if classes:
            return sum(classes)
    actual = (profile or {}).get('actual_build') if isinstance(profile, dict) else None
    if isinstance(actual, dict) and type(actual.get('level')) is int and actual['level'] > 0:
        return actual['level']
    return 1


def companion_has_jedi_class(own_sheet):
    """True once the game's own sheet shows a Jedi class on the companion."""
    if not isinstance(own_sheet, dict):
        return False
    for entry in own_sheet.get('classes') or []:
        if not isinstance(entry, dict):
            continue
        if entry.get('class') in JEDI_BASE_CLASSES or entry.get('id') in JEDI_BASE_CLASSES:
            return True
        if 'jedi' in str(entry.get('name') or '').lower():
            return True
    return False


def wisdom_score_of(own_sheet):
    """Companion's Wisdom score from `coopsheet`, defaulting to 10."""
    if isinstance(own_sheet, dict):
        abilities = own_sheet.get('abilities')
        if isinstance(abilities, dict) and type(abilities.get('wisdom')) is int:
            return abilities['wisdom']
        if isinstance(abilities, list):
            for entry in abilities:
                if isinstance(entry, dict) and str(entry.get('name') or '').lower() == 'wisdom' and type(entry.get('score')) is int:
                    return entry['score']
    return 10


def can_offer_lesson(profile, own_sheet, place):
    """Whether the conversation screen should offer a Force test/lesson row right now."""
    if player_jedi_level(place) <= 0:
        return False
    if companion_has_jedi_class(own_sheet):
        return False
    state = clean_state((profile or {}).get('jedi'))
    if state['status'] not in ('untried', 'trying'):
        return False
    lvl = companion_level(own_sheet, profile)
    return lvl > state['last_lesson_level']


def lesson_row(profile):
    """(label, player_spoken_line) for the conversation screen."""
    state = clean_state((profile or {}).get('jedi'))
    if state['successes'] == 0 and state['failures'] == 0:
        return TEST_LABEL, TEST_SAID
    return LESSON_LABEL, LESSON_SAID


def lesson_chance(is_sensitive, wisdom_score=10, teacher_jedi_level=1):
    """Probability of passing a single willing lesson: 0.0 if not sensitive, 0.40..0.55 if sensitive."""
    if not is_sensitive:
        return 0.0
    wis_mod = max(0, modifier(wisdom_score))
    teacher = max(1, min(8, int(teacher_jedi_level or 1)))
    chance = BASE_CHANCE + 0.02 * wis_mod + 0.015 * (teacher - 1)
    return round(min(MAX_CHANCE, max(BASE_CHANCE, chance)), 4)


def lesson_messages(briefing_text, can_do_text, *, trust, partner, state, teacher_jedi_level):
    """Build the structured prompt asking whether the companion agrees to try a Force lesson (never sees `sensitive`)."""
    first = state['successes'] == 0 and state['failures'] == 0
    progress = (
        'They have not tried testing or teaching you in the Force before.'
        if first else
        f"You have tried {state['successes'] + state['failures']} lesson(s) together so far: "
        f"{state['successes']} time(s) you felt something faintly answer, and {state['failures']} time(s) there was nothing."
    )
    trust_note = (
        f'Your trust in {partner or "your partner"} is {trust} of 100. '
        + ('Below 20, you do not trust them enough to let them near your mind — refuse (`willing`: false).'
           if trust < HARD_REFUSE_TRUST else
           'Between 20 and 39, you are still wary of them: agree only if your curiosity or beliefs outweigh that caution; '
           'if your beliefs distrust the Jedi or the Force, or you do not want them in your head, refuse (`willing`: false).'
           if trust < CAUTIOUS_TRUST else
           'You trust them enough to consider it honestly, UNLESS your own convictions oppose or despise the Jedi or the Force — '
           'if your beliefs reject the Jedi or the Force, refuse (`willing`: false) in your own words.')
    )
    system = (
        'Your travelling partner walks the path of a Jedi and has just offered to '
        + ('see whether you can feel the Force.' if first else 'walk you through another lesson in feeling the Force.')
        + ' Decide as yourself whether you are willing to try right now (`willing`: true or false), and speak your answer '
        'in 1 to 3 plain in-world sentences (`reply`), plus a brief private `thought`.\n'
        '- You do NOT know whether you are Force-sensitive. Do not claim certainty either way; if willing, you are only '
        'agreeing to quiet your mind and try.\n'
        '- ' + trust_note + '\n'
        '- ' + progress + '\n'
        '- Never mention dice, rolls, stats, trust numbers, schemas, or game mechanics.\n\n'
        + briefing_text
        + ('\n\n' + can_do_text if can_do_text else '')
    )
    user = (TEST_SAID if first else LESSON_SAID) + f' (spoken by {partner or "your partner"}, Jedi level {max(1, int(teacher_jedi_level or 1))})'
    return [dict(role='system', content=system), dict(role='user', content=user)]


def check_lesson(value, trust=50):
    """Validate `JEDI_LESSON_SCHEMA` response and enforce hard trust floor."""
    if not isinstance(value, dict) or not isinstance(value.get('willing'), bool):
        raise ValueError('invalid Jedi lesson answer')
    reply = ' '.join(str(value.get('reply') or '').split())[:420]
    if not reply:
        raise ValueError('empty Jedi lesson reply')
    thought = ' '.join(str(value.get('thought') or '').split())[:260]
    willing = value['willing'] and int(trust if type(trust) is int else 50) >= HARD_REFUSE_TRUST
    return dict(willing=willing, reply=reply, thought=thought)


def resolve_lesson(state, *, willing, is_sensitive, level, wisdom_score=10, teacher_jedi_level=1, rng=None):
    """Advance `state` after a lesson exchange. Returns `(new_state, outcome_dict)`."""
    nxt = clean_state(state)
    if not willing:
        return nxt, dict(tried=False, passed=False, chance=0.0, status=nxt['status'])
    rng = rng or random.SystemRandom()
    chance = lesson_chance(is_sensitive, wisdom_score=wisdom_score, teacher_jedi_level=teacher_jedi_level)
    passed = bool(is_sensitive and rng.random() < chance)
    nxt['last_lesson_level'] = max(nxt['last_lesson_level'], int(level or 1))
    if passed:
        nxt['successes'] += 1
        nxt['status'] = 'unlocked' if nxt['successes'] >= SUCCESSES_TO_UNLOCK else 'trying'
    else:
        nxt['failures'] += 1
        nxt['status'] = 'closed' if nxt['failures'] >= FAILURES_TO_CLOSE else 'trying'
    return nxt, dict(
        tried=True,
        passed=passed,
        chance=chance,
        status=nxt['status'],
        successes=nxt['successes'],
        failures=nxt['failures'],
    )


def outcome_lines(name, partner, outcome):
    """(screen_followup, record_note, notice_bar) describing what happened in the trial without leaking `sensitive`."""
    partner = partner or 'their partner'
    if not outcome.get('tried'):
        return (
            '',
            f'{name} declined {partner}\'s offer to test or train them in the Force.',
            f'{name} declined the lesson.',
        )
    s, f = outcome['successes'], outcome['failures']
    if outcome['status'] == 'unlocked':
        return (
            f'Something answers this time — clear and unmistakable. ({name} has found their connection to the Force '
            'and can take a Jedi path at their next level.)',
            f'In a lesson with {partner}, {name} felt the Force answer clearly ({s} successes). At their next level they may train as a Jedi.',
            f'{name} felt the Force answer — Jedi training unlocked at next level!',
        )
    if outcome['status'] == 'closed':
        return (
            f'Silence again. Whatever might or might not have been there, the door stays shut. ({name} cannot be trained as a Jedi.)',
            f'{name} tried a final Force lesson with {partner}, and nothing answered ({f} failures). That path is closed.',
            f'Nothing answered {name} in the Force. That path is closed.',
        )
    if outcome['passed']:
        return (
            f'For a breath, something stirs — faint, quick, and real — before slipping out of reach. (Lesson {s} of {SUCCESSES_TO_UNLOCK} succeeded.)',
            f'In a Force lesson with {partner}, {name} felt a brief, real stirring ({s} of {SUCCESSES_TO_UNLOCK}).',
            f'{name} felt a faint stirring in the Force ({s}/{SUCCESSES_TO_UNLOCK}).',
        )
    return (
        'Only quiet and ordinary breath. Nothing answers this time — try again after they have grown another level.',
        f'{name} tried a Force lesson with {partner}, and felt nothing answer this time.',
        f'Nothing answered {name} in this lesson.',
    )


def class_messages(briefing_text, can_do_text, alignment=None):
    """Prompt asking which Jedi class fits who they are once training is unlocked."""
    stand = (
        f'The game currently measures your deeds at {alignment} of 100 (0 dark, 100 light).'
        if type(alignment) is int else ''
    )
    choices = '\n'.join(f'  id {cid} {title}: {desc}' for cid, (title, desc) in sorted(JEDI_BASE_CLASSES.items()))
    system = (
        'Through long lessons with your partner, the Force has answered you. At this new level you are taking your '
        'first step into one of the three Jedi traditions. Choose as yourself — from your character, your skills, and '
        'where you stand between light and dark — which path is yours, and whether you will take up a lightsaber when '
        'you hold one (`adopt_lightsaber`).\n'
        + choices + '\n'
        + (stand + '\n' if stand else '')
        + '"why" is one or two sentences in your own voice. No game numbers or rules.\n\n'
        + briefing_text
        + ('\n\n' + can_do_text if can_do_text else '')
    )
    return [dict(role='system', content=system), dict(role='user', content='Which Jedi path do you take?')]


def check_jedi_class(value):
    """Validate `JEDI_CLASS_SCHEMA` response."""
    if not isinstance(value, dict) or value.get('class_id') not in JEDI_BASE_CLASSES:
        raise ValueError('invalid Jedi class choice')
    adopt = bool(value.get('adopt_lightsaber', True))
    why = ' '.join(str(value.get('why') or '').split())[:260]
    if not why:
        raise ValueError('no reason given for Jedi class')
    return dict(class_id=value['class_id'], adopt_lightsaber=adopt, why=why)


def fallback_jedi_class(own_sheet):
    """Deterministic fallback when running without a live model: pick by highest relevant ability."""
    if isinstance(own_sheet, dict) and isinstance(own_sheet.get('abilities'), list):
        by_name = {str(a.get('name') or '').lower(): int(a.get('score') or 10)
                   for a in own_sheet['abilities'] if isinstance(a, dict)}
        if by_name.get('wisdom', 10) >= max(by_name.get('strength', 10), by_name.get('dexterity', 10)) + 2:
            return JEDI_CONSULAR
        if by_name.get('intelligence', 10) >= 14:
            return JEDI_SENTINEL
    return JEDI_GUARDIAN


def maybe_sign(is_sensitive, seen_signs, event_kind, *, played=0, last_sign_played=None, module=''):
    """Return `(sign_text, sign_key)` if an unlabelled sign fires for a Force-sensitive companion, else `(None, None)`.

    Never mentions the Force or Jedi; never fires when `is_sensitive` is False.
    """
    if not is_sensitive:
        return None, None
    seen = set(seen_signs or ())
    if event_kind == 'arrival':
        if str(module or '').lower() == 'danm13' and 'danm13' not in seen:
            return SIGN_LINES['danm13'], 'danm13'
        return None, None
    if event_kind == 'near_death':
        if last_sign_played is not None and played - last_sign_played < SIGN_COOLDOWN_PLAYED:
            return None, None
        if 'near_death' not in seen or (last_sign_played is not None and played - last_sign_played >= SIGN_COOLDOWN_PLAYED):
            return SIGN_LINES['near_death'], 'near_death'
    if event_kind == 'force_near' and 'force_near' not in seen:
        return SIGN_LINES['force_near'], 'force_near'
    return None, None
