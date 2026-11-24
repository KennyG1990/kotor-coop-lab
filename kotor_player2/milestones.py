"""Reactions to KotOR's big campaign moments (F11 — Roadmap Row 11).

Detects major campaign turning points strictly from real engine module transitions and the
companion's own witnessed `record.py` log:
  1. `taris_escaped`      — Escaping Taris's orbital bombardment (`tar_m*` -> `danm13` or `ebo_m12aa` after `tar_m03af`/`m12ab`)
  2. `leviathan_captured` — Pulled out of hyperspace onto the Sith flagship *Leviathan* (`lev_m40*`)
  3. `leviathan_escaped`  — Back aboard `ebo_m12aa` after `lev_m40*` (includes witnessed Revan lines ONLY if
                            present in the companion's own `record`; zero un-witnessed spoilers)
  4. `unknown_world`      — Crash-landing on the uncharted Lehon beach (`unk_m41aa`)
  5. `star_forge`         — Boarding the Star Forge (`sta_m45aa`)

Each milestone fires at most once per journey branch (saved in `profile['milestones_seen']` so
`timeline.py` restores it accurately across save/reload), writes a factual `'lived'` entry to
`record.py`, and queues an unthrottled `milestone` opening onto `controller.goal_to_say`.
"""

SETTLE_SECONDS = 5.0
LOOK_EVERY = 2.0

MILESTONE_KEYS = (
    'taris_escaped',
    'leviathan_captured',
    'leviathan_escaped',
    'unknown_world',
    'star_forge',
)


def clean_seen(value):
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if item in MILESTONE_KEYS and item not in out:
            out.append(item)
    return out


def _visited_modules(entries):
    mods = set()
    for entry in entries or ():
        if isinstance(entry, dict):
            mod = str(entry.get('module') or '').strip().lower()
            if mod:
                mods.add(mod)
    return mods


def _witnessed_revan_lines(entries):
    """Return up to 3 witnessed record lines mentioning Revan, or `[]` if never heard by this companion."""
    found = []
    for entry in entries or ():
        if not isinstance(entry, dict):
            continue
        if entry.get('kind') not in ('conversation', 'noted'):
            continue
        text = ' '.join(str(entry.get('text') or '').split())
        if 'revan' in text.lower() and text not in found:
            found.append(text[:240])
            if len(found) >= 3:
                break
    return found


