"""Unit tests for Wave 5 F16 / P18: whispered companion reactions during canon NPC dialogues (`interject.py`)."""
from kotor_player2 import interject


def _base_profile():
    return dict(
        name='Dessa',
        introduced=True,
        speaks_first='sometimes',
        background=True,
        sheet=dict(identity=dict(name='Dessa')),
    )


def _host_conv(dialog='dan13_crattis', entry=4, text='Listen closely: Czerka pays good credits for anyone willing to look the other way out on the plains.',
               speaker_id=42, speaker='dan13_crattis', screen='conversation', kind='dialog'):
    return dict(
        module='danm13',
        screen=screen,
        party=[dict(id=2, name='Kaela', tag='player')],
        nearby=[dict(id=42, name='Crattis Yurkal', tag='dan13_crattis')],
        conversation=dict(
            kind=kind,
            dialog=dialog,
            entry=entry,
            speakerId=speaker_id,
            speaker=speaker,
            owner=42,
            text=text,
        ),
    )


def test_extract_npc_line_resolves_localized_name_and_skips_p2talk_computer_and_short_lines():
    host = _host_conv()
    got = interject.extract_npc_line(host, dict(player='Kaela'), own_name='Dessa')
    assert got == (
        'dan13_crattis',
        4,
        'Crattis Yurkal',
        'Listen closely: Czerka pays good credits for anyone willing to look the other way out on the plains.',
    )

    # Own conversation screen (`p2talk`), computer terminals, short barks, and player lines are ignored
    assert interject.extract_npc_line(_host_conv(dialog='p2talk'), dict(player='Kaela'), own_name='Dessa') is None
    assert interject.extract_npc_line(_host_conv(kind='computer'), dict(player='Kaela'), own_name='Dessa') is None
    assert interject.extract_npc_line(_host_conv(text='Hello there.'), dict(player='Kaela'), own_name='Dessa') is None
    assert interject.extract_npc_line(_host_conv(speaker_id=2, speaker='player'), dict(player='Kaela'), own_name='Dessa') is None

    # Raw unresolved tags with underscores never leak into model prompts
    raw_host = dict(
        module='danm13',
        screen='conversation',
        party=[],
        nearby=[],
        conversation=dict(kind='dialog', dialog='unk_dlg', entry=1, speaker='raw_npc_tag_01',
                          text='A long line spoken by an object whose localized name is not yet known to us.'),
    )
    assert interject.extract_npc_line(raw_host, dict(player='Kaela'), own_name='Dessa') is None


def test_eligible_line_respects_settings_cooldown_and_entry_deduplication():
    st = interject.new_state()
    prof = _base_profile()
    host = _host_conv()
    place = dict(player='Kaela')

    # Eligible at t=100
    assert interject.eligible_line(st, prof, host, place, now=100.0) is not None

    # Deduplicated once seen
    interject.mark_seen(st, 'dan13_crattis', 4)
    assert interject.eligible_line(st, prof, host, place, now=200.0) is None

    # Next entry blocked while inside 75s cooldown
    st['last_whisper_at'] = 200.0
    host_e5 = _host_conv(entry=5)
    assert interject.eligible_line(st, prof, host_e5, place, now=240.0) is None
    assert interject.eligible_line(st, prof, host_e5, place, now=276.0) is not None

    # Respects `speaks_first` and `background` settings
    assert interject.eligible_line(st, dict(prof, speaks_first='never'), host_e5, place, now=300.0) is None
    assert interject.eligible_line(st, dict(prof, background=False), host_e5, place, now=300.0) is None
    assert interject.eligible_line(st, prof, host_e5, place, now=300.0, in_own_talk=True) is None


def test_check_interject_sanitizes_quotes_asterisks_and_silent_pass():
    quiet = interject.check_interject(dict(whisper='   ', delivery='', thought='Nothing worth interrupting over.'))
    assert quiet['whisper'] == ''

    spoken = interject.check_interject(dict(
        whisper='  "*Don\'t buy a word of his story, Kaela — watch his hands.*"  ',
        delivery='',
        thought='He is stalling for an ambush.',
    ))
    assert spoken['whisper'] == "Don't buy a word of his story, Kaela — watch his hands."
    assert 'whisper' in spoken['delivery']
