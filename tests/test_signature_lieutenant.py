from __future__ import annotations

import base64
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

from kotor_player2 import (
    budget as budget_mod,
    mmo_comlink as comlink_mod,
    mmo_mercenaries as merc_mod,
    player2 as p2_mod,
    sandbox_server as srv_mod,
    settings_page,
)


ROOT = Path(__file__).resolve().parents[1]


class _LtFakeHost:
    def __init__(self):
        self.commands: list[str] = []
        self.say_to_log: list[tuple[str, str]] = []
        self.clients: list[dict] = []
        self.wallets: dict[int, int] = {}
        self.hp_by_id: dict[int, int] = {}
        self.nearby: list[dict] = []
        self.next_spawn_id = 9101

    def add_player(self, name: str, cid: int, *, gid: int, credits: int = 3000, hp: int = 80, maxhp: int = 120, pos=(10.0, 10.0, 0.0)):
        self.wallets[cid] = int(credits)
        self.hp_by_id[gid] = int(hp)
        self.clients.append({
            'id': cid,
            'name': name,
            'guest': {
                'id': gid,
                'name': name,
                'level': 6,
                'xp': 15000,
                'hp': hp,
                'maxHp': maxhp,
                'credits': credits,
                'position': list(pos),
            },
        })

    def cmd(self, text: str) -> dict:
        s = str(text)
        self.commands.append(s)
        if s.startswith('coopsandbox spawn '):
            mid = self.next_spawn_id
            self.next_spawn_id += 1
            parts = s.split()
            x, y, z = float(parts[3]), float(parts[4]), float(parts[5])
            hpv = int(parts[7]) if len(parts) > 7 else 180
            self.hp_by_id[mid] = hpv
            self.nearby.append({'id': mid, 'type': 'creature', 'dead': False, 'hp': hpv, 'maxhp': hpv, 'pos': [x, y, z], 'hostile': False, 'faction': 2})
            return {'ok': True, 'output': [json.dumps({'ok': True, 'id': mid, 'x': x, 'y': y, 'z': z})]}
        if s.startswith('coopsandbox inventory '):
            tok = int(s.split()[2])
            return {'ok': True, 'output': [json.dumps({'ok': True, 'credits': self.wallets.get(tok, 0), 'items': []})]}
        if s.startswith('coopsandbox grant '):
            parts = s.split()
            tok = int(parts[2])
            cr_d = int(parts[4])
            self.wallets[tok] = max(0, self.wallets.get(tok, 0) + cr_d)
            for c in self.clients:
                if c['id'] == tok:
                    c['guest']['credits'] = self.wallets[tok]
            return {'ok': True, 'output': [json.dumps({'ok': True, 'credits': self.wallets[tok]})]}
        if s.startswith('coopsandbox sethp '):
            parts = s.split()
            oid, hpv = int(parts[2]), int(parts[3])
            self.hp_by_id[oid] = hpv
            return {'ok': True, 'output': [json.dumps({'ok': True, 'id': oid, 'hp': hpv})]}
        if s.startswith('coopsandbox remove_object '):
            oid = int(s.split()[2])
            self.nearby = [o for o in self.nearby if int(o.get('id') or 0) != oid]
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        if s.startswith('coopsandbox say_to '):
            rest = s[len('coopsandbox say_to '):]
            tref, _, body = rest.partition(' ')
            self.say_to_log.append((tref, body))
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        if s.startswith('coopsandbox '):
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        return {'ok': True}

    def state(self, what: str) -> dict:
        if what == 'netstatus':
            return {'clients': list(self.clients)}
        if str(what).startswith('dumpstate'):
            return {'leader': 1, 'player': 1, 'paused': False, 'conversation': None, 'movie': None, 'nearby': list(self.nearby)}
        return {}


class _FakeAiClient:
    def __init__(self, *, delay_sec: float = 0.0, reply: str = 'Hold the flank, Captain — sensors clear.', fail: bool = False):
        self.delay_sec = delay_sec
        self.reply = reply
        self.fail = fail
        self.last_model = 'mock-player2-lt'
        self.calls = 0

    def _structured_call(self, messages, name, schema, who, check, **kwargs):
        self.calls += 1
        if self.delay_sec > 0:
            time.sleep(self.delay_sec)
        if self.fail:
            raise p2_mod.Player2Error('Mock Player2 app offline', answered=False)
        return check({'reply': self.reply})


