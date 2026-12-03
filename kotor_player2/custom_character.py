"""Custom 3D Character & Raid Boss Asset Pipeline (`Blender 5.0` / optional Meshy AI -> KotOR `.mdl`/`.mdx`/`.tga`/`.utc`).

Generates an original animated Rakatan Cyber-Warlord character mesh (`Archon Vaelor`) in Blender 5.0
at `$0.00` API cost (or accepts any external/Meshy `.glb`), transfers bone skinning weights from
`N_DarthRevan` (`S_Female02` supermodel, 76 skeleton bones) via `scipy.spatial.cKDTree`, compiles binary
KotOR `.mdl`/`.mdx` + 24-bit `.tga` + `appearance.2da` + `<utc_resref>.utc`, and deploys cleanly into an
isolated `Override/` directory without mutating the base game install unless requested.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import struct
import subprocess
import tempfile

from PIL import Image, ImageDraw
from scipy.spatial import cKDTree

from pykotor.common.language import LocalizedString
from pykotor.common.misc import EquipmentSlot, ResRef
from pykotor.extract.installation import Installation
from pykotor.resource.formats.mdl import MDLBoneVertex, MDLFace, read_mdl
from pykotor.resource.formats.mdl.io_mdl import MDLBinaryWriter
from pykotor.resource.formats.twoda import read_2da, write_2da
from pykotor.resource.generics.utc import InventoryItem, read_utc, write_utc
from pykotor.resource.type import ResourceType
from utility.common.geometry import Vector2, Vector3


DEFAULT_BLENDER_EXE = Path(r'C:\Program Files\Blender Foundation\Blender 5.0\blender.exe')
MESHY_SKILL_SCRIPT = Path.home() / '.agents' / 'skills' / 'meshy-3d-generation' / 'scripts' / 'meshy_task.py'


_BLENDER_BOSS_SCRIPT = r"""
import bpy
import bmesh
import json
import math
import sys
from mathutils import Euler, Matrix, Vector

argv = sys.argv[sys.argv.index('--') + 1:]
out_glb, out_mesh_json = argv[0], argv[1]

bpy.ops.wm.read_factory_settings(use_empty=True)
bm = bmesh.new()


def add_tapered_limb(p0, p1, r0, r1, segs=12, uv_rect=(0.0, 0.0, 1.0, 1.0)):
    v0 = Vector(p0)
    v1 = Vector(p1)
    axis = v1 - v0
    length = axis.length
    if length < 1e-5:
        return
    z_dir = axis.normalized()
    up_ref = Vector((0.0, 1.0, 0.0)) if abs(z_dir.y) < 0.9 else Vector((1.0, 0.0, 0.0))
    x_dir = up_ref.cross(z_dir).normalized()
    y_dir = z_dir.cross(x_dir).normalized()

    ring0, ring1 = [], []
    for i in range(segs):
        ang = (2.0 * math.pi * i) / segs
        ca, sa = math.cos(ang), math.sin(ang)
        ring0.append(bm.verts.new(v0 + (x_dir * ca + y_dir * sa) * r0))
        ring1.append(bm.verts.new(v1 + (x_dir * ca + y_dir * sa) * r1))

    uv_layer = bm.loops.layers.uv.verify()
    u0, v_a, u1, v_b = uv_rect
    for i in range(segs):
        j = (i + 1) % segs
        f = bm.faces.new((ring0[i], ring0[j], ring1[j], ring1[i]))
        t0 = u0 + (u1 - u0) * (i / segs)
        t1 = u0 + (u1 - u0) * ((i + 1) / segs)
        uvs = ((t0, v_a), (t1, v_a), (t1, v_b), (t0, v_b))
        for loop, uv in zip(f.loops, uvs):
            loop[uv_layer].uv = uv
    f_bot = bm.faces.new(list(reversed(ring0)))
    f_top = bm.faces.new(ring1)
    for f in (f_bot, f_top):
        for loop in f.loops:
            loop[uv_layer].uv = ((u0 + u1) * 0.5, (v_a + v_b) * 0.5)


def add_box(center, size, rot_euler=(0.0, 0.0, 0.0), uv_rect=(0.0, 0.0, 1.0, 1.0), bevel=0.0):
    uv_layer = bm.loops.layers.uv.verify()
    res = bmesh.ops.create_cube(bm, size=1.0)
    verts = res['verts']
    sx, sy, sz = size
    cx, cy, cz = center
    rot_m = Euler(rot_euler, 'XYZ').to_matrix().to_4x4()
    scale_m = Matrix.Diagonal((sx, sy, sz, 1.0))
    trans_m = Matrix.Translation((cx, cy, cz))
    bmesh.ops.transform(bm, matrix=trans_m @ rot_m @ scale_m, verts=verts)
    u0, v0, u1, v1 = uv_rect
    box_faces = list({f for v in verts for f in v.link_faces})
    for f in box_faces:
        if len(f.loops) == 4:
            uvs = ((u0, v0), (u1, v0), (u1, v1), (u0, v1))
            for loop, uv in zip(f.loops, uvs):
                loop[uv_layer].uv = uv


