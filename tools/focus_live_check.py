"""Live check, Player2 embeddings: which rules a reply is sent for each kind of line, and how much smaller it is.

For a set of lines a player might say, the rules chosen by meaning (focus.py) are printed beside what each line plainly
needs; the size of the reply's request with and without the choosing is measured on the test companion. Only the
embeddings are asked of Player2.

  python tools/focus_live_check.py
"""
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import focus  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

# (the line, rules it plainly needs, rules it plainly does not)
LINES = (
    ('What is in that footlocker?', {'loot'}, {'build', 'party'}),
    ('Open the footlocker and tell me what you find.', {'loot'}, {'build'}),
    ('Give me that blaster pistol back.', {'hand_back'}, {'loot', 'build'}),
    ('Put on the armour I gave you.', {'gear'}, {'party', 'build'}),
    ('Can you pick the lock on that door?', {'use_skill'}, {'party', 'build'}),
    ('Slice that terminal for me.', {'use_skill'}, {'party'}),
    ('Search this whole room and check every crate.', {'task'}, {'build'}),
    ('Go to the door and then open it.', {'then'}, {'build'}),
    ('How do you fight? Would you use the Force?', {'discipline'}, {'loot'}),
    ('What do you think of Carth?', {'party'}, {'loot', 'use_skill'}),
    ('What will you learn when you get stronger?', {'build'}, {'loot', 'hand_back'}),
    ('Open it again, maybe we missed something.', {'loot'}, {'build', 'party'}),
    ('How are you holding up?', set(), {'loot', 'use_skill', 'hand_back'}),
    ('Tell me about your mother.', set(), {'loot', 'use_skill', 'hand_back'}),
)


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client = Player2Client(key)
    temp = tempfile.mkdtemp(dir=str(ROOT / 'local'))
    profile = ProfileStore(Path(temp) / 'profile.json')
    profile.configure({'game_client_id': key})
    profile.set_sheet(sheet())
    profile.set_discipline(dict(arms='pistol', why='A sidearm leaves a hand for the wounded.', chosen_by='them'))
    own = dict(level=5, classes=[dict(id=1, name='Scout', level=5)], abilities=[], feats=[dict(id=30, name='Rapid Shot', description='Extra shot.')] * 1,
               powers=[], skills=[dict(id=i, name=n, rank=4, value=6, untrained=True) for i, n in enumerate(('computeruse', 'demolitions', 'stealth', 'awareness', 'persuade', 'repair', 'security', 'treatinjury'))],
               hp=30, maxHp=30, force=0, maxForce=0)
    gear = dict(slots=[dict(slot=4, name='main hand', item=dict(tpl='g_w_blstrpstl001', name='Blaster Pistol', description=''))],
                bag=[dict(tpl='g_i_medeqpmnt01', name='Medpac', stack=2, slots=[], use='heal')])
    context = dict(connected=True, actions_allowed=True, module='end_m01aa', own_sheet=own, own_gear=gear,
                   nearby=[dict(id=7, name='Footlocker', type='placeable', dist=3.0, container=True), dict(id=8, name='Door', type='door', dist=6.0, locked=True)],
                   party_with_you=['Carth'], leader=dict(id=2, name='Hero', hp=30, maxhp=30))
    full = len(client._decision_request(profile.snapshot(), 'x', context, None, False)[0][0]['content'])
    print(f'Full request: {full} characters of rules and state.\n', flush=True)
    hits = misses = noise = 0
    sizes = []
    for line, needed, unneeded in LINES:
        meaning = focus.by_meaning(line, client.embed)
        size = len(client._decision_request(profile.snapshot(), line, dict(context, _focus=sorted(meaning or [])), None, False)[0][0]['content'])
        sizes.append(size)
        got = set(meaning or [])
        missed, extra = needed - got, got & unneeded
        hits += len(needed & got)
        misses += len(missed)
        noise += len(extra)
        print(f"{'OK ' if not missed and not extra else 'BAD'} {size:6d} ({100 * size // full}%)  {line}\n      chosen: {sorted(got)}"
              + (f"\n      MISSED: {sorted(missed)}" if missed else '') + (f"\n      NOT NEEDED: {sorted(extra)}" if extra else ''), flush=True)
    print(f"\nNeeded rules found {hits} of {hits + misses}; plainly unneeded ones chosen {noise} times. "
          f"Average request {sum(sizes) // len(sizes)} characters, {100 * sum(sizes) // (len(sizes) * full)}% of the full one.", flush=True)
    return 0 if not misses else 1


if __name__ == '__main__':
    sys.exit(main())
