"""End-of-Campaign Personalized Credits Epilogue & Shareable Campaign Chronicle Cards (`F21`, `epilogue.py`).

1. Stages a personalized Fallout: New Vegas-style companion epilogue into KotOR's real `CreditsGUI` (`coopepilogue`)
   so when `StartCreditSequence` runs on the Star Forge (or during endgame modules `sta_m45ad`, `stunt_54a`,
   `stunt_55a`, or when archiving a companion), their true story scrolls up the Star Wars credits screen!
2. Renders a self-contained, shareable Old Republic **Campaign Chronicle HTML/SVG Card** from any `past-gallery.json`
   or live companion record so players can export and share their one-of-a-kind companion's journey straight from the
   unified Launcher!
"""
import html
import textwrap

from . import compiler
from . import jedi
from .persona import bond_seen
from .profile import side

ENDGAME_MODULES = frozenset({
    'sta_m45ac',   # Star Forge Deck 3
    'sta_m45ad',   # Star Forge Viewing Platform / Malak Confrontation
    'stunt_54a',   # Light Side Medal Ceremony Finale
    'stunt_55a',   # Dark Side Fleet Finale
    'stunt_56a',   # Star Forge Destruction Cutscene
})

EPILOGUE_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['headline', 'paragraph_1', 'paragraph_2'],
    properties=dict(
        headline=dict(type='string', maxLength=90),
        paragraph_1=dict(type='string', maxLength=420),
        paragraph_2=dict(type='string', maxLength=420),
    ),
)


def _format_bond_words(raw):
    if isinstance(raw, dict):
        parts = [str(raw.get(k) or '').strip().rstrip('.') for k in ('trust', 'regard') if str(raw.get(k) or '').strip()]
        return ', and '.join(parts) if parts else 'travelled together across the galaxy'
    s = str(raw or '').strip().rstrip('.')
    return s or 'travelled together across the galaxy'
def is_endgame_module(module):
    return str(module or '').strip().lower() in ENDGAME_MODULES


def journey_facts(profile, *, own_sheet=None, partner='', record_highlights=()):
    """Extract strictly grounded campaign facts from `profile` and `own_sheet` for epilogue generation."""
    sheet = (profile or {}).get('sheet') or {}
    ident = sheet.get('identity') or {}
    name = str((profile or {}).get('name') or ident.get('name') or 'Companion').strip() or 'Companion'
    home = ' '.join(str(ident.get('homeworld') or 'the Outer Rim').split())
    occ = ' '.join(str(ident.get('occupation') or 'traveller').split())

    align = (profile or {}).get('alignment') or {}
    align_val = align.get('value') if isinstance(align, dict) and type(align.get('value')) is int else 50
    align_side = side(align_val)

    bond = (profile or {}).get('bond') if isinstance((profile or {}).get('bond'), dict) else {}
    trust = int(bond.get('trust') if type(bond.get('trust')) is int else 25)
    bond_words = _format_bond_words(bond_seen(bond))

    jstate = (profile or {}).get('jedi') if isinstance((profile or {}).get('jedi'), dict) else {}
    awakened = jedi.companion_has_jedi_class(own_sheet) or jstate.get('status') in ('awakened', 'jedi')

    classes_list = (own_sheet or {}).get('classes') if isinstance(own_sheet, dict) else None
    if isinstance(classes_list, list) and classes_list:
        class_text = ' / '.join(
            f'{c.get("name") or c.get("class")} {c.get("level")}'
            for c in classes_list if isinstance(c, dict) and c.get('level')
        )
    else:
        actual = (profile or {}).get('actual_build') or {}
        cls_n = str(actual.get('class_name') or ((profile or {}).get('build') or {}).get('class_name') or 'scout')
        lvl = actual.get('level') if type(actual.get('level')) is int else 1
        class_text = f'{cls_n.title()} {lvl}'

    q = (profile or {}).get('quest') if isinstance((profile or {}).get('quest'), dict) else None
    quest_note = ''
    if q and q.get('title'):
        if q.get('done'):
            changed_clean = str(q.get('changed') or 'found the truth').strip().rstrip('.')
            quest_note = f'Completed personal quest "{q["title"]}": {changed_clean}.'
        elif q.get('lapsed'):
            quest_note = f'Left personal quest "{q["title"]}" unfinished along the road.'
        else:
            quest_note = f'Carried personal quest "{q["title"]}".'

    rivals = (profile or {}).get('rivals') if isinstance((profile or {}).get('rivals'), dict) else {}
    paz = (profile or {}).get('pazaak_tally') if isinstance((profile or {}).get('pazaak_tally'), dict) else {}

    raw_partner = ' '.join(str(partner or '').split())
    partner_clean = 'their partner' if (not raw_partner or raw_partner.lower() == 'your partner') else raw_partner

    return dict(
        name=name,
        partner=partner_clean,
        homeworld=home,
        occupation=occ,
        classes=class_text,
        alignment_value=align_val,
        alignment_side=align_side,
        trust=trust,
        bond_words=bond_words,
        awakened=bool(awakened),
        quest_note=quest_note,
        sparring_bouts=sum(int((v or {}).get('fought') or 0) for v in rivals.values() if isinstance(v, dict)),
        pazaak_hands=int(paz.get('played') or 0) if isinstance(paz, dict) else 0,
        highlights=[str(h)[:200] for h in (record_highlights or ())[:8] if str(h).strip()],
    )