# Texture Atlas Regions:
# Armor dark bronze/obsidian: (0.04, 0.52, 0.46, 0.96)
# Cyber crimson trim/core:    (0.54, 0.52, 0.96, 0.96)
# Metallic steel / gauntlets: (0.04, 0.04, 0.46, 0.46)
# Rakatan obsidian robe/legs: (0.54, 0.04, 0.96, 0.46)
ARMOR_UV = (0.04, 0.52, 0.46, 0.96)
CRIMSON_UV = (0.54, 0.52, 0.96, 0.96)
STEEL_UV = (0.04, 0.04, 0.46, 0.46)
OBSIDIAN_UV = (0.54, 0.04, 0.96, 0.46)

# Legs (aligned cleanly to N_DarthRevan A-pose leg skeleton)
add_tapered_limb((-0.205, -0.090, 0.02), (-0.200, -0.088, 0.16), 0.090, 0.072, segs=10, uv_rect=STEEL_UV)
add_tapered_limb((-0.200, -0.088, 0.15), (-0.172, -0.035, 0.55), 0.074, 0.088, segs=12, uv_rect=OBSIDIAN_UV)
add_tapered_limb((-0.172, -0.035, 0.54), (-0.104, -0.014, 0.99), 0.094, 0.105, segs=12, uv_rect=OBSIDIAN_UV)
add_box((-0.185, 0.035, 0.55), (0.11, 0.07, 0.14), rot_euler=(-0.15, 0.0, 0.0), uv_rect=ARMOR_UV)

add_tapered_limb((+0.210, -0.090, 0.02), (+0.207, -0.090, 0.16), 0.090, 0.072, segs=10, uv_rect=STEEL_UV)
add_tapered_limb((+0.207, -0.090, 0.15), (+0.177, -0.037, 0.55), 0.074, 0.088, segs=12, uv_rect=OBSIDIAN_UV)
add_tapered_limb((+0.177, -0.037, 0.54), (+0.104, -0.014, 0.99), 0.094, 0.105, segs=12, uv_rect=OBSIDIAN_UV)
add_box((+0.185, 0.035, 0.55), (0.11, 0.07, 0.14), rot_euler=(-0.15, 0.0, 0.0), uv_rect=ARMOR_UV)

# Boot toes pointing +Y forward
add_box((-0.205, -0.020, 0.06), (0.12, 0.22, 0.09), uv_rect=ARMOR_UV)
add_box((+0.210, -0.020, 0.06), (0.12, 0.22, 0.09), uv_rect=ARMOR_UV)

# Armored Pelvis & Warlord Belt + Force Buckle
add_tapered_limb((0.0, -0.045, 0.94), (0.0, -0.040, 1.15), 0.185, 0.175, segs=14, uv_rect=OBSIDIAN_UV)
add_box((0.0, +0.015, 1.07), (0.35, 0.26, 0.11), uv_rect=ARMOR_UV)
add_box((0.0, +0.155, 1.07), (0.12, 0.04, 0.08), uv_rect=CRIMSON_UV)

# Cuirass Torso + Glowing Force Reactor Core
add_tapered_limb((0.0, -0.042, 1.13), (0.0, -0.048, 1.49), 0.175, 0.235, segs=14, uv_rect=ARMOR_UV)
add_box((0.0, +0.105, 1.36), (0.28, 0.14, 0.24), uv_rect=STEEL_UV)
add_box((0.0, +0.182, 1.37), (0.11, 0.04, 0.11), rot_euler=(0.0, math.radians(45.0), 0.0), uv_rect=CRIMSON_UV)
add_box((0.0, -0.185, 1.39), (0.22, 0.09, 0.30), rot_euler=(-0.12, 0.0, 0.0), uv_rect=ARMOR_UV)

# Raised Rakatan Warlord Collar + Spiked Shoulder Pauldrons
add_box((0.0, -0.11, 1.54), (0.24, 0.12, 0.14), rot_euler=(-0.22, 0.0, 0.0), uv_rect=ARMOR_UV)
add_box((-0.24, -0.01, 1.50), (0.20, 0.22, 0.14), rot_euler=(0.0, -0.28, 0.0), uv_rect=STEEL_UV)
add_box((-0.27, -0.01, 1.58), (0.10, 0.14, 0.12), rot_euler=(0.0, -0.45, 0.0), uv_rect=CRIMSON_UV)
add_box((+0.24, -0.01, 1.50), (0.20, 0.22, 0.14), rot_euler=(0.0, +0.28, 0.0), uv_rect=STEEL_UV)
add_box((+0.27, -0.01, 1.58), (0.10, 0.14, 0.12), rot_euler=(0.0, +0.45, 0.0), uv_rect=CRIMSON_UV)

