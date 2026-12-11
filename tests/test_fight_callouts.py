"""#268 (GUIDE-4 follow-up): fight callouts reach players in plain words; admins keep the raw bracketed lines."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from kotor_player2 import flashpoint as fp_mod

ROOT = Path(__file__).resolve().parents[1]


class _Daemon:
    def __init__(self):
        self.said, self.admin = [], []

    def _say(self, text):
        self.said.append(text)

    def _callout(self, seen, admin=''):
        self.said.append(seen)
        self.admin.append(admin)


class PlainCalloutTests(unittest.TestCase):
    def test_tags_numbers_and_shouting_are_gone(self):
        cases = {
            "[SOAK FAILED (2/3)!] Darth Malak unleashed a Raid Shatter Nova (900 dmg)!":
                "Not enough of you stood together: Darth Malak unleashed a Raid Shatter Nova!",
            "[MECHANIC] Darth Sion slams PAIN CLEAVE — get behind him! (cost 2, 1/3 pts left)":
                "Darth Sion slams Pain Cleave - get behind him!",
            "[WARD SHATTERED!] [ORDNANCE BREACH!] Aria's Ion Grenade shattered Malak's Force Ward (1200 dmg)!":
                "Aria's Ion Grenade shattered Malak's Force Ward!",
            "[FLASHPOINT] Aria overloaded the Perimeter Mines - Sith guards vaporized (+250 XP, +150 cr)!":
                "Aria overloaded the Perimeter Mines - Sith guards vaporized!",
            "[LEVIATHAN RAID 2/3] Flip the War Droid IFF and bring down Karath!":
                "Flip the War Droid IFF and bring down Karath!",
            "A plain line stays as it is.": "A plain line stays as it is.",
        }
        for raw, want in cases.items():
            self.assertEqual(fp_mod.plain_callout(raw), want)

    def test_players_hear_the_plain_words_and_admins_the_raw_line(self):
        d = _Daemon()
        raw = "[MECHANIC] VOID BREACH! 2+ players MUST soak the Cyan Anchor! (cost 2, 1/3 pts left)"
        fp_mod.fp_say(d, raw)
        self.assertEqual(d.said, ["Void Breach! 2+ players must soak the Cyan Anchor!"])
        self.assertEqual(d.admin, [raw])
        fp_mod.fp_say(d, 'Nothing to change.')
        self.assertEqual(d.said[-1], 'Nothing to change.')
        self.assertEqual(len(d.admin), 1)

    def test_no_raid_or_krayt_callout_goes_straight_to_chat(self):
        fp_src = (ROOT / 'kotor_player2' / 'flashpoint.py').read_text(encoding='utf-8')
        self.assertNotIn('self.daemon._say(', fp_src)   # every raid line passes through fp_say
        krayt_src = (ROOT / 'kotor_player2' / 'mmo_krayt.py').read_text(encoding='utf-8')
        direct = re.findall(r"self\._say\(daemon,\s*f?['\"]\[", krayt_src)
        self.assertEqual(direct, [])


if __name__ == '__main__':
    unittest.main()
