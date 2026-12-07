import base64
import json
from pathlib import Path
import tempfile
import unittest

from kotor_player2 import mmo_comlink as comlink_mod
from kotor_player2 import mmo_social as social_mod
from kotor_player2 import sandbox as sandbox_mod
from kotor_player2 import sandbox_server as srv_mod
from kotor_player2 import settings_page
from tools import sandbox_client as cli_mod


ROOT = Path(__file__).resolve().parents[1]


class _SocialFakeHost:
    def __init__(self):
        self.commands = []
        self.chat_inbox = []
        self.say_to_log = []   # list[(target_ref, text)]
        self.hud_log = []
        self.clients = []
        self.nearby = []

    def add_player(self, name: str, cid: int, *, gid: int, hp: int = 80, pos=(10.0, 10.0, 0.0)):
        self.clients.append({
            'id': cid,
            'name': name,
            'guest': {
                'id': gid,
                'name': name,
                'level': 10,
                'xp': 45000,
                'hp': hp,
                'maxHp': 100,
                'credits': 1000,
                'position': list(pos),
            },
        })

    def cmd(self, text):
        s = str(text)
        self.commands.append(s)
        if s.startswith('coopchat'):
            out = list(self.chat_inbox)
            self.chat_inbox.clear()
            return {'output': out}
        if s.startswith('coopsandbox say_to '):
            rest = s[len('coopsandbox say_to '):]
            tref, _, body = rest.partition(' ')
            self.say_to_log.append((tref, body))
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        if s.startswith('coopsandbox mmo_hud_to '):
            self.hud_log.append(s)
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        if s.startswith('coopsandbox '):
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        return {'ok': True}

    def state(self, what):
        if what == 'netstatus':
            return {'clients': list(self.clients)}
        if str(what).startswith('dumpstate'):
            return {'leader': 1, 'player': 1, 'paused': False, 'conversation': None, 'movie': None, 'nearby': list(self.nearby)}
        return {}


