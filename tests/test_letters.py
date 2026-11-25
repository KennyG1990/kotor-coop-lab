"""Unit tests for Wave 5 F17 / P19: physical companion-written Datapad letters (`letters.py`)."""
from kotor_player2 import letters


def _prof(**extra):
    base = dict(
        name='Dessa',
        introduced=True,
        background=True,
        bond=dict(trust=40),
        jedi=dict(awakened=False),
        milestones_seen=[],
        letters_sent=[],
        sheet=dict(identity=dict(name='Dessa', homeworld='Telos')),
    )
    base.update(extra)
    return base


def test_next_due_trigger_prioritizes_milestones_jedi_and_high_trust_once_each():
    ctx = dict(connected=True, fighting=False, leader=dict(name='Kaela'))

    # Below thresholds -> None
    assert letters.next_due_trigger(_prof(), ctx) is None

    # High trust (`>= 75`) triggers `trust_bond` once
    p_trust = _prof(bond=dict(trust=78))
    trig = letters.next_due_trigger(p_trust, ctx)
    assert trig is not None and trig[0] == 'trust_bond'
    assert letters.next_due_trigger(_prof(bond=dict(trust=78), letters_sent=['trust_bond']), ctx) is None

    # Force awakening triggers `jedi_awakened`
    p_jedi = _prof(jedi=dict(awakened=True, awakened_power_name='Force Push'))
    trig_j = letters.next_due_trigger(p_jedi, ctx)
    assert trig_j is not None and trig_j[0] == 'jedi_awakened' and 'Force Push' in trig_j[1]

    # Campaign milestone triggers `milestone_taris_escaped` and pauses during combat
    p_ms = _prof(milestones_seen=['taris_escaped'])
    assert letters.next_due_trigger(p_ms, dict(ctx, fighting=True)) is None
    trig_m = letters.next_due_trigger(p_ms, ctx)
    assert trig_m is not None and trig_m[0] == 'milestone_taris_escaped'


def test_check_letter_prefixes_companion_name_and_signs_body():
    out = letters.check_letter(
        dict(title='After the Bombardment', body='Kaela, I still smell the smoke from the lower decks on my coat. Glad we made the jump together.'),
        own_name='Dessa',
    )
    assert out['title'].startswith("Dessa's Datapad")
    assert out['body'].endswith('— Dessa')
    assert letters.datapad_tag('Dessa', 'milestone_taris_escaped').startswith('p2_dessa_')