def detect_milestone(module, profile, record_entries, *, partner=''):
    """Return `dict(key, record_line, occasion)` when a new story milestone is reached, else `None`.

    `record_entries` should be recent entries from the companion's own `Record` (newest first or any order).
    """
    mod = str(module or '').strip().lower()
    if not mod or not isinstance(profile, dict) or not profile.get('sheet'):
        return None
    seen = set(clean_seen(profile.get('milestones_seen')))
    name = str(profile.get('name') or 'Your companion').strip()
    who = str(partner or 'your partner').strip() or 'your partner'
    visited = _visited_modules(record_entries)

    # 1. Escaping the Destruction of Taris
    if 'taris_escaped' not in seen:
        was_on_taris = any(m.startswith('tar_m') for m in visited)
        escaped_to_safe = mod == 'danm13' or (mod == 'ebo_m12aa' and ('tar_m03af' in visited or 'm12ab' in visited))
        if was_on_taris and escaped_to_safe:
            return dict(
                key='taris_escaped',
                record_line=(
                    f'{name} and {who} escaped Taris aboard the Ebon Hawk as the Sith fleet bombarded the city-world behind them.'
                ),
                occasion=(
                    f'You and {who} have just made it out of Taris alive aboard the Ebon Hawk while the Sith fleet '
                    'bombarded the entire city-world behind you. Speak to ' + who + ' from your own life, homeworld, '
                    'and temperament about watching a whole world burn behind you—without knowing anything of what '
                    'lies ahead.'
                ),
            )

    # 2. Captured aboard the Sith flagship Leviathan
    if 'leviathan_captured' not in seen and mod.startswith('lev_m40'):
        return dict(
            key='leviathan_captured',
            record_line=(
                f'{name} and {who} were pulled out of hyperspace and captured aboard the Sith warship Leviathan.'
            ),
            occasion=(
                f'The Ebon Hawk was pulled out of hyperspace and you and {who} are now aboard the Sith warship '
                f'Leviathan. Say what is on your mind to {who} right now, in your own voice, strictly from what '
                'you can see and what you have lived through—no outside knowledge of who commands this ship or '
                'what comes next unless you heard it yourself.'
            ),
        )

    # 3. Escaping the Leviathan (with witnessed Revan truth ONLY if actually heard in their record)
    if 'leviathan_escaped' not in seen and mod == 'ebo_m12aa':
        was_on_lev = 'leviathan_captured' in seen or any(m.startswith('lev_m40') for m in visited)
        if was_on_lev:
            revan_lines = _witnessed_revan_lines(record_entries)
            if revan_lines:
                heard_block = ' What you heard with your own ears: ' + ' | '.join(revan_lines)
                return dict(
                    key='leviathan_escaped',
                    record_line=(
                        f'{name} fought free of the Leviathan with {who} after hearing the truth spoken about Revan.'
                    ),
                    occasion=(
                        f'You and {who} have just fought your way off the Sith warship Leviathan back onto the Ebon Hawk, '
                        f'and you heard what was said about {who} and Revan.' + heard_block + ' React to ' + who +
                        ' honestly as yourself—from your own convictions, where you stand between light and dark, and '
                        'how far you trust them—sticking strictly to what you heard.'
                    ),
                )
            return dict(
                key='leviathan_escaped',
                record_line=f'{name} and {who} fought their way out of the Sith warship Leviathan and escaped aboard the Ebon Hawk.',
                occasion=(
                    f'You and {who} have just fought your way off the Sith warship Leviathan and made it back aboard '
                    f'the Ebon Hawk alive. Say what is on your mind to {who} after barely getting off that warship, '
                    'in your own voice and without guessing at anything you did not witness.'
                ),
            )

    # 4. Crash-landing on the Unknown World (Lehon)
    if 'unknown_world' not in seen and mod == 'unk_m41aa':
        return dict(
            key='unknown_world',
            record_line=(
                f'{name} and {who} crash-landed the Ebon Hawk on the beaches of an uncharted world beneath ancient ruins.'
            ),
            occasion=(
                f'The Ebon Hawk just came down hard on the beach of an uncharted ocean world with ancient structures '
                f'in the distance. Say a word to {who} in your own voice as you both step out of the wreck—knowing '
                'nothing about this world beyond what is in front of you.'
            ),
        )

    # 5. Boarding the Star Forge
    if 'star_forge' not in seen and mod == 'sta_m45aa':
        return dict(
            key='star_forge',
            record_line=(
                f'{name} and {who} boarded the Star Forge while the Republic fleet engaged the Sith armada outside.'
            ),
            occasion=(
                f'You and {who} have just boarded the Star Forge itself while the battle rages in space outside. '
                f'Speak to {who} as yourself at the threshold of this final fight, shaped by everything the two of '
                'you have come through together.'
            ),
        )

    return None


def watch(controller, context, now):
    """Check once every `LOOK_EVERY` seconds for a newly reached KotOR story milestone."""
    if (controller.state.get('mode') == 'off'
            or not (context or {}).get('connected')
            or not (context or {}).get('actions_allowed')
            or (context or {}).get('fighting')):
        return
    if now - getattr(controller, 'milestone_checked', float('-inf')) < LOOK_EVERY:
        return
    controller.milestone_checked = now

    prof = controller.profile.snapshot()
    if not prof.get('sheet') or not prof.get('introduced'):
        return
    mod = (context or {}).get('module') or ''
    if not mod:
        return
    try:
        entries = controller._memory().select(kinds=('arrival', 'conversation', 'noted'), limit=80)
    except Exception:
        entries = []
    partner = ((context or {}).get('leader') or {}).get('name') or controller._partner_name()
    hit = detect_milestone(mod, prof, entries, partner=partner)
    if not hit:
        return
    if not controller.profile.note_milestone(hit['key']):
        return
    try:
        controller._memory().append('noted', hit['record_line'], how='lived', module=mod)
    except Exception:
        pass
    controller._set(last_action=hit['record_line'])
    controller.goal_to_say.append(dict(
        after=now + SETTLE_SECONDS,
        kind='milestone',
        occasion=hit['occasion'],
        partner=partner,
    ))