def epilogue_messages(briefing_text, facts):
    """Prompt packet (`SPEC-912` bounded) asking for a 2–3 paragraph Star Wars end-credits epilogue."""
    packet = compiler.Packet('companion_epilogue', budget=3600)
    packet.add(
        'rules',
        'STAR WARS CAMPAIGN EPILOGUE\n'
        f'- Write the end-of-campaign epilogue chronicle for {facts["name"]} after travelling beside {facts["partner"]}.\n'
        '- Ground every sentence strictly in CONFIRMED CAMPAIGN FACTS below: their bond/trust, where they stood '
        'between Light and Dark, whether they awakened in the Force, and whether their personal quest was resolved.\n'
        '- Never invent canonical characters they did not meet, and never mention game mechanics, percentages, levels, numbers, or AI.\n'
        '- Return JSON: {"headline": "<4 to 9 word mythic title>", "paragraph_1": "<opening paragraph>", "paragraph_2": "<closing paragraph>"}.\n\n',
    )
    packet.add('briefing', str(briefing_text or '').rstrip() + '\n\n')
    prose_path = ' / '.join(
        ' '.join(w for w in part.split() if not w.isdigit())
        for part in str(facts['classes']).split('/')
    ).strip() or str(facts['classes'])
    fact_lines = [
        f'- Name & Origin: {facts["name"]}, {facts["occupation"]} from {facts["homeworld"]}',
        f'- Path & Training: {prose_path} ({facts["alignment_side"]} side; Force awakened: {"yes" if facts["awakened"] else "no"})',
        f'- Bond with {facts["partner"]}: {facts["bond_words"]}',
    ]
    if facts['quest_note']:
        fact_lines.append('- Personal Quest: ' + facts['quest_note'])
    for h in facts['highlights']:
        fact_lines.append('- Witnessed / Remembered: ' + h)
    packet.add('facts', 'CONFIRMED CAMPAIGN FACTS\n' + '\n'.join(fact_lines) + '\n')
    return [
        dict(role='system', content=packet.render()),
        dict(role='user', content=f'Write the closing chronicle of {facts["name"]}.'),
    ]


def check_epilogue(value, *, name='Companion'):
    if not isinstance(value, dict):
        raise ValueError('Invalid epilogue JSON.')
    headline = ' '.join(str(value.get('headline') or '').split())[:80].strip().strip('"')
    if isinstance(value.get('paragraphs'), list):
        raw_paras = value['paragraphs']
    else:
        raw_paras = [value.get('paragraph_1'), value.get('paragraph_2'), value.get('paragraph_3')]
    paras = [' '.join(str(p or '').split())[:360].strip() for p in raw_paras if str(p or '').strip()]
    if len(paras) < 2 or any(len(p) < 24 for p in paras[:2]):
        raise ValueError('Epilogue needs at least two substantive paragraphs.')
    if not headline:
        headline = f'The Road of {name}'
    return dict(headline=headline, paragraphs=paras[:3])


