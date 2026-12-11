"""Unit & negative-path tests for `tools/mmo_zero_cheat_playtest.py` (`NoCheatClientProxy` & `walk_to`)."""
from __future__ import annotations

from pathlib import Path
import math
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.mmo_zero_cheat_playtest import CheatViolationError, NoCheatClientProxy  # noqa: E402


class _FakeChannel:
    def __init__(self, dumps=None):
        self.commands: list[str] = []
        self.queries: list[str] = []
        self._dumps = list(dumps or [{'leader': 1, 'party': [{'id': 1, 'pos': [0.0, 0.0, 0.0], 'actions': []}], 'nearby': []}])
        self._idx = 0

    def state(self, what=None):
        self.queries.append('' if what is None else str(what))
        cur = self._dumps[min(self._idx, len(self._dumps) - 1)]
        if what == 'dumpstate' and len(self._dumps) > 1 and self._idx + 1 < len(self._dumps):
            self._idx += 1
        return cur

    def cmd(self, line: str):
        self.commands.append(line)
        return {'ok': True, 'output': []}


class ZeroCheatPlaytestProxyTests(unittest.TestCase):
    def test_allowed_player_commands_pass_and_cheats_fail_loudly(self) -> None:
        ch = _FakeChannel([{
            'leader': 1,
            'party': [{'id': 1, 'pos': [10.0, 10.0, 0.0], 'actions': []}],
            'nearby': [
                {'id': 42, 'pos': [12.5, 10.0, 0.0], 'dist': 2.5},
                {'id': 99, 'pos': [25.0, 10.0, 0.0], 'dist': 15.0},
            ],
        }])
        proxy = NoCheatClientProxy(ch, max_interact_m=5.5)

        for ok_cmd in (
            'coopmove 12.0 10.0 1',
            'coopmove 12.0 10.0',
            'click 42 now',
            'guiclick BTN_GAMEPLAY',
            'closescreen',
            'key Space',
            'coopattack 42',
            'cooplevelupchoose soldier',
            'coopsay Hello there.',
            'modmenu state',
            'capture shot_01.tga',
            'quit',
        ):
            proxy.cmd(ok_cmd)
        self.assertEqual(len(proxy.command_log), 12)

        for bad_cmd in (
            'setvitals hp=10 @42',
            'kill 42',
            'warp tar_m03aa',
            'additem g_w_lghtsbr01',
            'givecredits 1000',
            'coopsandbox move 1 0 0 0',
            'coopsay !bank',
            'coopsay !_menu 0',
            'moveto 12.0 10.0 run=1',
            'moveto 1.0 2.0 @npc_tag',
            'coopmove 1.0 2.0 @npc_tag',
            'coopmove 1.0 2.0 run=1',
            'coopmove nan 2.0 1',
            'modmenu open',
            'capture ../escape.tga',
            'click 99 now',
            'click 777 now',
        ):
            with self.assertRaises(CheatViolationError, msg=bad_cmd):
                proxy.cmd(bad_cmd)

        with self.assertRaises(CheatViolationError):
            proxy.state('coopsandbox status')

    def test_walk_to_detects_arrival_and_stuck_without_teleporting(self) -> None:
        ch_ok = _FakeChannel([
            {'leader': 1, 'party': [{'id': 1, 'pos': [0.0, 0.0, 0.0], 'actions': []}], 'nearby': []},
            {'leader': 1, 'party': [{'id': 1, 'pos': [4.5, 0.0, 0.0], 'actions': []}], 'nearby': []},
            {'leader': 1, 'party': [{'id': 1, 'pos': [9.0, 0.0, 0.0], 'actions': []}], 'nearby': []},
        ])
        p_ok = NoCheatClientProxy(ch_ok)
        res_ok = p_ok.walk_to(None, (10.0, 0.0, 0.0), arrival_m=2.0, timeout_s=3.0, pump_fn=lambda _s: None)
        self.assertTrue(res_ok['reached'])
        self.assertFalse(res_ok['stuck'])
        self.assertLessEqual(res_ok['final_dist'], 2.0)
        self.assertTrue(p_ok.command_log and all(c.startswith('coopmove ') for c in p_ok.command_log))

        ch_far = _FakeChannel([
            {'leader': 1, 'party': [{'id': 1, 'pos': [0.0, 0.0, 0.0], 'actions': []}], 'nearby': []},
            {'leader': 1, 'party': [{'id': 1, 'pos': [38.0, 0.0, 0.0], 'actions': []}], 'nearby': []},
            {'leader': 1, 'party': [{'id': 1, 'pos': [99.5, 0.0, 0.0], 'actions': []}], 'nearby': []},
        ])
        p_far = NoCheatClientProxy(ch_far)
        res_far = p_far.walk_to(
            None, (100.0, 0.0, 0.0), arrival_m=2.0, timeout_s=3.0, max_step_m=40.0, pump_fn=lambda _s: None,
        )
        self.assertTrue(res_far['reached'])
        first_parts = p_far.command_log[0].split()
        self.assertEqual(first_parts[0], 'coopmove')
        self.assertLessEqual(math.hypot(float(first_parts[1]), float(first_parts[2])), 40.01)

        ch_stuck = _FakeChannel([
            {'leader': 1, 'party': [{'id': 1, 'pos': [0.0, 0.0, 0.0], 'actions': []}], 'nearby': []},
        ])
        p_stuck = NoCheatClientProxy(ch_stuck)
        res_stuck = p_stuck.walk_to(
            None, (20.0, 0.0, 0.0), arrival_m=2.0, timeout_s=2.0, stuck_window_s=0.1, pump_fn=lambda _s: None,
        )
        self.assertFalse(res_stuck['reached'])
        self.assertTrue(res_stuck['stuck'])
        self.assertGreater(res_stuck['final_dist'], 2.0)
        self.assertTrue(p_stuck.command_log and all(c.startswith('coopmove ') for c in p_stuck.command_log))
        self.assertTrue(all(not c.startswith(('coopsandbox', 'warp', 'setvitals')) for c in p_stuck.command_log))


if __name__ == '__main__':
    unittest.main()
