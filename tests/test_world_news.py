"""GUIDE-4: world events reach players as the world (tremors, locals, calls), never as banners."""
from __future__ import annotations

from pathlib import Path
import random
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from kotor_player2 import (  # noqa: E402
    ailive_compiler as compiler_mod,
    leads as leads_mod,
    story_director as story_mod,
    world_news as news_mod,
)
from test_leads import _boot, _heard  # noqa: E402

BANNER_RE = re.compile(r'\[(WORLD|KRAYT|EVENT|GALAXY|TERRITORY|RALLY)[A-Z !]*\]')


def _item(kind='krayt', zone='tat_m18aa', phase='stirring', now=1000.0, **kw):
    return news_mod.make_item(kind, zone, phase=phase, what=kw.pop('what', 'something stirs'), now=now, **kw)


class ReachTests(unittest.TestCase):
    def test_places_are_named_as_people_say_them_without_menu_tags(self):
        # Player2 repeated "Ahto East (GenoHaradan)" and "Raid: The Star Forge (Lv 20)" word for word (2026-12-11).
        self.assertEqual(news_mod.place_of('manm26ab'), 'Ahto East')
        self.assertEqual(news_mod.place_of('raid_star_forge'), 'Star Forge')
        self.assertEqual(news_mod.place_of('tar_m03aa'), 'Lower City Streets')

    def test_a_call_about_a_place_elsewhere_must_say_the_way(self):
        # Finder run 2 (2026-12-11): Player2's krayt calls named the Dune Sea but not the transit; testers got lost.
        item = news_mod.make_item('krayt', 'tat_m18aa', phase='stirring', what='x', now=0.0, key='k',
                                  name='the Elder Krayt Matriarch')
        route = 'local transit to the Dune Sea'
        fb = news_mod.fallback_call(item, 'Aria', 'Pell', route, 'the Local City Transit, to the east, close by')
        self.assertIn('Take local transit to the Dune Sea, from the Local City Transit, to the east, close by.', fb)
        line, used = news_mod.accept_call("Aria, the krayt stirs under the Dune Sea. Hunters are heading out; "
                                          "you could help.", item, fb, route)
        self.assertEqual((line, used), (fb, False))
        line, used = news_mod.accept_call("Aria, the krayt stirs under the Dune Sea. Hunters are heading out; take "
                                          "the transit east and help.", item, fb, route)
        self.assertTrue(used)
        self.assertTrue(news_mod.names_the_way('anything', 'right here'))

    def test_a_call_that_names_a_transit_that_is_not_here_is_not_used(self):
        # Voice probe round 3 (2026-12-11): "Take the East Dune Transit eastward now." Tatooine has no such thing.
        item = news_mod.make_item('krayt', 'tat_m18aa', phase='surfaced', what='x', now=0.0, key='k',
                                  name='the Elder Krayt Matriarch')
        route, ways = 'local transit to the Dune Sea', ['Local City Transit', 'Job Board']
        fb = news_mod.fallback_call(item, 'Aria', 'Pell', route)
        made_up = "Aria, the krayt has surfaced in the Dune Sea. Hunters are out; take the East Dune Transit now."
        self.assertEqual(news_mod.accept_call(made_up, item, fb, route, ways), (fb, False))
        real = made_up.replace('East Dune Transit', 'Local City Transit')
        self.assertTrue(news_mod.accept_call(real, item, fb, route, ways)[1])

    def test_a_call_that_warns_the_player_off_is_not_used(self):
        # Player2 calls said "stay clear" and "keep a low profile"; blind testers then never went (2026-12-11).
        item = news_mod.make_item('boss', 'tar_m03aa', phase='awake', what='x', now=0.0, key='k', name='Enforcer')
        fb = news_mod.fallback_call(item, 'Aria', 'Vasce', 'local transit to Lower City Streets')
        line, used = news_mod.accept_call("Aria, the Enforcer is roaming the Lower City Streets. Stay clear of it.",
                                          item, fb)
        self.assertFalse(used)
        self.assertIn('you could help', line)
        line, used = news_mod.accept_call("Aria, the Enforcer is roaming the Lower City Streets. Hunters are heading "
                                          "out; you could tip it.", item, fb)
        self.assertTrue(used)

    def test_the_krayt_shakes_its_zone_and_its_neighbours_and_nobody_off_world(self):
        k = _item()
        self.assertEqual(news_mod.tremor_for(k, 'tat_m18aa'), 'heavy')
        self.assertEqual(news_mod.tremor_for(k, 'tat_m17aa'), 'light')     # Anchorhead
        self.assertEqual(news_mod.tremor_for(k, 'tat_m20aa'), 'light')     # the Sand People enclave
        self.assertEqual(news_mod.tremor_for(k, 'tat_m17ag'), '')          # the Czerka office: talk, no tremor
        self.assertEqual(news_mod.cues_for(k, 'tat_m17ag'), {'talk', 'call'})
        self.assertEqual(news_mod.tremor_for(k, 'manm26aa'), '')
        self.assertEqual(news_mod.cues_for(k, 'manm26aa'), set())          # another planet hears nothing
        self.assertEqual(news_mod.tremor_for(dict(k, phase='fallen'), 'tat_m18aa'), '')

    def test_only_the_krayt_roars_loud_close_faint_far(self):
        k = _item()
        self.assertEqual(news_mod.sound_for(k, 'heavy'), (news_mod.ROAR_SOUND, 100))
        self.assertEqual(news_mod.sound_for(k, 'light'), (news_mod.ROAR_SOUND, 40))
        self.assertIsNone(news_mod.sound_for(k, ''))
        self.assertIsNone(news_mod.sound_for(_item('boss', 'tar_m03aa', 'awake'), 'heavy'))
        self.assertLessEqual(len(news_mod.ROAR_SOUND), 16)

    def test_a_city_under_invasion_sounds_its_alarm_while_raiders_fight(self):
        raid = news_mod.make_item('galaxy_event', 'tar_m02aa', phase='fighting', what='raiders landed', now=0.0,
                                  key='invasion:raiders:1', pos=(1.0, 2.0, 0.0))
        self.assertEqual(news_mod.sound_for(raid, 'heavy'), (news_mod.SIREN_SOUND, 90))
        self.assertEqual(news_mod.sound_for(raid, 'light'), (news_mod.SIREN_SOUND, 45))
        self.assertIsNone(news_mod.sound_for(raid, ''))
        done = dict(raid, phase='over')
        self.assertIsNone(news_mod.sound_for(done, 'heavy'))
        other = news_mod.make_item('galaxy_event', 'tar_m02aa', phase='fighting', what='a duel', now=0.0,
                                   key='duel:1')
        self.assertIsNone(news_mod.sound_for(other, 'heavy'))
        self.assertLessEqual(len(news_mod.SIREN_SOUND), 16)

    def test_a_boss_is_felt_by_its_footfalls_closer_is_harder(self):
        b = _item('boss', 'tar_m03aa', 'awake', pos=(100.0, 100.0, 0.0), name='Swoop Syndicate Enforcer')
        self.assertEqual(news_mod.tremor_for(b, 'tar_m03aa', (110.0, 100.0, 0.0)), 'heavy')
        self.assertEqual(news_mod.tremor_for(b, 'tar_m03aa', (180.0, 100.0, 0.0)), 'light')
        self.assertEqual(news_mod.tremor_for(b, 'tar_m03aa', (300.0, 100.0, 0.0)), '')
        self.assertEqual(news_mod.tremor_for(b, 'tar_m02aa', (100.0, 100.0, 0.0)), '')   # the next zone over
        self.assertIn('talk', news_mod.cues_for(b, 'tar_m02aa'))

    def test_galaxy_news_is_talked_of_everywhere_but_shakes_nobody_far_off(self):
        g = _item('flashpoint', 'unk_m44ac', 'awake', galaxy_wide=True, name='Darth Revan')
        self.assertEqual(news_mod.reach(g, 'tar_m02aa'), 'galaxy')
        self.assertEqual(news_mod.cues_for(g, 'tar_m02aa'), {'talk'})
        self.assertEqual(news_mod.tremor_for(g, 'tar_m02aa', (0, 0, 0)), '')

    def test_overlapping_news_the_most_important_leads(self):
        items = [_item('conquest', 'tat_m18aa', 'active', galaxy_wide=True),
                 _item('boss', 'tat_m18aa', 'awake', key='b'),
                 _item('krayt', 'tat_m18aa', 'stirring', key='k')]
        self.assertEqual(news_mod.lead_item(items, 'tat_m17aa')['kind'], 'krayt')
        self.assertEqual(news_mod.lead_item(items[:2], 'tat_m17aa')['kind'], 'boss')
        self.assertIsNone(news_mod.lead_item(items[1:], 'manm26aa'))

    def test_remarks_are_short_clean_and_name_the_place(self):
        rng = random.Random(3)
        for kind, phase in (('krayt', 'stirring'), ('krayt', 'surfaced'), ('krayt', 'fallen'), ('boss', 'awake'),
                            ('galaxy_event', 'fighting'), ('conquest', 'active')):
            it = _item(kind, 'tat_m18aa', phase, name='the Elder Krayt Matriarch')
            for zone in ('tat_m18aa', 'tat_m17aa'):
                line = news_mod.fallback_bark(it, zone, rng)
                self.assertLessEqual(len(line), news_mod.BARK_MAX, line)
                self.assertTrue(leads_mod.is_clean(line), line)
        b = _item('boss', 'tar_m03aa', 'awake', pos=(100.0, 100.0, 0.0), name='Swoop Syndicate Enforcer')
        self.assertIn('to the north', news_mod.fallback_bark(b, 'tar_m03aa', None, from_pos=(100.0, 40.0, 0.0)))
        self.assertEqual(news_mod.accept_remark('The krayt is up in the Dune Sea!', _item()),
                         'The krayt is up in the Dune Sea!')
        self.assertEqual(news_mod.accept_remark('Type !krayt to join the hunt in the Dune Sea', _item()), '')
        self.assertEqual(news_mod.accept_remark('Something is out there.', _item()), '')   # names no place