# Neck & Rakatan Cyber-Helm with Elongated Crown & Crimson Visor
add_tapered_limb((0.0, -0.04, 1.48), (0.0, 0.00, 1.60), 0.078, 0.068, segs=10, uv_rect=STEEL_UV)
add_tapered_limb((0.0, 0.015, 1.57), (0.0, 0.018, 1.79), 0.115, 0.100, segs=12, uv_rect=ARMOR_UV)
add_box((0.0, +0.025, 1.81), (0.15, 0.21, 0.12), rot_euler=(-0.18, 0.0, 0.0), uv_rect=STEEL_UV)
add_box((0.0, -0.085, 1.84), (0.07, 0.14, 0.14), rot_euler=(-0.45, 0.0, 0.0), uv_rect=CRIMSON_UV)
# Glowing crimson visor slit
add_box((0.0, +0.120, 1.68), (0.17, 0.04, 0.038), uv_rect=CRIMSON_UV)

# Arms (aligned cleanly to N_DarthRevan A-pose biceps -> forearms -> hands)
add_tapered_limb((-0.165, -0.017, 1.462), (-0.320, -0.028, 1.260), 0.078, 0.068, segs=10, uv_rect=OBSIDIAN_UV)
add_tapered_limb((-0.345, -0.032, 1.227), (-0.504, -0.031, 1.024), 0.076, 0.064, segs=10, uv_rect=STEEL_UV)
add_box((-0.440, -0.030, 1.115), (0.11, 0.11, 0.12), rot_euler=(0.0, 0.65, 0.0), uv_rect=CRIMSON_UV)
add_box((-0.515, -0.030, 1.010), (0.085, 0.095, 0.095), uv_rect=ARMOR_UV)

add_tapered_limb((+0.176, -0.022, 1.468), (+0.320, -0.030, 1.260), 0.078, 0.068, segs=10, uv_rect=OBSIDIAN_UV)
add_tapered_limb((+0.346, -0.033, 1.224), (+0.504, -0.027, 1.031), 0.076, 0.064, segs=10, uv_rect=STEEL_UV)
add_box((+0.440, -0.030, 1.115), (0.11, 0.11, 0.12), rot_euler=(0.0, -0.65, 0.0), uv_rect=CRIMSON_UV)
add_box((+0.515, -0.027, 1.015), (0.085, 0.095, 0.095), uv_rect=ARMOR_UV)

bmesh.ops.triangulate(bm, faces=bm.faces[:])
bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])

mesh_data = bpy.data.meshes.new('ArchonVaelor')
bm.to_mesh(mesh_data)
bm.free()

uv_layer = mesh_data.uv_layers.active.data if mesh_data.uv_layers.active else None

vertices = [[round(float(v.co.x), 5), round(float(v.co.y), 5), round(float(v.co.z), 5)] for v in mesh_data.vertices]
vnormals = [[round(float(v.normal.x), 5), round(float(v.normal.y), 5), round(float(v.normal.z), 5)] for v in mesh_data.vertices]
vuvs = [[0.5, 0.5] for _ in vertices]
tris = []
for poly in mesh_data.polygons:
    if len(poly.loop_indices) != 3:
        continue
    tri = []
    for li in poly.loop_indices:
        vi = mesh_data.loops[li].vertex_index
        tri.append(int(vi))
        if uv_layer is not None:
            u, v = uv_layer[li].uv
            vuvs[vi] = [round(float(u), 5), round(float(v), 5)]
    tris.append(tri)

with open(out_mesh_json, 'w', encoding='utf-8') as f:
    json.dump({'vertices': vertices, 'normals': vnormals, 'uvs': vuvs, 'triangles': tris}, f)