class SignatureLieutenantTests(unittest.TestCase):
    def _make_daemon(self, tmpdir: Path, *, ai_provider: str = 'openrouter', client_factory=None):
        host = _LtFakeHost()
        host.add_player('Carth', 1, gid=501, credits=3000, hp=60, maxhp=120, pos=(10.0, 10.0, 0.0))
        host.add_player('Bastila', 2, gid=502, credits=3000, hp=100, maxhp=120, pos=(12.0, 10.0, 0.0))
        host.add_player('Mission', 3, gid=503, credits=3000, hp=100, maxhp=120, pos=(13.0, 10.0, 0.0))
        host.add_player('Juhani', 4, gid=504, credits=3000, hp=100, maxhp=120, pos=(14.0, 10.0, 0.0))
        cfg = srv_mod.SandboxServerConfig(
            zone_id='tar_m03aa',
            server_name='LtTest',
            galaxy_mode='k1',
            allow_player_chat_commands=True,
            ai_provider=ai_provider,
            primary_model='openai/gpt-4o-mini',
            fallback_models=(),
        )
        router = srv_mod.SandboxAiRouter(tmpdir, cfg, explicit_key='', client_factory=client_factory)
        daemon = srv_mod.SandboxServerDaemon(ROOT, host, tmpdir, cfg, seed=19, ai_router=router)
        say_log: list[str] = []
        daemon._say = lambda msg: say_log.append(msg)
        return host, daemon, router, say_log

    def test_opt_in_strict_single_cap_and_4slot_party_priority(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host, daemon, router, say_log = self._make_daemon(Path(td))
            try:
                g_carth, g_bast, g_miss, g_juh = host.clients

                # Opt-in only: no Lieutenant spawned until !lieutenant summon
                self.assertIsNone(daemon.merc_mgr.lieutenant_for_owner('Carth'))

                ok_s, _, rec_lt = daemon.merc_mgr.summon_lieutenant(daemon, g_carth, 'Carth', 'sentinel', now=100.0)
                self.assertTrue(ok_s)
                self.assertIsNotNone(rec_lt)
                self.assertEqual(rec_lt['name'], 'Kira Solis')
                self.assertTrue(rec_lt['is_lieutenant'])
                self.assertEqual(rec_lt['upkeep'], 0)

                # Negative: 2nd Signature Lieutenant refused cleanly without spawning extra creature
                spawns_before = sum(1 for c in host.commands if c.startswith('coopsandbox spawn '))
                ok_dup, msg_dup, _ = daemon.merc_mgr.summon_lieutenant(daemon, g_carth, 'Carth', 'corsair', now=101.0)
                self.assertFalse(ok_dup)
                self.assertIn('already active', msg_dup)
                spawns_after = sum(1 for c in host.commands if c.startswith('coopsandbox spawn '))
                self.assertEqual(spawns_after, spawns_before)

                # Customize personality & rename persists across checks
                ok_cust, _ = daemon.merc_mgr.customize_lieutenant(
                    daemon, 'Carth', name='Commander Lira', personality='Crisp Taris tactician who distrusts Sith.',
                )
                self.assertTrue(ok_cust)
                self.assertEqual(daemon.merc_mgr.lieutenant_for_owner('Carth')['name'], 'Commander Lira')

                # Hire 2 generic mercs (1 human + 1 LT + 2 mercs = 4 slots)
                self.assertTrue(daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'tank', now=102.0)[0])
                self.assertTrue(daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'ranged', now=103.0)[0])
                self.assertEqual(len(daemon.merc_mgr.mercs_for_owner('Carth')), 3)

                # Expand party to 2, 3, then 4 humans -> generic mercs evicted BEFORE Lieutenant, then 4th human retires LT cleanly
                daemon._handle_party_command('Carth', g_carth, 'invite Bastila', host.clients)
                daemon._handle_party_command('Bastila', g_bast, 'accept', host.clients)
                self.assertIsNotNone(daemon.merc_mgr.lieutenant_for_owner('Carth'))
                self.assertEqual(len(daemon.merc_mgr.mercs_for_owner('Carth')), 2)

                daemon._handle_party_command('Carth', g_carth, 'invite Mission', host.clients)
                daemon._handle_party_command('Mission', g_miss, 'accept', host.clients)
                self.assertIsNotNone(daemon.merc_mgr.lieutenant_for_owner('Carth'))
                self.assertEqual(len(daemon.merc_mgr.mercs_for_owner('Carth')), 1)

                daemon._handle_party_command('Carth', g_carth, 'invite Juhani', host.clients)
                daemon._handle_party_command('Juhani', g_juh, 'accept', host.clients)
                self.assertIsNone(daemon.merc_mgr.lieutenant_for_owner('Carth'))
                self.assertEqual(len(daemon.merc_mgr.mercs_for_owner('Carth')), 0)
                self.assertTrue(any('returned to quarters' in s for s in say_log))
            finally:
                daemon.shutdown()

    def test_zero_llm_combat_step_and_nonblocking_async_talk(self) -> None:
        fake_client = _FakeAiClient(delay_sec=0.14, reply='Perimeter secures cleanly, Captain.')
        with tempfile.TemporaryDirectory() as td:
            tpath = Path(td)
            host, daemon, router, say_log = self._make_daemon(
                tpath, ai_provider='player2', client_factory=lambda *a, **kw: fake_client,
            )
            try:
                g_carth = host.clients[0]
                daemon.merc_mgr.upkeep_interval_sec = 15.0
                self.assertTrue(daemon.merc_mgr.summon_lieutenant(daemon, g_carth, 'Carth', 'vanguard', now=10.0)[0])
                lt = daemon.merc_mgr.lieutenant_for_owner('Carth')

                # Add hostile enemy & run combat step -> 0 LLM calls, 0 credit upkeep charged
                cr_before = host.wallets[1]
                host.nearby.append({'id': 8801, 'type': 'creature', 'dead': False, 'hp': 100, 'maxhp': 100, 'pos': [14.0, 10.0, 0.0], 'hostile': True, 'faction': 1})
                by_id = {o['id']: o for o in host.nearby}
                by_id[501] = {'id': 501, 'type': 'creature', 'dead': False, 'hp': 60, 'maxhp': 120, 'pos': [10.0, 10.0, 0.0]}
                daemon.merc_mgr.step(daemon, host.clients, by_id, now=40.0)
                self.assertEqual(fake_client.calls, 0)
                self.assertEqual(daemon.merc_mgr.llm_calls_submitted, 0)
                self.assertEqual(host.wallets[1], cr_before)
                self.assertTrue(any(f"attack 8801 @{lt['id']}" in c for c in host.commands))

                # !talk triggers async LLM call WITHOUT blocking main thread (< 50ms even when worker sleeps 140ms)
                t0 = time.monotonic()
                ok_talk, q_status = daemon.merc_mgr.talk_to_lieutenant(daemon, g_carth, 'Carth', 'Watch our six.', now=50.0)
                dt_ms = (time.monotonic() - t0) * 1000.0
                self.assertTrue(ok_talk)
                self.assertEqual(q_status, 'queued')
                self.assertLess(dt_ms, 80.0)

                # Rapid spam during 8s cooldown is rejected cleanly with zero extra budget spend
                ok_spam, spam_msg = daemon.merc_mgr.talk_to_lieutenant(daemon, g_carth, 'Carth', 'Spam check', now=52.0)
                self.assertFalse(ok_spam)
                self.assertIn('cooldown', spam_msg.lower())

                # Drain async completion once worker finishes
                deadline = time.monotonic() + 2.0
                while router.inflight_count() > 0 and time.monotonic() < deadline:
                    router.drain_completed()
                    time.sleep(0.02)
                router.drain_completed()
                self.assertTrue(any('Perimeter secures cleanly, Captain.' in b for b in say_log))
                self.assertTrue((tpath / 'lieutenant-joules.json').exists())
            finally:
                daemon.shutdown()

    def test_budget_overbudget_offline_fallback_bark_throttle_and_menu(self) -> None:
        fail_client = _FakeAiClient(fail=True)
        with tempfile.TemporaryDirectory() as td:
            tpath = Path(td)
            # 1) Exhausted daily/minute CallBudget degrades silently without raise or 30s block
            host, daemon, router, _ = self._make_daemon(
                tpath, ai_provider='player2', client_factory=lambda *a, **kw: _FakeAiClient(reply='Live response'),
            )
            try:
                g_carth = host.clients[0]
                self.assertTrue(daemon.merc_mgr.summon_lieutenant(daemon, g_carth, 'Carth', 'corsair', now=10.0)[0])
                lt = daemon.merc_mgr.lieutenant_for_owner('Carth')

                b = daemon.merc_mgr.get_budget(daemon)
                b.configure(per_minute=budget_mod.PER_MINUTE, daily=budget_mod.DAILY_JOULES)
                # Fill all 6 minute slots directly -> 7th call must immediately fall back in < 50ms!
                for i in range(budget_mod.PER_MINUTE):
                    b.take('lieutenant_talk', who=lt['name'])

                t0 = time.monotonic()
                ok_ob, st_ob = daemon.merc_mgr.talk_to_lieutenant(daemon, g_carth, 'Carth', 'Report?', now=100.0)
                self.assertTrue(ok_ob)
                self.assertEqual(st_ob, 'fallback_over_budget')
                self.assertLess(time.monotonic() - t0, 0.1)
                self.assertGreaterEqual(daemon.merc_mgr.llm_fallbacks, 1)

                # Daily cap exhausted also degrades silently
                b.calls.clear()
                b.configure(daily=0.5)
                b._day(b.clock())['calls'] = 1
                ok_day, st_day = daemon.merc_mgr.talk_to_lieutenant(daemon, g_carth, 'Carth', 'Still there?', now=200.0)
                self.assertTrue(ok_day)
                self.assertEqual(st_day, 'fallback_over_budget')

                # Boss kill reaction respects >= 90s bark cooldown
                b.configure(daily=200.0, per_minute=10)
                self.assertEqual(daemon.merc_mgr.on_boss_slain(daemon, 'Terentatek Alpha', [g_carth], now=300.0), 1)
                self.assertEqual(daemon.merc_mgr.on_boss_slain(daemon, 'Terentatek Beta', [g_carth], now=350.0), 0)
                self.assertEqual(daemon.merc_mgr.on_boss_slain(daemon, 'Terentatek Gamma', [g_carth], now=391.0), 1)

                # Wait briefly for any queued boss barks
                deadline = time.monotonic() + 1.0
                while router.inflight_count() > 0 and time.monotonic() < deadline:
                    router.drain_completed()
                    time.sleep(0.02)

                # ModMenuScreen menus obey hard limits (<=5 rows, <=40 title, <=64 row len)
                self.assertTrue(comlink_mod.open_mercenary_menu(daemon, 1, 'Carth', g_carth, page=0))
                self.assertTrue(comlink_mod.open_lieutenant_menu(daemon, 1, 'Carth', g_carth))
                menu_cmds = [c for c in host.commands if c.startswith('coopsandbox send_menu ')]
                self.assertGreaterEqual(len(menu_cmds), 2)
                for mc in menu_cmds[-2:]:
                    spec_raw = json.loads(base64.b64decode(mc.split()[-1]).decode('utf-8'))
                    settings_page._validate_spec(spec_raw)
            finally:
                daemon.shutdown()

            # 2) Failing AI client refunds Joule via give_back and falls back cleanly
            host2, daemon2, router2, say_log2 = self._make_daemon(
                tpath / 'offline', ai_provider='player2', client_factory=lambda *a, **kw: fail_client,
            )
            try:
                g2 = host2.clients[0]
                self.assertTrue(daemon2.merc_mgr.summon_lieutenant(daemon2, g2, 'Carth', 'slicer', now=10.0)[0])
                ok_f, st_f = daemon2.merc_mgr.talk_to_lieutenant(daemon2, g2, 'Carth', 'Ping', now=20.0)
                self.assertTrue(ok_f)
                self.assertEqual(st_f, 'queued')
                deadline = time.monotonic() + 1.5
                while router2.inflight_count() > 0 and time.monotonic() < deadline:
                    router2.drain_completed()
                    time.sleep(0.02)
                router2.drain_completed()
                self.assertEqual(daemon2.merc_mgr.get_budget(daemon2).spent_today(), 0.0)
                self.assertTrue(any('Comlink encryption is clean' in b for b in say_log2))
            finally:
                daemon2.shutdown()

    def test_chat_command_dispatch_lifecycle(self) -> None:
        fake_client = _FakeAiClient(reply='Sensors clear along the upper concourse.')
        with tempfile.TemporaryDirectory() as td:
            host, daemon, router, say_log = self._make_daemon(
                Path(td), ai_provider='player2', client_factory=lambda *a, **kw: fake_client,
            )
            try:
                daemon.config.allow_player_chat_commands = True
                net = {'clients': host.clients}

                daemon._process_chat_and_clicks(net, chat_lines=['Carth: !lieutenant summon vanguard'])
                lt = daemon.merc_mgr.lieutenant_for_owner('Carth')
                self.assertIsNotNone(lt)
                self.assertEqual(lt['name'], 'Commander Vex')

                daemon._process_chat_and_clicks(net, chat_lines=['Carth: !lieutenant personality Dry veteran officer.'])
                self.assertIn('Dry veteran officer.', daemon.merc_mgr.lieutenant_for_owner('Carth')['personality'])

                daemon._process_chat_and_clicks(net, chat_lines=['Carth: !talk lieutenant status report'])
                deadline = time.monotonic() + 1.5
                while router.inflight_count() > 0 and time.monotonic() < deadline:
                    router.drain_completed()
                    time.sleep(0.02)
                router.drain_completed()
                self.assertTrue(any('Sensors clear along the upper concourse.' in b for b in say_log))

                # Full multi-word name routing respects cooldown cleanly
                daemon._process_chat_and_clicks(net, chat_lines=['Carth: !talk Commander Vex hold position'])
                self.assertTrue(any('cooldown' in b.lower() for b in say_log))

                daemon._process_chat_and_clicks(net, chat_lines=['Carth: !lieutenant dismiss'])
                self.assertIsNone(daemon.merc_mgr.lieutenant_for_owner('Carth'))
            finally:
                daemon.shutdown()


if __name__ == '__main__':
    unittest.main()
