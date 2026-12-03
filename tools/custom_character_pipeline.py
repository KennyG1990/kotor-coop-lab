"""CLI pipeline to generate a custom 3D KotOR character/boss (`Archon Vaelor`) into an Override folder."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from kotor_player2 import custom_character as cc_mod  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description='Generate and compile a custom 3D KotOR character/boss asset.')
    ap.add_argument('--game-dir', type=Path, default=ROOT / 'test-install')
    ap.add_argument('--override-dir', type=Path, required=True)
    ap.add_argument('--work-dir', type=Path, default=None)
    ap.add_argument('--resref', default='n_rakatwarlord')
    ap.add_argument('--utc-resref', default='n_rakatboss')
    ap.add_argument('--label', default='Archon Vaelor')
    ap.add_argument('--meshy-prompt', default='')
    ap.add_argument('--confirm-spend', action='store_true')
    ap.add_argument('--json', action='store_true')
    ns = ap.parse_args(argv)

    work = ns.work_dir or (ns.override_dir.parent / 'custom_3d_work')
    work.mkdir(parents=True, exist_ok=True)
    glb_path = work / f'{ns.resref}.glb'
    png_path = work / f'{ns.resref}.png'

    if ns.meshy_prompt:
        cc_mod.fetch_meshy_character_glb(ns.meshy_prompt, work, confirm_spend=ns.confirm_spend)

    gen_info = cc_mod.generate_procedural_boss_glb(glb_path, png_path)
    ov_info = cc_mod.convert_glb_to_kotor_override(
        game_dir=ns.game_dir,
        override_dir=ns.override_dir,
        mesh_source=glb_path,
        diffuse_png=png_path,
        resref=ns.resref,
        utc_resref=ns.utc_resref,
        label=ns.label,
    )
    out = dict(ok=True, generated=gen_info, override=ov_info)
    if ns.json:
        print(json.dumps(out, indent=2))
    else:
        print(f"Compiled {ov_info['resref']} (row {ov_info['appearance_row']}) -> {ns.override_dir}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