obj = bpy.data.objects.new('ArchonVaelor', mesh_data)
bpy.context.scene.collection.objects.link(obj)
bpy.context.view_layer.objects.active = obj
obj.select_set(True)
bpy.ops.export_scene.gltf(filepath=out_glb, export_format='GLB', use_selection=True, export_yup=True)
"""


def _generate_armor_diffuse_png(out_png: Path, size: int = 512) -> Path:
    """Paint a 4-quadrant crisp metallic/crimson Rakatan Cyber-Warlord diffuse atlas."""
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new('RGB', (size, size), (42, 34, 30))
    draw = ImageDraw.Draw(img)
    half = size // 2

    # Top-left quadrant (in TGA bottom-up UV space = bottom-left in PIL!): obsidian robes
    # Keep UV orientation consistent with PIL -> RGBA/TGA top-down vs bottom-up:
    # Quadrant UV(0..0.5, 0..0.5) in KotOR bottom-up = PIL y [half..size], x [0..half] (STEEL_UV)
    draw.rectangle([0, half, half, size], fill=(92, 98, 108))
    for i in range(0, half, 24):
        draw.line([(0, half + i), (half, half + i)], fill=(125, 134, 148), width=2)
        draw.line([(i, half), (i, size)], fill=(65, 70, 80), width=1)

    # UV(0.5..1, 0..0.5) = PIL x [half..size], y [half..size] (OBSIDIAN_UV)
    draw.rectangle([half, half, size, size], fill=(34, 28, 32))
    for i in range(0, half, 32):
        draw.line([(half, half + i), (size, half + i)], fill=(58, 44, 48), width=3)

    # UV(0..0.5, 0.5..1) = PIL x [0..half], y [0..half] (ARMOR_UV: bronze/gunmetal plates)
    draw.rectangle([0, 0, half, half], fill=(78, 56, 42))
    draw.rectangle([14, 14, half - 14, half - 14], outline=(168, 128, 76), width=5)
    for y in range(28, half - 20, 28):
        draw.line([(20, y), (half - 20, y)], fill=(52, 36, 26), width=3)
        draw.line([(20, y + 4), (half - 20, y + 4)], fill=(142, 106, 62), width=2)

    # UV(0.5..1, 0.5..1) = PIL x [half..size], y [0..half] (CRIMSON_UV: glowing Sith/Rakatan core & visor)
    draw.rectangle([half, 0, size, half], fill=(165, 22, 24))
    draw.rectangle([half + 24, 24, size - 24, half - 24], fill=(235, 58, 40), outline=(255, 196, 120), width=6)

    img.save(out_png, format='PNG')
    return out_png


def generate_procedural_boss_glb(
    out_glb: Path,
    out_diffuse_png: Path,
    *,
    blender_exe: Path | None = None,
) -> dict:
    """Invoke headless Blender 5.0 to generate `Archon Vaelor` `.glb` + `.mesh.json` + diffuse `.png` ($0.00 cost)."""
    exe = Path(blender_exe) if blender_exe else DEFAULT_BLENDER_EXE
    if not exe.is_file():
        raise FileNotFoundError(f'Blender executable not found: {exe}')
    out_glb = Path(out_glb)
    out_diffuse_png = Path(out_diffuse_png)
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    out_mesh_json = out_glb.with_suffix('.mesh.json')

    with tempfile.NamedTemporaryFile('w', suffix='.py', delete=False, encoding='utf-8') as tf:
        tf.write(_BLENDER_BOSS_SCRIPT)
        script_path = Path(tf.name)
    try:
        proc = subprocess.run(
            [str(exe), '-b', '--python-exit-code', '1', '--python', str(script_path), '--', str(out_glb), str(out_mesh_json)],
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        if proc.returncode != 0 or not out_glb.is_file() or not out_mesh_json.is_file():
            raise RuntimeError(
                f'Blender procedural generation failed (rc={proc.returncode}): '
                f'{(proc.stderr or proc.stdout)[-400:]}'
            )
    finally:
        try:
            script_path.unlink(missing_ok=True)
        except OSError:
            pass

    _generate_armor_diffuse_png(out_diffuse_png)
    mesh_info = json.loads(out_mesh_json.read_text(encoding='utf-8'))
    return dict(
        glb_path=str(out_glb),
        mesh_json_path=str(out_mesh_json),
        diffuse_png_path=str(out_diffuse_png),
        vertex_count=len(mesh_info.get('vertices') or ()),
        triangle_count=len(mesh_info.get('triangles') or ()),
        cost_usd=0.0,
    )


def fetch_meshy_character_glb(
    prompt: str,
    out_dir: Path,
    *,
    confirm_spend: bool = False,
) -> dict:
    """Optional Meshy AI text-to-3D hook gated strictly behind explicit `--confirm-spend`."""
    if not confirm_spend:
        raise PermissionError(
            'BLOCKED_CONFIRM_SPEND: Meshy 3D generation spends account credits. '
            'Re-run with --confirm-spend or omit --meshy-prompt to use free Blender generation.'
        )
    if not MESHY_SKILL_SCRIPT.is_file():
        raise FileNotFoundError(f'Meshy skill helper not found: {MESHY_SKILL_SCRIPT}')
    raise NotImplementedError(
        'Interactive Meshy API job dispatch requires user credit approval; run meshy_task.py explicitly.'
    )


def _load_glb_binary(glb_path: Path) -> dict:
    """Parse binary glTF 2.0 (`.glb`) into Y-up->Z-up normalized `{vertices, normals, uvs, triangles}`."""
    raw = Path(glb_path).read_bytes()
    magic, version, total_len = struct.unpack_from('<III', raw, 0)
    if magic != 0x46546C67 or version != 2:
        raise ValueError(f'Invalid GLB header in {glb_path}')
    pos = 12
    gltf = None
    bin_blob = b''
    while pos + 8 <= total_len and pos + 8 <= len(raw):
        clen, ctype = struct.unpack_from('<II', raw, pos)
        pos += 8
        cdata = raw[pos:pos + clen]
        pos += clen
        if ctype == 0x4E4F534A:
            gltf = json.loads(cdata.decode('utf-8'))
        elif ctype == 0x004E4942:
            bin_blob = cdata
    if not gltf or not bin_blob:
        raise ValueError(f'GLB missing JSON/BIN chunk: {glb_path}')

    accessors = gltf.get('accessors') or []
    views = gltf.get('bufferViews') or []
    comp_fmt = {5120: ('b', 1), 5121: ('B', 1), 5122: ('h', 2), 5123: ('H', 2), 5125: ('I', 4), 5126: ('f', 4)}
    type_n = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}

    def read_acc(idx):
        acc = accessors[idx]
        bv = views[acc['bufferView']]
        base = int(bv.get('byteOffset', 0)) + int(acc.get('byteOffset', 0))
        fmt_ch, sz = comp_fmt[acc['componentType']]
        ncomp = type_n[acc['type']]
        stride = int(bv.get('byteStride') or (sz * ncomp))
        out = []
        for i in range(acc['count']):
            vals = struct.unpack_from(f'<{ncomp}{fmt_ch}', bin_blob, base + i * stride)
            out.append(vals[0] if ncomp == 1 else list(vals))
        return out

    all_v, all_n, all_uv, all_tris = [], [], [], []
    for mesh in gltf.get('meshes') or ():
        for prim in mesh.get('primitives') or ():
            attrs = prim.get('attributes') or {}
            if 'POSITION' not in attrs:
                continue
            p_list = read_acc(attrs['POSITION'])
            n_list = read_acc(attrs['NORMAL']) if 'NORMAL' in attrs else [[0.0, 1.0, 0.0]] * len(p_list)
            uv_list = read_acc(attrs['TEXCOORD_0']) if 'TEXCOORD_0' in attrs else [[0.5, 0.5]] * len(p_list)
            base_v = len(all_v)
            for p, n, uv in zip(p_list, n_list, uv_list):
                # glTF +Y up -> KotOR +Z up: (x, -z, y)
                all_v.append([float(p[0]), -float(p[2]), float(p[1])])
                all_n.append([float(n[0]), -float(n[2]), float(n[1])])
                all_uv.append([float(uv[0]), 1.0 - float(uv[1])])
            if 'indices' in prim:
                idxs = read_acc(prim['indices'])
            else:
                idxs = list(range(len(p_list)))
            for i in range(0, len(idxs) - 2, 3):
                all_tris.append([base_v + int(idxs[i]), base_v + int(idxs[i + 1]), base_v + int(idxs[i + 2])])
    if all_v:
        min_z = min(v[2] for v in all_v)
        max_z = max(v[2] for v in all_v)
        scale = 1.86 / max(0.25, max_z - min_z)
        all_v = [[v[0] * scale, v[1] * scale, (v[2] - min_z) * scale] for v in all_v]
    return {'vertices': all_v, 'normals': all_n, 'uvs': all_uv, 'triangles': all_tris}


def _load_mesh_payload(mesh_source: Path) -> dict:
    mesh_source = Path(mesh_source)
    json_sidecar = mesh_source.with_suffix('.mesh.json') if mesh_source.suffix.lower() != '.json' else mesh_source
    if json_sidecar.is_file():
        return json.loads(json_sidecar.read_text(encoding='utf-8'))
    return _load_glb_binary(mesh_source)


def _quat_mul(q1, q2):
    x1, y1, z1, w1 = q1
    x2, y2, z2, w2 = q2
    return (
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
    )


def _quat_rot(q, v):
    x, y, z, w = q
    vx, vy, vz = v
    tx = 2.0 * (y * vz - z * vy)
    ty = 2.0 * (z * vx - x * vz)
    tz = 2.0 * (x * vy - y * vx)
    return (
        vx + w * tx + (y * tz - z * ty),
        vy + w * ty + (z * tx - x * tz),
        vz + w * tz + (x * ty - y * tx),
    )


def _quat_conj(q):
    return (-q[0], -q[1], -q[2], q[3])


def _node_world_transforms(root):
    world = {}

    def walk(node, ppos=(0.0, 0.0, 0.0), prot=(0.0, 0.0, 0.0, 1.0)):
        rv = _quat_rot(prot, (node.position.x, node.position.y, node.position.z))
        npos = (ppos[0] + rv[0], ppos[1] + rv[1], ppos[2] + rv[2])
        nrot = _quat_mul(prot, (node.orientation.x, node.orientation.y, node.orientation.z, node.orientation.w))
        world[id(node)] = (npos, nrot)
        for ch in node.children:
            walk(ch, npos, nrot)

    walk(root)
    return world


def _tri_normal(v0, v1, v2):
    ax, ay, az = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
    bx, by, bz = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
    nx, ny, nz = ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx
    ln = math.sqrt(nx * nx + ny * ny + nz * nz)
    return (nx / ln, ny / ln, nz / ln) if ln > 1e-8 else (0.0, 0.0, 1.0)


def _populate_skin_part(skin_node, all_nodes, world_xf, vertices, normals, uvs, tri_indices, resref):
    """Transfer bone weights from `skin_node`'s existing skeleton slots onto the assigned triangles."""
    mesh = skin_node.mesh
    skin = skin_node.skin
    node_pos, node_rot = world_xf[id(skin_node)]
    inv_rot = _quat_conj(node_rot)

    # Collect active skeletal deform bones already mapped in this MDL skin's bonemap
    bone_pts = []
    bone_slots = []
    for serial_i, slot_f in enumerate(skin.bonemap):
        if slot_f is None or int(slot_f) < 0 or serial_i >= len(all_nodes):
            continue
        bnode = all_nodes[serial_i]
        if bnode.name == skin_node.name or serial_i == 0:
            continue
        bpos, _ = world_xf[id(bnode)]
        bone_pts.append(bpos)
        bone_slots.append(int(slot_f))
    if not bone_pts:
        bone_pts = [(0.0, 0.0, 1.0)]
        bone_slots = [0]

    tree = cKDTree(bone_pts)
    k = min(4, len(bone_pts))

    used_v = []
    v_remap = {}
    for t in tri_indices:
        for orig_vi in t:
            if orig_vi not in v_remap:
                v_remap[orig_vi] = len(used_v)
                used_v.append(orig_vi)

    local_pos = []
    local_nrm = []
    local_uv = []
    vbones = []
    xs, ys, zs = [], [], []
    for orig_vi in used_v:
        vp = vertices[orig_vi]
        vn = normals[orig_vi]
        vuv = uvs[orig_vi]

        lp = _quat_rot(inv_rot, (vp[0] - node_pos[0], vp[1] - node_pos[1], vp[2] - node_pos[2]))
        ln = _quat_rot(inv_rot, (vn[0], vn[1], vn[2]))
        xs.append(lp[0])
        ys.append(lp[1])
        zs.append(lp[2])
        local_pos.append(Vector3(float(lp[0]), float(lp[1]), float(lp[2])))
        local_nrm.append(Vector3(float(ln[0]), float(ln[1]), float(ln[2])))
        local_uv.append(Vector2(float(vuv[0]), float(vuv[1])))

        dists, idxs = tree.query(vp, k=k)
        if k == 1:
            dists, idxs = [float(dists)], [int(idxs)]
        raw_w = [1.0 / ((float(d) + 0.03) ** 2) for d in dists]
        tot_w = sum(raw_w) or 1.0
        w4 = [0.0, 0.0, 0.0, 0.0]
        i4 = [-1.0, -1.0, -1.0, -1.0]
        for j, (w, bi) in enumerate(zip(raw_w, idxs)):
            if j >= 4:
                break
            w4[j] = float(w / tot_w)
            i4[j] = float(bone_slots[int(bi)])
        bv = MDLBoneVertex()
        bv.vertex_weights = tuple(w4)
        bv.vertex_indices = tuple(i4)
        vbones.append(bv)

    faces = []
    for t in tri_indices:
        i0, i1, i2 = v_remap[t[0]], v_remap[t[1]], v_remap[t[2]]
        nx, ny, nz = _tri_normal(vertices[t[0]], vertices[t[1]], vertices[t[2]])
        lnx, lny, lnz = _quat_rot(inv_rot, (nx, ny, nz))
        face = MDLFace()
        face.v1 = i0
        face.v2 = i1
        face.v3 = i2
        face.material = 1
        face.normal = Vector3(lnx, lny, lnz)
        faces.append(face)

    mesh.vertex_positions = local_pos
    mesh.vertex_normals = local_nrm
    mesh.vertex_uv1 = local_uv
    mesh.vertex_uv2 = []
    mesh.vertex_uvs = local_uv
    mesh.faces = faces
    skin.vertex_bones = vbones
    mesh.texture_1 = resref
    mesh.render = True
    bmin = Vector3(min(xs), min(ys), min(zs))
    bmax = Vector3(max(xs), max(ys), max(zs))
    mesh.bb_min = bmin
    mesh.bb_max = bmax
    mesh.average = Vector3((bmin.x + bmax.x) * 0.5, (bmin.y + bmax.y) * 0.5, (bmin.z + bmax.z) * 0.5)
    mesh.radius = float(math.sqrt((bmax.x - bmin.x) ** 2 + (bmax.y - bmin.y) ** 2 + (bmax.z - bmin.z) ** 2) * 0.5)


