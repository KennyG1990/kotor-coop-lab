"""Unit and contract tests for CHAOS-1 Phase A soak planner, RSS thresholds, contact sheet, and cleanup."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import chaos_soak_probe as chaos  # noqa: E402


class ChaosSoakProbeTests(unittest.TestCase):
    def test_chaos_schedule_determinism_and_excludes_retired_features(self):
        p1 = chaos.plan_chaos_schedule(20261210, 8)
        p2 = chaos.plan_chaos_schedule(20261210, 8)
        self.assertEqual(p1, p2)
        self.assertEqual(p1['client_count'], 8)
        blob = json.dumps(p1).lower()
        self.assertIn('swoop_mount', p1['excluded_features'])
        self.assertNotIn('toggle_mount_action', blob)
        self.assertEqual(p1['form_id'], 264)

    def test_evaluate_rss_plateau_accepts_flat_and_rejects_leak(self):
        healthy = [
            {'gw_rss_mb': 320.0},
            {'gw_rss_mb': 340.0},
            {'gw_rss_mb': 345.0},
            {'gw_rss_mb': 352.0},
            {'gw_rss_mb': 356.0},
            {'gw_rss_mb': 358.0},
        ]
        res_ok = chaos.evaluate_rss_plateau(healthy)
        self.assertTrue(res_ok['ok'])
        self.assertLess(res_ok['growth_pct'], 15.0)

        leaking = [
            {'gw_rss_mb': 320.0},
            {'gw_rss_mb': 330.0},
            {'gw_rss_mb': 335.0},
            {'gw_rss_mb': 410.0},
            {'gw_rss_mb': 460.0},
        ]
        res_bad = chaos.evaluate_rss_plateau(leaking)
        self.assertFalse(res_bad['ok'])
        self.assertGreaterEqual(res_bad['growth_pct'], 15.0)

    def test_sanitize_chaos_report_and_contact_sheet_stitch(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            frames = []
            for idx in range(4):
                fp = tdir / f'f{idx}.png'
                Image.new('RGB', (160, 90), (40 + idx * 40, 60, 120)).save(fp)
                frames.append((f'Frame {idx + 1}', fp))
            sheet_path = tdir / 'sheet.png'
            meta = chaos.build_contact_sheet(frames, sheet_path)
            self.assertTrue(sheet_path.is_file())
            self.assertEqual(meta['frame_count'], 4)
            self.assertEqual(meta['width'], 1280)
            self.assertEqual(meta['height'], 776)

        dirty = {
            'msg': r'C:\Users\AliceUser\secret\token.json failed',
            'nested': [r'G:\DEV_ENV\projects\foo'],
        }
        cleaned = chaos.sanitize_chaos_report(dirty)
        self.assertNotIn('AliceUser', json.dumps(cleaned))

    def test_mid_soak_abort_marks_failed_and_writes_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_json = Path(tmp) / 'chaos_fail.json'
            with mock.patch.object(chaos.eng_mod, 'engine_set', side_effect=RuntimeError('injected soak failure')), \
                 mock.patch.object(chaos.scale32, '_engine_pids', return_value=([], 0)):
                res = chaos.run_chaos_soak(target_clients=4, out_json=out_json)
            self.assertEqual(res['status'], 'FAILED')
            self.assertEqual(res['orphan_engine_count'], 0)
            self.assertTrue(any('injected soak failure' in e for e in res['errors']))
            self.assertTrue(out_json.is_file())


if __name__ == '__main__':
    unittest.main()