class SharedNewsTests(unittest.TestCase):
    def test_shards_share_news_and_talk_stops_when_it_ends(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = news_mod.WorldNews(tmp), news_mod.WorldNews(tmp)
            a.post(_item(now=1000.0, key='krayt:1'))
            self.assertEqual([i['id'] for i in b.felt_in('tat_m17aa', 1001.0)], ['krayt:1'])
            a.post(_item(phase='surfaced', now=1100.0, key='krayt:1'))
            got = b.felt_in('tat_m17aa', 1101.0)[0]
            self.assertEqual((got['phase'], got['started']), ('surfaced', 1000.0))
            b.end('krayt:1')
            self.assertEqual(a.felt_in('tat_m17aa', 1102.0), [])
            a.post(_item(now=1000.0, key='krayt:2', ttl=30.0))
            self.assertEqual(b.felt_in('tat_m17aa', 1031.0), [])                 # it lapses on its own


def _ops(daemon):
    seen = []
    real = daemon._sandbox_op

    def rec(*args):
        seen.append(args)
        return real(*args)
    daemon._sandbox_op = rec
    return seen


class ServerCueTests(unittest.TestCase):
    def _boot(self, tmp, zone, **kw):
        daemon, host, clock = _boot(Path(tmp), zone, **kw)
        wall = [5_000_000.0]
        daemon._news_clock = lambda: wall[0]
        return daemon, host, clock, wall

    def test_the_krayt_stirring_is_felt_heard_and_called_in_anchorhead_with_no_banner(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock, wall = self._boot(tmp, 'tat_m17aa', level=14)
            ops = _ops(daemon)
            other = news_mod.WorldNews(daemon.server_dir)        # the Dune Sea shard posts the news
            other.post(news_mod.make_item('krayt', 'tat_m18aa', phase='stirring', now=wall[0], key='krayt:9',
                                          name='the Elder Krayt Matriarch',
                                          what='something enormous is moving deep under the Dune Sea'))
            daemon._tick_world_cues(1000.0, host.clients)
            self.assertIn(('vfx', news_mod.SHAKE_LIGHT, 'Aria'), ops)
            # ...and heard: a faint roar at Aria's feet (GUIDE-4 #269).
            roars = [o for o in ops if o[0] == 'sound']
            self.assertEqual(len(roars), 1, ops)
            self.assertEqual((roars[0][1], roars[0][-1]), (news_mod.ROAR_SOUND, news_mod.ROAR_LOUDNESS['light']))
            line = daemon._ambient_event_remark(daemon._hub_greeter())
            self.assertIn('Dune Sea', line)
            self.assertLessEqual(len(line), news_mod.BARK_MAX)
            for t in (1050.0, 1100.0):                            # settle, then the contact calls
                daemon._tick_world_cues(t, host.clients)
            heard = _heard(host)
            self.assertIn('[Comlink - Pell]', heard)
            self.assertIn('Dune Sea', heard)
            self.assertIn('local transit to Dune Sea', heard)
            n = heard.count('[Comlink')
            for t in (1200.0, 1400.0, 1700.0):
                daemon._tick_world_cues(t, host.clients)
            self.assertEqual(_heard(host).count('[Comlink'), n)    # one call per event
            self.assertFalse([s for s in host.said if BANNER_RE.search(s)])
            self.assertFalse(BANNER_RE.search(_heard(host)))

    def test_no_call_points_a_player_beyond_their_reach(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock, wall = self._boot(tmp, 'tat_m17aa', level=2)
            news_mod.WorldNews(daemon.server_dir).post(news_mod.make_item(
                'krayt', 'tat_m18aa', phase='stirring', now=wall[0], key='krayt:9', what='a krayt stirs'))
            for t in (1000.0, 1050.0, 1100.0, 1300.0):
                daemon._tick_world_cues(t, host.clients)
            self.assertNotIn('[Comlink', _heard(host))               # level 2 is not sent to the Dune Sea
            self.assertTrue([e for e in daemon.cue_log if e['kind'] == 'tremor'])   # but the ground still shakes

    def test_locals_know_the_news_when_asked(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock, wall = self._boot(tmp, 'tat_m17aa', level=14)
            daemon.world_event('krayt', phase='surfaced', zone_id='tat_m18aa', key='krayt:9',
                               what='the Elder Krayt Matriarch has broken the surface of the Dune Sea')
            fact = daemon._news_fact_for_talk()
            self.assertIn('broken the surface of the Dune Sea', fact)
            self.assertIn('way there: local transit to Dune Sea', fact)
            block = compiler_mod._build_world_news(dict(world_news=fact))
            self.assertTrue(block.startswith('WORLD NEWS'))
            greeter = daemon._hub_greeter()
            dossier = story_mod.build_npc_ground_truth_dossier(daemon, greeter, 'Aria', daemon.host.clients[0],
                                                               'what is going on?')
            self.assertIn('Dune Sea', dossier['world_news'])
            prompt = compiler_mod.compile_npc_prompt(dossier, max_chars=2200)     # the budget grounded talk uses
            self.assertIn('WORLD NEWS', prompt['system_prompt'])

    def test_world_events_never_banner_on_any_shard(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock, wall = self._boot(tmp, 'tar_m02aa')
            relayed = []
            daemon.broadcast_callback = relayed.append
            daemon.broadcast_world_event('The Rakatan Crucible has ignited!', kind='flashpoint', phase='awake',
                                         zone_id='unk_m44ac', key='revan', what='Darth Revan walks the Star Forge')
            self.assertEqual(relayed, [])                             # nothing goes to the cluster's banner
            self.assertFalse([s for s in host.said if BANNER_RE.search(s)])
            self.assertIn('[WORLD EVENT] The Rakatan Crucible has ignited!', daemon.events)   # admins still see it
            self.assertEqual(news_mod.WorldNews(daemon.server_dir).felt_in('tar_m02aa', wall[0])[0]['id'], 'revan')

    def test_a_boss_is_news_its_footfalls_lead_to_it_and_its_fall_ends_the_talk(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock, wall = self._boot(tmp, 'tar_m03aa', level=6)
            boss = daemon.boss
            self.assertTrue(boss and boss.get('news_key'))
            item = daemon._news().items[boss['news_key']]
            self.assertEqual((item['kind'], item['phase']), ('boss', 'awake'))
            ops = _ops(daemon)
            aria = host.clients[0]['guest']
            aria['position'] = [boss['anchor'][0] + 10.0, boss['anchor'][1], boss['anchor'][2]]
            daemon._next_tremor_at.clear()        # the boot tick ran on the real clock
            daemon._tick_world_cues(2000.0, host.clients)
            self.assertIn(('vfx', news_mod.SHAKE_HEAVY, 'Aria'), ops)
            self.assertFalse([o for o in ops if o[0] == 'sound'])     # a boss's footfalls make no roar
            aria['position'] = [boss['anchor'][0] + 400.0, boss['anchor'][1], boss['anchor'][2]]
            daemon._next_tremor_at.clear()
            ops.clear()
            daemon._tick_world_cues(2100.0, host.clients)
            self.assertFalse([o for o in ops if o[0] == 'vfx'])
            daemon._boss_news('fallen', 'the enforcer was brought down', admin_line='[WORLD BOSS SLAIN] x')
            wall[0] += news_mod.DEFAULT_TTL['boss']
            self.assertEqual(daemon._news().felt_in('tar_m02aa', wall[0]), [])
            self.assertFalse([s for s in host.said if BANNER_RE.search(s)])

    def test_a_player_called_from_elsewhere_is_guided_in_once_they_arrive(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock, wall = self._boot(tmp, 'tar_m03aa', level=6)
            boss = daemon.boss
            aria = host.clients[0]['guest']
            aria['position'] = [boss['anchor'][0], boss['anchor'][1] - 40.0, boss['anchor'][2]]   # it is north of her
            prec = daemon._ensure_player('Aria', mark_dirty=True)
            prec['news_calls'] = {boss['news_key']: wall[0] - 60.0}     # called in the Upper City a minute ago
            prec['news_call_at'] = wall[0] - 60.0
            daemon._news_first_seen, daemon._news_call_due = {}, {}     # the boot tick ran on the real clock
            for t in (3000.0, 3008.0, 3016.0):          # no 45 s settle and no 4-minute gap for a follow-up
                daemon._tick_world_cues(t, host.clients)
            heard = _heard(host)
            self.assertIn('[Comlink - ', heard)
            self.assertIn('to the north', heard)
            self.assertIn('from where you stand', heard)
            n = heard.count('[Comlink')
            for t in (3100.0, 3400.0):
                daemon._tick_world_cues(t, host.clients)
            self.assertEqual(_heard(host).count('[Comlink'), n)      # once

    def test_a_call_to_a_player_already_there_must_give_the_right_heading(self):
        item = _item('boss', 'tar_m03aa', phase='awake', name='Swoop Syndicate Enforcer',
                     what='a Swoop Syndicate Enforcer is roaming the Lower City Streets')
        self.assertEqual(item['place'], 'Lower City Streets')
        here = 'to the northeast, across the plaza'
        fb = news_mod.fallback_call(item, 'Aria', 'Vasce', '', '', here)
        self.assertIn("it's to the northeast, across the plaza from where you stand", fb)
        ok = 'Aria, the Swoop Syndicate Enforcer is in the Lower City Streets, north-east of you. Hunters need you.'
        self.assertEqual(news_mod.accept_call(ok, item, fb, '', (), here), (ok, True))
        wrong = 'Aria, the Swoop Syndicate Enforcer is in the Lower City Streets; head south. Hunters need you.'
        self.assertEqual(news_mod.accept_call(wrong, item, fb, '', (), here), (fb, False))
        none = 'Aria, the Swoop Syndicate Enforcer is in the Lower City Streets. Hunters need you.'
        self.assertEqual(news_mod.accept_call(none, item, fb, '', (), here), (fb, False))
        self.assertEqual(news_mod.accept_call(none, item, fb, '', ()), (none, True))   # elsewhere: no heading needed


if __name__ == '__main__':
    unittest.main()