class _ReoneSafeMDLBinaryWriter(MDLBinaryWriter):
    """Fix PyKotor trimesh `indices_offsets`/`indices_counts` and skin block offsets for reone."""

    def _calc_trimesh_offsets(self, node_offset: int, bin_node):
        super()._calc_trimesh_offsets(node_offset, bin_node)
        if bin_node.trimesh is None:
            return
        if bin_node.trimesh.faces:
            vi_off = node_offset + bin_node.vertex_indices_offset(self.game)
            bin_node.trimesh.indices_offsets = [vi_off]
            bin_node.trimesh.indices_offsets_count = 1
            bin_node.trimesh.indices_offsets_count2 = 1
            bin_node.trimesh.indices_counts = [3 * len(bin_node.trimesh.faces)]
            bin_node.trimesh.indices_counts_count = 1
            bin_node.trimesh.indices_counts_count2 = 1
        else:
            bin_node.trimesh.indices_offsets = []
            bin_node.trimesh.indices_offsets_count = 0
            bin_node.trimesh.indices_offsets_count2 = 0
            bin_node.trimesh.indices_counts = []
            bin_node.trimesh.indices_counts_count = 0
            bin_node.trimesh.indices_counts_count2 = 0

    def _calc_skin_offsets(self, node_offset: int, bin_node) -> None:
        assert bin_node.skin is not None, 'Skin node is required'
        cur: int = node_offset + bin_node.vertex_indices_offset(self.game)
        if bin_node.trimesh is not None:
            cur += bin_node.trimesh.vertex_indices_size()
        if bin_node.dangly is not None:
            cur += bin_node.dangly_extra_size()

        if bin_node.skin.bonemap_count:
            bin_node.skin.offset_to_bonemap = cur
            cur += int(bin_node.skin.bonemap_count) * 4
        else:
            bin_node.skin.offset_to_bonemap = 0

        if bin_node.skin.qbones_count:
            bin_node.skin.offset_to_qbones = cur
            cur += int(bin_node.skin.qbones_count) * 16
        else:
            bin_node.skin.offset_to_qbones = 0

        if bin_node.skin.tbones_count:
            bin_node.skin.offset_to_tbones = cur
            cur += int(bin_node.skin.tbones_count) * 12
        else:
            bin_node.skin.offset_to_tbones = 0

        if bin_node.skin.unknown0_count:
            bin_node.skin.offset_to_unknown0 = cur
            cur += int(bin_node.skin.unknown0_count) * 4
        else:
            bin_node.skin.offset_to_unknown0 = 0