def fallback_epilogue(facts):
    """Deterministic, lore-authentic epilogue used immediately (and updated if live LLM refines it)."""
    name = facts['name']
    partner = facts['partner']
    force_clause = (
        f'Having awakened to the Force along the road ({facts["classes"]}), {name} carried a {facts["alignment_side"]}-side '
        'conviction into the years that followed the Star Forge.'
        if facts['awakened'] else
        f'Still relying on sharp {facts["occupation"]} instincts rather than Jedi mysticism ({facts["classes"]}), '
        f'{name} walked out of the war with {facts["alignment_side"]}-leaning resolve intact.'
    )
    bond_clause = (
        f'Between {name} and {partner}, trust had been forged the hard way — {facts["bond_words"].rstrip(".")}.'
        if facts['trust'] >= 55 else
        f'Though the road beside {partner} was not always easy ({facts["bond_words"].rstrip(".")}), neither forgot '
        'who stood watch when the hyperdrive went cold.'
    )
    p2 = (facts['quest_note'] + ' ' if facts['quest_note'] else '') + bond_clause
    return dict(
        headline=f'{name} of {facts["homeworld"]} — Beyond the Star Forge',
        paragraphs=[force_clause, p2.strip()],
    )


def format_credits_lines(name, epilogue_data, *, width=54):
    """Wrap `epilogue_data` into centered short lines suitable for KotOR's `CreditsGUI` (`LB_CREDITS`)."""
    who = str(name or 'Companion').upper()
    headline = str((epilogue_data or {}).get('headline') or f'THE ROAD OF {who}')
    out = [
        'KOTOR: UNSCRIPTED — COMPANION CHRONICLE',
        headline.upper()[:72],
        ' ',
    ]
    for para in (epilogue_data or {}).get('paragraphs') or ():
        for wrapped in textwrap.wrap(' '.join(str(para).split()), width=width):
            out.append(wrapped)
        out.append(' ')
    return out[:64]