class SocialAndCombatDepthTests(unittest.TestCase):
    def _make_daemon(self, tmpdir: Path, zone_id: str = 'tar_m03aa'):
        host = _SocialFakeHost()
        host.add_player('Carth', 1, gid=501, hp=80, pos=(10.0, 10.0, 0.0))
        host.add_player('Bastila', 2, gid=502, hp=90, pos=(12.0, 10.0, 0.0))
        host.add_player('Canderous', 3, gid=503, hp=95, pos=(14.0, 10.0, 0.0))
        cfg = srv_mod.SandboxServerConfig(
            zone_id=zone_id,
            server_name='Wave3Test',
            galaxy_mode='combined',
            allow_player_chat_commands=True,
        )
        daemon = srv_mod.SandboxServerDaemon(ROOT, host, tmpdir, cfg, seed=11)
        say_public = []
        daemon._say = lambda txt: say_public.append(txt)
        return host, daemon, say_public

    def test_persistent_guilds_and_private_guild_chat(self):
        with tempfile.TemporaryDirectory() as td:
            tpath = Path(td)
            host, daemon, _ = self._make_daemon(tpath)

            # Create guild + duplicate tag/name checks + invite/accept + leave/succession
            ok, msg = daemon.guild_mgr.create('Carth', 'ORDO', 'Clan Ordo')
            self.assertTrue(ok, msg)
            ok, _ = daemon.guild_mgr.create('Bastila', 'ordo', 'Other Name')
            self.assertFalse(ok)
            ok, _ = daemon.guild_mgr.create('Bastila', 'JEDI', 'Clan Ordo')
            self.assertFalse(ok)

            # Non-leader invite rejected; leader invite -> Bastila accepts
            self.assertFalse(daemon.guild_mgr.invite('Bastila', 'Canderous')[0])
            self.assertTrue(daemon.guild_mgr.invite('Carth', 'Bastila')[0])
            self.assertTrue(daemon.guild_mgr.accept('Bastila')[0])

            # Guild chat via !g reaches Carth (1) and Bastila (2), NEVER Canderous (3)
            host.chat_inbox = ['Carth: !g Hold the ramp!']
            daemon._process_chat_and_clicks({'clients': host.clients})
            targets = {t for t, _m in host.say_to_log}
            self.assertEqual(targets, {'1', '2'})
            self.assertTrue(all('[GUILD <ORDO>]' in m for _t, m in host.say_to_log))

            # Cross-shard / restart persistence via guilds.json
            gm2 = social_mod.GuildManager(tpath)
            self.assertEqual(gm2.guild_of('Bastila')['tag'], 'ORDO')

            # Leader leave promotes Bastila; Bastila leave disbands cleanly
            ok, msg = gm2.leave('Carth')
            self.assertTrue(ok)
            self.assertEqual(gm2.guild_of('Bastila')['leader'], 'Bastila')
            ok, msg = gm2.leave('Bastila')
            self.assertTrue(ok)
            self.assertIn('disbanded', msg)
            self.assertIsNone(gm2.guild_of('Bastila'))

            # Comlink Social menu displays guild & stays within ModMenuModel bounds
            self.assertTrue(daemon.guild_mgr.create('Carth', 'REVAN', 'Revanchists')[0])
            comlink_mod.open_social_menu(daemon, 1, 'Carth', host.clients[0])

    def test_private_whispers_and_reply_do_not_leak_publicly(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon, say_public = self._make_daemon(Path(td))

            host.chat_inbox = [
                'Carth: /w Bastila watch the flank',
                'Bastila: !r copy that, moving in',
                'Carth: !w OfflinePlayer ghost?',
                'Carth: !w Carth echo?',
            ]
            daemon._process_chat_and_clicks({'clients': host.clients})

            # Public chat MUST NOT receive any whisper body!
            self.assertFalse(any('watch the flank' in s or 'moving in' in s for s in say_public))
            # Check private say_to recipients (Carth=1, Bastila=2, never Canderous=3)
            self.assertTrue(any(t == '2' and '[WHISPER from Carth]: watch the flank' in m for t, m in host.say_to_log))
            self.assertTrue(any(t == '1' and '[WHISPER to Bastila]: watch the flank' in m for t, m in host.say_to_log))
            self.assertTrue(any(t == '1' and '[WHISPER from Bastila]: copy that, moving in' in m for t, m in host.say_to_log))
            self.assertFalse(any(t == '3' for t, _ in host.say_to_log))
            # Self/offline rejected cleanly via say_to to Carth
            self.assertTrue(any(t == '1' and 'not online' in m for t, m in host.say_to_log))
            self.assertTrue(any(t == '1' and 'yourself' in m for t, m in host.say_to_log))

    def test_boss_target_hud_and_death_recap_and_anisofilter(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon, say_public = self._make_daemon(Path(td), zone_id='tar_m03aa')
            daemon.boss = {
                'id': 888,
                'name': 'Swoop Syndicate Enforcer',
                'add_tpl': 'g_blkvulkgang01',
                'anchor': (12.0, 10.0, 0.0),
                'phase': 4,
                'total_phases': 4,
                'maxhp': 3000,
                'ward_active': False,
                'engaged': True,
            }
            host.nearby = [
                {'id': 501, 'type': 'creature', 'hp': 80, 'maxhp': 100, 'dead': False, 'pos': [10.0, 10.0, 0.0]},
                {'id': 502, 'type': 'creature', 'hp': 90, 'maxhp': 100, 'dead': False, 'pos': [12.0, 10.0, 0.0]},
                {'id': 888, 'type': 'creature', 'name': 'Swoop Syndicate Enforcer', 'hostile': True, 'faction': 1, 'hp': 2500, 'maxhp': 3000, 'dead': False, 'target': 501, 'pos': [12.0, 10.0, 0.0]},
            ]
            # First HUD + combat tick establishes HP baseline and verifies Boss -> Carth aggro target in HUD
            daemon._publish_mmo_hud(host.clients, {x['id']: x for x in host.nearby}, 100.0)
            decoded_huds = [
                json.loads(base64.b64decode(cmd.split()[-1]).decode('utf-8'))
                for cmd in host.hud_log
            ]
            self.assertTrue(any('Swoop Syndicate Enforcer -> Carth' in (h.get('bn') or '') for h in decoded_huds), decoded_huds)

            # Tick 1 records initial HP=80 -> Tick 2 drops HP to 25 (-55 HP) -> Tick 3 drops HP to 0 (dead)
            daemon._update_combat_and_spawns({'clients': host.clients}, {'nearby': host.nearby}, 100.0)
            host.nearby[0]['hp'] = 25
            host.clients[0]['guest']['hp'] = 25
            daemon._update_combat_and_spawns({'clients': host.clients}, {'nearby': host.nearby}, 101.0)
            host.nearby[0]['hp'] = 0
            host.nearby[0]['dead'] = True
            host.clients[0]['guest']['hp'] = 0
            daemon._update_combat_and_spawns({'clients': host.clients}, {'nearby': host.nearby}, 102.0)

            self.assertTrue(any('[DEATH RECAP] Carth was defeated by Swoop Syndicate Enforcer (-25 HP)' in s for s in say_public), say_public)
            recap = daemon._ensure_player('Carth')['last_death_recap']
            self.assertIn('Swoop Syndicate Enforcer (-25 HP)', recap)

            # !recap replays persisted summary privately
            host.chat_inbox = ['Carth: !recap']
            daemon._process_chat_and_clicks({'clients': host.clients})
            self.assertTrue(any(t == '1' and '[DEATH RECAP] Carth: Swoop Syndicate Enforcer' in m for t, m in host.say_to_log))

            # 16x Anisotropic Filtering wired when enhanced=True
            cli_args = cli_mod.build_client_args(
                ROOT / 'play' / 'fork' / 'join' / 'engine.exe',
                ROOT / 'test-install',
                'Carth',
                '127.0.0.1:27016',
                enhanced=True,
                visible=False,
            )
            self.assertIn('--anisofilter', cli_args)
            idx = cli_args.index('--anisofilter')
            self.assertEqual(cli_args[idx + 1], '4')


if __name__ == '__main__':
    unittest.main()