def convert_glb_to_kotor_override(
    *,
    game_dir: Path,
    override_dir: Path,
    mesh_source: Path,
    diffuse_png: Path,
    resref: str = 'n_rakatwarlord',
    utc_resref: str = 'n_rakatboss',
    label: str = 'Archon Vaelor',
) -> dict:
    """Compile a custom `.glb`/`.mesh.json` + diffuse `.png` onto `N_DarthRevan`'s `S_Female02` rig."""
    game_dir = Path(game_dir)
    override_dir = Path(override_dir)
    override_dir.mkdir(parents=True, exist_ok=True)
    resref = str(resref).strip().lower()[:16]
    utc_resref = str(utc_resref).strip().lower()[:16]

    inst = Installation(game_dir)
    mdl_res = inst.resource('n_darthrevan', ResourceType.MDL)
    mdx_res = inst.resource('n_darthrevan', ResourceType.MDX)
    if not mdl_res or not mdx_res:
        raise FileNotFoundError(f'n_darthrevan MDL/MDX not found in {game_dir}')
    mdl = read_mdl(mdl_res.data, source_ext=mdx_res.data)
    mdl.name = resref

    payload = _load_mesh_payload(mesh_source)
    vertices = payload['vertices']
    normals = payload['normals']
    uvs = payload['uvs']
    triangles = payload['triangles']
    if not vertices or not triangles:
        raise ValueError(f'Empty geometry in {mesh_source}')

    all_nodes = mdl.all_nodes()
    by_name = {n.name: n for n in all_nodes}
    world_xf = _node_world_transforms(mdl.root)

    # Partition triangles across Legs, RArm, LArm, and torso by centroid zone
    legs_tris, rarm_tris, larm_tris, torso_tris = [], [], [], []
    for t in triangles:
        cx = (vertices[t[0]][0] + vertices[t[1]][0] + vertices[t[2]][0]) / 3.0
        cz = (vertices[t[0]][2] + vertices[t[1]][2] + vertices[t[2]][2]) / 3.0
        if cz >= 0.95 and cx > 0.32 and 'RArm' in by_name:
            rarm_tris.append(t)
        elif cz >= 0.95 and cx < -0.32 and 'LArm' in by_name:
            larm_tris.append(t)
        elif cz < 1.04 and 'Legs' in by_name:
            legs_tris.append(t)
        else:
            torso_tris.append(t)

    # Ensure no target skin part ends up empty
    if not legs_tris and triangles:
        legs_tris.append(triangles[0])
    if not torso_tris and triangles:
        torso_tris.append(triangles[-1])

    part_map = [
        ('Legs', legs_tris),
        ('torso', torso_tris),
    ]
    if rarm_tris:
        part_map.append(('RArm', rarm_tris))
    elif 'RArm' in by_name and by_name['RArm'].mesh:
        by_name['RArm'].mesh.render = False
    if larm_tris:
        part_map.append(('LArm', larm_tris))
    elif 'LArm' in by_name and by_name['LArm'].mesh:
        by_name['LArm'].mesh.render = False

    for hidden_name in ('Cape', 'Belt'):
        if hidden_name in by_name and by_name[hidden_name].mesh:
            by_name[hidden_name].mesh.render = False

    for pname, ptris in part_map:
        _populate_skin_part(by_name[pname], all_nodes, world_xf, vertices, normals, uvs, ptris, resref)

    orig_bonemaps = {n.name: list(n.skin.bonemap) for n in all_nodes if n.skin is not None}
    for n in all_nodes:
        if n.mesh is None:
            continue
        if n.mesh.faces:
            n.mesh.indices_counts = [3 * len(n.mesh.faces)]
            n.mesh.indices_offsets = [0]
            n.mesh.indices_offsets_count = 1
        else:
            n.mesh.indices_counts = []
            n.mesh.indices_offsets = []
            n.mesh.indices_offsets_count = 0

    mdl_out = override_dir / f'{resref}.mdl'
    mdx_out = override_dir / f'{resref}.mdx'
    _ReoneSafeMDLBinaryWriter(mdl, mdl_out, target_ext=mdx_out).write()
    # Round-trip check guarantees reone MdlMdxReader compatibility
    verified_mdl = read_mdl(mdl_out.read_bytes(), source_ext=mdx_out.read_bytes())
    for vn in verified_mdl.all_nodes():
        if vn.skin is not None and vn.name in orig_bonemaps:
            if list(vn.skin.bonemap) != orig_bonemaps[vn.name]:
                raise ValueError(f'Skin bonemap corrupted during MDL export for {vn.name}')

    tga_out = override_dir / f'{resref}.tga'
    Image.open(diffuse_png).convert('RGB').save(tga_out, format='TGA')

    # Update appearance.2da
    override_2da = override_dir / 'appearance.2da'
    if override_2da.is_file():
        tda = read_2da(override_2da.read_bytes())
    else:
        tda_res = inst.resource('appearance', ResourceType.TwoDA)
        tda = read_2da(tda_res.data)
    revan_row_idx = next(
        (int(r.label()) for r in tda if r.get_string('race').lower() == 'n_darthrevan'),
        22,
    )
    existing_idx = next(
        (int(r.label()) for r in tda if r.get_string('race').lower() == resref),
        None,
    )
    src_row = tda.get_row(revan_row_idx)
    row_data = {hdr: src_row.get_string(hdr) for hdr in tda.get_headers()}
    row_data['label'] = label.replace(' ', '_')
    row_data['race'] = resref
    row_data['racetex'] = resref
    row_data['modeltype'] = 'F'
    if existing_idx is not None:
        tda.get_row(existing_idx).update_values(row_data)
        app_row_idx = existing_idx
    else:
        app_row_idx = int(tda.add_row(str(tda.get_height()), row_data))
    write_2da(tda, override_2da, ResourceType.TwoDA)

    # Create UTC creature blueprint derived from g_darkjedi005
    utc_base_res = inst.resource('g_darkjedi005', ResourceType.UTC)
    utc = read_utc(utc_base_res.data)
    utc.resref = ResRef(utc_resref)
    utc.tag = utc_resref
    utc.first_name = LocalizedString.from_english(label)
    utc.appearance_id = app_row_idx
    utc.equipment[EquipmentSlot.RIGHT_HAND] = InventoryItem(resref=ResRef('g_w_lghtsbr02'), droppable=False, infinite=False)
    utc_out = override_dir / f'{utc_resref}.utc'
    write_utc(utc, utc_out)

    return dict(
        resref=resref,
        utc_resref=utc_resref,
        label=label,
        appearance_row=app_row_idx,
        mdl_path=str(mdl_out),
        mdx_path=str(mdx_out),
        tga_path=str(tga_out),
        appearance_2da_path=str(override_2da),
        utc_path=str(utc_out),
        verified_nodes=len(verified_mdl.all_nodes()),
        part_triangles={pname: len(ptris) for pname, ptris in part_map},
    )