def render_chronicle_card_html(entry):
    """Render a self-contained, printable/shareable Old Republic HTML Chronicle Card for a companion."""
    e = entry if isinstance(entry, dict) else {}
    name = html.escape(str(e.get('name') or 'Unknown Traveller'))
    occ = html.escape(str(e.get('occupation') or 'Frontier Spacer'))
    home = html.escape(str(e.get('homeworld') or 'Outer Rim'))
    classes = html.escape(str(e.get('classes') or 'Scout 1'))
    align = e.get('alignment') if isinstance(e.get('alignment'), dict) else {}
    side_name = str(align.get('side') or 'neutral').lower()
    accent = '#38d6f5' if side_name == 'light' else ('#f25f6b' if side_name == 'dark' else '#ebb856')
    bond_raw = _format_bond_words((e.get('bond') or {}).get('words'))
    bond_sentence = (bond_raw[0].upper() + bond_raw[1:] + '.') if bond_raw else 'Travelled together across the galaxy.'
    bond = html.escape(bond_sentence)
    summary = html.escape(str(e.get('summary') or ''))
    epilogue_paras = e.get('epilogue_paragraphs') or (
        [e['farewell']] if e.get('farewell') else ['Their road through the Old Republic remains etched in memory.']
    )
    paras_html = ''.join(f'<p>{html.escape(str(p))}</p>' for p in epilogue_paras[:3] if str(p).strip())
    raw_parted = e.get('parted_at')
    where = html.escape(
        str(raw_parted.get('place') if isinstance(raw_parted, dict) else (raw_parted or 'The Star Forge'))
    )

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>{name} — KotOR: Unscripted Campaign Chronicle</title>
<style>
  body {{ margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
         background:radial-gradient(circle at 50% 0%, #13203d 0%, #050811 70%); color:#eef3fb;
         font-family:"Segoe UI",system-ui,sans-serif; padding:24px; }}
  .card {{ max-width:680px; width:100%; background:linear-gradient(160deg,#0c1528 0%,#070b14 100%);
          border:2px solid {accent}; border-radius:18px; padding:32px 36px;
          box-shadow:0 24px 64px rgba(0,0,0,0.85), 0 0 38px {accent}33; }}
  .kicker {{ font-size:11px; letter-spacing:0.22em; text-transform:uppercase; color:{accent}; font-weight:800; }}
  h1 {{ margin:6px 0 4px; font-size:32px; color:#fff5dc; letter-spacing:0.02em; }}
  .meta {{ font-size:13.5px; color:#9fb2d1; margin-bottom:18px; }}
  .pill {{ display:inline-block; padding:3px 10px; border-radius:99px; border:1px solid {accent};
           color:{accent}; font-size:11px; font-weight:700; text-transform:uppercase; margin-right:6px; }}
  .section {{ border-top:1px solid rgba(255,255,255,0.1); padding-top:14px; margin-top:14px; }}
  .section h3 {{ margin:0 0 8px; font-size:12px; letter-spacing:0.15em; text-transform:uppercase; color:#ebb856; }}
  p {{ margin:0 0 10px; font-size:14px; line-height:1.58; color:#dbe6f7; }}
  .footer {{ margin-top:18px; display:flex; justify-content:space-between; font-size:11.5px; color:#7f93b5; }}
</style></head><body>
  <article class="card">
    <div class="kicker">KotOR: Unscripted • Official Campaign Chronicle</div>
    <h1>{name}</h1>
    <div class="meta">
      <span class="pill">{classes}</span>
      <span class="pill">{html.escape(side_name.title())} Alignment</span>
      <span>{occ} from {home}</span>
    </div>
    {f'<div class="section"><h3>Who They Were</h3><p>{summary}</p></div>' if summary else ''}
    <div class="section"><h3>Bond Forged on the Road</h3><p>{bond}</p></div>
    <div class="section"><h3>Closing Chronicle ({where})</h3>{paras_html}</div>
    <div class="footer">
      <span>Generated Unscripted Companion • Zero Scripted Lines</span>
      <span>Star Wars: Knights of the Old Republic</span>
    </div>
  </article>
</body></html>
"""


def watch(ctrl, context, now=0.0):
    """Stage personalized companion epilogue lines into `CreditsGUI` (`coopepilogue`) on endgame modules."""
    if not getattr(ctrl, 'coopepilogue_supported', True):
        return
    bridge = getattr(ctrl, 'bridge', None)
    if bridge is None or not getattr(bridge, 'host', None) or not hasattr(bridge, 'stage_epilogue'):
        return
    pending = getattr(ctrl, '_epilogue_pending', None)
    if pending is not None and pending[0].done():
        fut, whose, epoch = pending
        ctrl._epilogue_pending = None
        try:
            ep_data = fut.result()
            prof_now = ctrl.profile.snapshot()
            if epoch == ctrl.epoch and prof_now.get('name') == whose and isinstance(ep_data, dict):
                ctrl._latest_epilogue = ep_data
                bridge.stage_epilogue(format_credits_lines(whose, ep_data))
                ctrl._set(last_action=f'Staged Star Wars credits chronicle for {whose}.')
        except Exception:
            pass

    ctx = context if isinstance(context, dict) else {}
    mod = str(ctx.get('module') or '').strip().lower()
    if not is_endgame_module(mod):
        return
    prof = ctrl.profile.snapshot()
    if not prof.get('sheet'):
        return
    stamp_key = (prof.get('name'), mod[:7])
    if getattr(ctrl, '_epilogue_staged_for', None) == stamp_key:
        return
    ctrl._epilogue_staged_for = stamp_key
    own_sheet = ctx.get('own_sheet') or getattr(bridge, 'own_sheet', None)
    partner = ctrl._partner_name()
    highlights = []
    try:
        rec = ctrl._memory()
        highlights = [e['text'] for e in rec.select(kinds=('noted', 'opinion', 'fight'), limit=8)]
    except Exception:
        highlights = []
    facts = journey_facts(prof, own_sheet=own_sheet, partner=partner, record_highlights=highlights)
    initial = getattr(ctrl, '_latest_epilogue', None) or fallback_epilogue(facts)
    ctrl._latest_epilogue = initial
    try:
        bridge.stage_epilogue(format_credits_lines(prof['name'], initial))
    except (RuntimeError, OSError, ValueError) as error:
        if 'Unknown command' in str(error) or 'refused' in str(error).lower():
            ctrl.coopepilogue_supported = False
        return

    if (ctrl.state.get('mode') == 'player2' and prof.get('background', True)
            and prof.get('game_client_id') and getattr(ctrl, '_epilogue_pending', None) is None):
        client = ctrl.client_factory(prof['game_client_id'])
        if hasattr(client, 'write_epilogue'):
            fut = ctrl.life_executor.submit(
                client.write_epilogue, prof,
                own_sheet=own_sheet, partner=partner, record_highlights=highlights,
            )
            ctrl._epilogue_pending = (fut, prof['name'], ctrl.epoch)
