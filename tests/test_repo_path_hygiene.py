"""Permanent hygiene checks forbidding machine/user-home paths in runtime & tool code."""
from __future__ import annotations

import ast
import importlib
import os
from pathlib import Path
import re
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_FORBIDDEN_PATH_RE = re.compile(
    r"(?i)(?:[a-z]:[\\/]users[\\/]|dev_env[\\/]|\.gemini[\\/]antigravity[\\/]brain|[a-z]:[\\/]games[\\/])"
)

_MODIFIED_MMO_TOOLS = (
    'tools/mmo_all_39_zones_sweep.py',
    'tools/mmo_all_starting_landing_zones_sweep.py',
    'tools/mmo_crafting_live_probe.py',
    'tools/mmo_endgame_raids_live_check.py',
    'tools/mmo_full_qa_harness.py',
    'tools/mmo_fullscale_load_benchmark.py',
    'tools/mmo_prealpha_wave_e2e_harness.py',
    'tools/mmo_progression_live_probe.py',
    'tools/mmo_raid_ai_harness.py',
    'tools/mmo_revan_dual_summon_harness.py',
    'tools/mmo_telegraph_nopause_nostory_harness.py',
    'tools/mmo_v070_economy_live_check.py',
    'tools/mmo_v070_wave3_social_combat_live_check.py',
    'tools/mmo_vendor_live_probe.py',
)


class RepoPathHygieneTests(unittest.TestCase):
    def test_no_machine_or_user_home_paths_in_runtime_or_tools(self) -> None:
        hits: list[str] = []
        for folder in ('kotor_player2', 'tools'):
            for py_path in sorted((ROOT / folder).rglob('*.py')):
                text = py_path.read_text(encoding='utf-8', errors='ignore')
                for lineno, line in enumerate(text.splitlines(), 1):
                    if _FORBIDDEN_PATH_RE.search(line):
                        rel = py_path.relative_to(ROOT).as_posix()
                        hits.append(f'{rel}:{lineno}: {line.strip()}')
        self.assertEqual(hits, [], 'Found hardcoded machine/user paths:\n' + '\n'.join(hits))

    def test_modified_mmo_tools_parse_and_default_artifacts_under_repo_local(self) -> None:
        for rel in _MODIFIED_MMO_TOOLS:
            src = (ROOT / rel).read_text(encoding='utf-8')
            ast.parse(src, filename=rel)

        clean_env = {k: v for k, v in os.environ.items() if k != 'KOTOR_ARTIFACT_DIR'}
        with mock.patch.dict(os.environ, clean_env, clear=True):
            mod = importlib.import_module('tools.mmo_endgame_raids_live_check')
            mod = importlib.reload(mod)
            expected_prefix = (ROOT / 'local' / 'runs').resolve()
            self.assertEqual(mod.ARTIFACT_DIR.resolve().parent, expected_prefix)

        custom_dir = ROOT / 'local' / 'runs' / 'custom_override_check'
        with mock.patch.dict(os.environ, {'KOTOR_ARTIFACT_DIR': str(custom_dir)}, clear=False):
            mod = importlib.reload(mod)
            self.assertEqual(mod.ARTIFACT_DIR, custom_dir)


if __name__ == '__main__':
    unittest.main()
