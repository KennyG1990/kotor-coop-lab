"""Unit tests for F9: enriched `coopstore` item names/uses & Swoop/fighter-skirmish witnessing."""
from pathlib import Path
import tempfile
import unittest

from kotor_player2 import trade
from kotor_player2.record import Record, planet_of
from kotor_player2.witness import Witness, minigame_line

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = ROOT / '.scratch'


class MinigameAndStoreTests(unittest.TestCase):
    def test_minigame_line_formats_swoop_and_turret_outcomes_cleanly(self):
        self.assertEqual(planet_of('m12ab'), 'the Ebon Hawk')
        s_win = minigame_line(dict(count=1, kind='swoop', module='tat_m17mg', finished=True, elapsed=23.418, outcome='finished'), 'Kaela')
        self.assertEqual(s_win, 'Kaela finished a swoop race heat on Tatooine in 23.42 seconds.')

        s_crash = minigame_line(dict(count=2, kind='swoop', module='tar_m03mg', finished=False, elapsed=11.2, outcome='crashed'), 'Kaela')
        self.assertEqual(s_crash, 'Kaela crashed out of a swoop race heat on Taris.')

        t_win = minigame_line(dict(count=3, kind='turret', module='m12ab', finished=True, elapsed=38.5, outcome='won'), 'Kaela')
        self.assertEqual(t_win, "Kaela fought off the attacking Sith fighters from the Ebon Hawk's turret.")

    def test_witness_records_each_completed_minigame_once_and_skips_preexisting_baseline(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            rec = Record(Path(tmp) / 'record.sqlite')
            try:
                witness = Witness(rec, 'Dessa')
                # Pre-existing minigame count before companion arrived is treated as baseline, not news
                host0 = dict(module='ebo_m12aa', area='Ebon Hawk', party=[dict(id=1, name='Kaela', level=4)], nearby=[])
                place0 = dict(playedSeconds=300, player='Kaela', areaName='Ebon Hawk',
                              minigame=dict(count=2, kind='turret', module='m12ab', finished=True, elapsed=29.0, outcome='won'))
                witness.see(host0, place0)
                notes0 = rec.select(kinds=('noted',))
                self.assertEqual(notes0, [])

                # New swoop race (count 3) after arrival is recorded once and deduplicated on repeat ticks
                place1 = dict(playedSeconds=360, player='Kaela', areaName='Anchorhead Swoop Registration',
                              minigame=dict(count=3, kind='swoop', module='tat_m17mg', finished=True, elapsed=22.85, outcome='finished'))
                witness.see(dict(host0, module='tat_m17ag'), place1)
                witness.see(dict(host0, module='tat_m17ag'), place1)
                notes1 = rec.select(kinds=('noted',))
                self.assertEqual(len(notes1), 1)
                self.assertIn('22.85 seconds', notes1[0]['text'])

                # New turret skirmish (count 4) is recorded too
                place2 = dict(playedSeconds=420, player='Kaela', areaName='Ebon Hawk',
                              minigame=dict(count=4, kind='turret', module='m12ab', finished=True, elapsed=31.4, outcome='cleared'))
                witness.see(host0, place2)
                notes2 = rec.select(kinds=('noted',), newest_first=False)
                self.assertEqual(len(notes2), 2)
                self.assertIn("Ebon Hawk's turret", notes2[1]['text'])
            finally:
                rec.close()

    def test_coopstore_enriches_unknown_custom_blueprints_with_localized_name_use_and_description(self):
        rich_state = dict(
            open=True,
            credits=15000,
            stock=[
                dict(tpl='w_blaste_22', name="Cassus Fett's Heavy Pistol", description='Custom Mandalorian heavy blaster.',
                     price=10000, stack=1),
                dict(tpl='g_i_adrnaline099', name='Prototype Hyper-Stim', description='Boosts reflexes sharply.',
                     price=450, stack=5, use='guard'),
                dict(tpl='raw_unlocalized_99', name='raw_unlocalized_99', description='', price=50, stack=1),
            ],
        )
        parsed = trade.stock_items(rich_state)
        self.assertEqual([p['name'] for p in parsed], ["Cassus Fett's Heavy Pistol", 'Prototype Hyper-Stim'])
        self.assertEqual(parsed[1].get('use'), 'guard')

        msgs, _, buy_map = trade.trade_messages('WHO YOU ARE\nDessa', '', 15000, parsed, [])
        user_txt = msgs[-1]['content']
        self.assertIn("Cassus Fett's Heavy Pistol — 10000 credits (Custom Mandalorian heavy blaster.)", user_txt)
        self.assertIn('[protective/stimulant]', user_txt)
        self.assertNotIn('w_blaste_22', user_txt)
        self.assertNotIn('raw_unlocalized_99', user_txt)
        self.assertEqual(buy_map['b1']['tpl'], 'w_blaste_22')


if __name__ == '__main__':
    unittest.main()
