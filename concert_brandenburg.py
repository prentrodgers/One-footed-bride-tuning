#!/usr/bin/env python3
"""
concert_brandenburg.py - the band of Brandenburg Concerto No. 2 (BWV 1047) in the Alcorcón hall, one
player to a part as the score has them: trumpet, recorder, oboe and violin soloists; first and second
ripieno violins, viola, cello and double bass (violone); harpsichord.

    blender --background Alcorcon_Hall.blend --python concert_brandenburg.py -- --out Alcorcon_Brandenburg.blend
    blender --background Alcorcon_Hall.blend --python concert_brandenburg.py -- --out Alcorcon_Brandenburg.blend \
        --preview /tmp/brandenburg_stills      # also a plan view and stills from the cameras (EEVEE)
        [--puppets]                            # without the MakeHuman people (quick, for the layout)

Alcorcon_Hall.blend is not changed. Built on concert_orchestra.py (clones, overlap check, cameras, the
recital's curtain and audience) and concert_piano.py's conventions (the harpsichord is a "Piano" kind of
rig: concert_poses.hands_piano and concert_stage.PianoPlayer play it). New here:

  * Violin 2 and Violin 3 (the ripieno violins): copies of the Violin;
  * Recorder: a copy of the Clarinet whose instrument is replaced by a baroque recorder (boxwood, ivory
    rings); the clarinettist's hands fall on its holes. It is the length of a tenor, which those hand
    positions need;
  * Double Bass: a copy of the Cello, the instrument BASS_SCALE times the size, its player on a stool on
    a low podium so that the neck and the bow are in reach;
  * Harpsichord: a single-manual instrument (FF-f''', 61 keys, the naturals black and the sharps white)
    on a trestle stand, lid open to the house, built in build_harpsichord();
  * everyone else on the stage, and the riser, hidden.

Which notes are whose: the three movements are rendered by WreckingCrew_v2.py with ensembles/bwv1047-N.yaml,
and several parts share a csound voice (three violin parts, two bass parts). VOICE_MAP tells them apart by
their stereo position (col 7 of the note array, from the yaml's seats) and goes into the stage's
ensemble_json for concert_stage.py. The seats on this stage follow the same left-to-right order.
The baritone guitar that stands in for the harpsichord in the sound is the harpsichord here.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

REPO_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_DIR))
import concert_stagekit as sk          # noqa: E402
import concert_poses as cp             # noqa: E402
import concert_restage as rs           # noqa: E402
import concert_cameras as cc           # noqa: E402
import concert_stage as cs             # noqa: E402
import concert_orchestra as co         # noqa: E402
import concert_duo as duo              # noqa: E402
import concert_people as cpe           # noqa: E402

HARPSI = "Harpsichord"
# The ripieno as it is usually played: two violins to each violin part (Violin 2 + Violin 4 on Violino I,
# Violin 3 + Violin 5 on Violino II) and four violas.
CAST = ["Recorder", "Trumpet", "Oboe", "Violin", "Violin 2", "Violin 4", "Violin 3", "Violin 5",
        "Viola", "Viola 2", "Viola 3", "Viola 4", "Cello", "Cello 2", "Double Bass", HARPSI]
# copy -> (the player copied, {that player's camera: the copy's name})
CLONES = {
    "Violin 2": ("Violin", {"Cam 12 Violin Close": "Cam 75 Violin 2 Close"}),
    "Violin 3": ("Violin", {"Cam 12 Violin Close": "Cam 86 Violin 3 Close"}),
    "Violin 4": ("Violin", {}), "Violin 5": ("Violin", {}),
    "Viola 2": ("Viola", {}), "Viola 3": ("Viola", {}), "Viola 4": ("Viola", {}),
    "Recorder": ("Clarinet", {}),
    "Cello 2": ("Cello", {"Cam 13 Cello Close": "Cam 76 Cello 2 Close"}),
    "Double Bass": ("Cello", {"Cam 13 Cello Close": "Cam 88 Double Bass"}),
}
PODIUM = 0.35           # the bass player's podium, metres high
# (x, y[, the floor they stand on]). The audience looks along +y; +x is their right. Left to right as the
# parts sit in the stereo picture (ensembles/bwv1047-N.yaml): the four soloists stand in front.
LAYOUT = {
    "Recorder": (-1.80, -1.85, 0.0), "Trumpet": (-0.62, -1.95), "Oboe": (0.58, -1.95), "Violin": (1.75, -1.85),
    "Violin 2": (-3.45, 0.10), "Violin 4": (-4.40, 0.85), "Violin 3": (-2.30, 1.00), "Violin 5": (-3.30, 1.75),
    "Cello": (1.95, 0.15), "Cello 2": (0.80, 0.10), "Viola": (3.20, 0.05), "Viola 2": (4.20, 0.75), "Viola 3": (2.70, 1.45),
    "Viola 4": (3.72, 2.05), "Double Bass": (1.95, 3.05, PODIUM),
}
TIGHT = ["Cam 1 Audience Wide", "Cam 2 Front Row Left"]   # house cameras zoomed in until the band fills the frame
HARPSI_POS = (-0.95, 1.25, 0.0)      # where the harpsichordist sits, facing stage left like a pianist
HARPSI_FACING = (1.0, 0.0, 0.0)
TRUMPET_SCALE = 0.6                  # a baroque trumpet in the hands: this much of the modern one
SOLOISTS = ["Recorder", "Trumpet", "Oboe", "Violin"]
# For concert_stage.py (ensemble_json "options"): no swing of the bell on accents (this piece is all accents),
# the cameras favour the soloists, and a string player with BOW_REST s or more to wait lowers the bow.
OPTIONS = {"accent_lift": 0.0, "soloists": SOLOISTS, "bow_rest": 8.0}
# Dolly shots: (lens, the players the run passes). A run stops where the camera would see past the end of
# the backdrop (BACKDROP_HALF wide at BACKDROP_Y), less a margin.
DOLLY = {"Cam 50 Dolly Front Row": (35, SOLOISTS), "Cam 51 Dolly Second Row": (32, None)}
BACKDROP_HALF, BACKDROP_Y, DOLLY_MARGIN = 9.5, 6.2, 0.5
BASS_SCALE = 1.25
BASS_CLEAR = 0.02                    # the bass's lower end this far above the podium (the pin goes into it)

OWNED = {"Violin 2": ["Violin 2 Bow"], "Violin 3": ["Violin 3 Bow"], "Violin 4": ["Violin 4 Bow"],
         "Violin 5": ["Violin 5 Bow"], "Viola 2": ["Viola 2 Bow"], "Viola 3": ["Viola 3 Bow"],
         "Viola 4": ["Viola 4 Bow"], "Recorder": [],
         "Double Bass": ["Double Bass Bow", "Stool - Double Bass", "Double Bass Podium"],
         "Cello": ["Cello Bow", "Stool - Cello"], "Cello 2": ["Cello 2 Bow", "Stool - Cello 2"], "Clarinet": [], "Trumpet": [], "Oboe": [], "Viola": ["Viola Bow"]}
VOICE_MAP = [   # [csound voice, stereo position (col 7) or None, player, articulation]
    [39, None, "Trumpet", "valves"], [42, None, "Recorder", "wind"], [41, None, "Recorder", "wind"],
    [15, None, "Oboe", "wind"],
    [17, 14.0, "Violin", "arco"], [17, 3.2, "Violin 2", "arco"], [17, 3.2, "Violin 4", "arco"],
    [17, 5.6, "Violin 3", "arco"], [17, 5.6, "Violin 5", "arco"],
    [18, None, "Viola", "arco"], [18, None, "Viola 2", "arco"], [18, None, "Viola 3", "arco"],
    [18, None, "Viola 4", "arco"], [40, 8.8, "Cello", "arco"], [40, 8.8, "Cello 2", "arco"], [40, 12.8, "Double Bass", "arco"],
    [20, None, HARPSI, "key"],
]
GROUP_CAMS = {
    "Cam 40 Soloists (recorder, trumpet, oboe, violin)": (("Recorder", "Trumpet", "Oboe", "Violin"), 0, 8, 35),
    "Cam 41 Winds (recorder, trumpet, oboe)": (("Recorder", "Trumpet", "Oboe"), -12, 8, 40),
    "Cam 42 Ripieno Violins": (("Violin 2", "Violin 4", "Violin 3", "Violin 5"), -30, 12, 45),
    "Cam 43 Continuo (harpsichord, cellos, double bass)": ((HARPSI, "Cello", "Cello 2", "Double Bass"), 14, 12, 35),
    "Cam 44 Violas": (("Viola", "Viola 2", "Viola 3", "Viola 4"), 2, 12, 45),
    "Cam 45 Left (recorder, trumpet, ripieno violins)": (("Recorder", "Trumpet", "Violin 2", "Violin 4", "Violin 3", "Violin 5"), -18, 10, 35),
    "Cam 46 Right (oboe, violin, violas, cello, double bass)": (("Oboe", "Violin", "Viola", "Viola 2", "Viola 3", "Viola 4", "Cello", "Cello 2", "Double Bass"), 20, 12, 35),
    "Cam 47 Violin and Oboe": (("Violin", "Oboe"), 10, 8, 45),
    "Cam 48 Recorder and Trumpet": (("Recorder", "Trumpet"), -10, 8, 45),
    "Cam 49 Whole Band": (tuple(CAST), 0, 14, 30),
}
SOLO_CAMS = {"Recorder": ("Cam 87 Recorder", -18, 6, 60), "Double Bass": ("Cam 88 Double Bass", 22, 6, 45)}       # player -> (camera, azimuth, elevation, lens)
WIDE = ["Cam 1 Audience Wide", "Cam 2 Front Row Left", "Cam 8 Stage Right Side", "Cam 3 Overhead"]
DOLLIES = ["Cam 50 Dolly Front Row", "Cam 51 Dolly Second Row"]

# ─────────────────────────────── harpsichord ───────────────────────────────
H_LOW, H_HIGH = 29, 89               # FF .. f'''
KEY_HEIGHT, KEY_REACH = 0.735, 0.37  # as concert_piano: the key tops above the floor, in front of the player
H_TOP, H_BOTTOM, H_BOARD = 0.115, -0.165, 0.045     # case rim, case bottom, soundboard: above the key tops
H_LEN, H_TAIL = 2.28, 0.24           # from the nameboard to the tail; the tail's width
H_WALL = 0.016
H_LID_ANGLE = 58.0


def _hx():
    """(bass edge, treble edge) of the keys along the rig's x."""
    return cp.piano_key_x(H_LOW) - cp.WHITE_W / 2, cp.piano_key_x(H_HIGH) + cp.WHITE_W / 2


def harpsichord_outline(y0=0.0):
    """The case in plan (rig x, y), anticlockwise from the spine's front corner: the straight spine on the
    bass side is the far side of this list; the bentside curves in from the treble cheek to the tail."""
    xl, xr = _hx()
    xs, xt = xl - 0.055, xr + 0.055
    bent = [(xt, y0), (xt, 0.62), (xt - 0.035, 0.90), (xt - 0.105, 1.18), (xt - 0.20, 1.45), (xt - 0.31, 1.70),
            (xt - 0.44, 1.93), (xt - 0.56, 2.10), (xs + H_TAIL, H_LEN)]
    return [(xs, y0)] + bent + [(xs, H_LEN)]


def _bent_y(x):
    """How far into the case the bentside is at this x (the strings stop short of it)."""
    pts = harpsichord_outline()[1:-1]
    for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
        if min(x0, x1) - 1e-9 <= x <= max(x0, x1) + 1e-9 and abs(x1 - x0) > 1e-9:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return H_LEN


def harpsichord_materials():
    return {
        "case": sk.mat("Harpsichord Case Green", (0.006, 0.030, 0.020), rough=0.35, coat=0.4),
        "red": sk.mat("Harpsichord Vermilion", (0.55, 0.045, 0.025), rough=0.45, coat=0.2),
        "gold": sk.mat("Harpsichord Gold Leaf", (0.83, 0.62, 0.22), metal=1.0, rough=0.3),
        "board": sk.wood("Harpsichord Soundboard", (0.80, 0.66, 0.44), (0.70, 0.56, 0.35), scale=40, rough=0.55, coat=0.1, axis='Y'),
        "ebony": sk.mat("Harpsichord Key Ebony", (0.02, 0.018, 0.016), rough=0.3),
        "bone": sk.mat("Harpsichord Key Bone", (0.90, 0.87, 0.78), rough=0.4),
        "strings": sk.mat("Harpsichord Brass Strings", (0.85, 0.68, 0.32), metal=0.9, rough=0.3),
        "black": sk.mat("Harpsichord Jack Rail", (0.015, 0.015, 0.015), rough=0.4, coat=0.3),
        "stand": sk.wood("Harpsichord Stand Oak", (0.26, 0.15, 0.07), (0.18, 0.10, 0.045), scale=30, rough=0.45, coat=0.3, axis='Z'),
        "bench": sk.mat("Harpsichord Bench Leather", (0.05, 0.03, 0.025), rough=0.5, coat=0.2),
    }


def _wall(B, a, b, z0, z1, t, mi):
    """A wall from a to b (x, y), t thick, its outer face on the line."""
    a, b = Vector((*a, 0.0)), Vector((*b, 0.0))
    d = b - a
    if d.length < 1e-6:
        return
    n = Vector((-d.y, d.x, 0.0)).normalized() * t           # inward for an anticlockwise outline
    B.hexa([a + Vector((0, 0, z0)), b + Vector((0, 0, z0)), b + n + Vector((0, 0, z0)), a + n + Vector((0, 0, z0)),
            a + Vector((0, 0, z1)), b + Vector((0, 0, z1)), b + n + Vector((0, 0, z1)), a + n + Vector((0, 0, z1))], mi)


def build_harpsichord(M, rig, C):
    xl, xr = _hx()
    xs, xt = xl - 0.055, xr + 0.055
    floor = -KEY_HEIGHT
    ol = harpsichord_outline()
    # the case behind the nameboard: a solid up to the soundboard, the rim walls above it
    sk.prism(f"{HARPSI} Case", ol, H_BOTTOM, H_BOARD, mats=[M["case"], M["board"]], top_mat_index=1,
             collection=C, parent=rig)
    B = sk.Builder()
    for a, b in zip(ol, ol[1:] + ol[:1]):
        _wall(B, a, b, H_BOARD, H_TOP, H_WALL, 0)
        _wall(B, a, b, H_TOP - 0.004, H_TOP + 0.001, H_WALL + 0.002, 1)        # a gold line round the rim
    # the keywell: the bed under the keys, the cheeks either side of them, the nameboard behind
    # (the bed between the cheeks only: run under them, its ends lay in the same plane as the cheeks' outer
    # faces, and that patch of the case flickered dark in Cycles)
    B.box(((xl + xr) / 2, -0.085, (H_BOTTOM - cp.WHITE_T - 0.004) / 2), (xr - xl + 0.006, 0.168, -cp.WHITE_T - 0.004 - H_BOTTOM), mi=0)
    for x0, x1 in ((xs, xl - 0.004), (xr + 0.004, xt)):
        B.box(((x0 + x1) / 2, -0.085, (H_BOTTOM + H_TOP) / 2), (x1 - x0, 0.17, H_TOP - H_BOTTOM), mi=0)
        B.box(((x0 + x1) / 2, -0.085, H_TOP - 0.0015), (x1 - x0 + 0.002, 0.172, 0.005), mi=1)
    B.box(((xl + xr) / 2, 0.004, H_TOP / 2), (xr - xl + 0.008, 0.006, H_TOP), mi=2)       # nameboard, vermilion
    B.box(((xl + xr) / 2, 0.0005, H_TOP * 0.62), (xr - xl - 0.06, 0.002, 0.004), mi=1)    # its gold line
    B.box(((xl + xr) / 2, -0.168, -cp.WHITE_T - 0.03), (xr - xl + 0.008, 0.006, 0.05), mi=2)   # the key slip, under the fronts
    # the jack rail across the strings, and the bridge following the bentside
    B.box(((xs + xt) / 2, 0.19, H_BOARD + 0.045), (xt - xs - 2 * H_WALL, 0.045, 0.022), mi=3)
    bridge = [(x, _bent_y(x) - 0.20) for x in (xr - 0.02, xr - 0.16, xr - 0.32, xr - 0.48, xl + 0.26, xl + 0.10)]
    for (x0, y0), (x1, y1) in zip(bridge[:-1], bridge[1:]):
        B.cyl((x0, y0, H_BOARD + 0.006), (x1, y1, H_BOARD + 0.006), 0.006, mi=4, seg=8)
    # the rose: a gilt ring in the soundboard
    B.disc(((xl + xr) / 2 + 0.16, 0.52, H_BOARD + 0.0006), 0.050, mi=1, seg=32, thick=0.0012)
    B.disc(((xl + xr) / 2 + 0.16, 0.52, H_BOARD + 0.0014), 0.036, mi=3, seg=32, thick=0.0008)
    B.build(f"{HARPSI} Fittings", [M["case"], M["gold"], M["red"], M["black"], M["stand"]], collection=C, parent=rig)

    S = sk.Builder()                                          # two strings to a key would not be told apart: one in two
    for i, m in enumerate(range(H_LOW, H_HIGH + 1, 2)):
        x = cp.piano_key_x(m)
        y1 = min(_bent_y(min(x + 0.03, xt - 0.001)) - 0.10, H_LEN - 0.06) if x > xs + H_TAIL else H_LEN - 0.06
        y1 = max(y1, 0.45)
        S.cyl((x, 0.06, H_BOARD + 0.03), (x, y1, H_BOARD + 0.014), 0.0006, mi=0, seg=4)
    S.build(f"{HARPSI} Strings", [M["strings"]], collection=C, parent=rig)

    # the lid: the case's outline, hinged on the spine, open toward the house; vermilion inside
    lid_ol = [(x - xs, y) for x, y in harpsichord_outline(y0=0.02)]
    lid = sk.prism(f"{HARPSI} Lid", lid_ol, 0.0, 0.014, mats=[M["case"], M["red"]], bottom_mat_index=1,
                   collection=C, parent=rig, loc=(xs, 0.0, H_TOP + 0.002),
                   rot=(0.0, -math.radians(H_LID_ANGLE), 0.0))
    a = math.radians(H_LID_ANGLE)
    d = 0.60
    F = sk.Builder()
    F.cyl((xt - 0.03, 0.50, H_TOP), (xs + d * math.cos(a), 0.50, H_TOP + d * math.sin(a)), 0.007, mi=0, seg=8)   # the lid stick
    # the front flap, folded back flat on the lid's upper edge is left out; the stand: a trestle frame on turned legs
    legs = [(xs + 0.035, 0.06), (xt - 0.035, 0.06), (xs + 0.07, 1.05), (xt - 0.16, 1.05), (xs + 0.06, H_LEN - 0.12),
            (xs + H_TAIL - 0.04, H_LEN - 0.12)]
    for x, y in legs:
        F.cyl((x, y, H_BOTTOM - 0.05), (x, y, floor), 0.030, mi=0, seg=12, r2=0.020)
        F.sphere((x, y, H_BOTTOM - 0.16), 0.040, mi=0, seg=12, rings=6)
        F.sphere((x, y, floor + 0.10), 0.034, mi=0, seg=12, rings=6)
    frame = [(xs, 0.02), (xt, 0.02), (xt, 0.62), (xs + H_TAIL + 0.02, H_LEN - 0.04), (xs, H_LEN - 0.04)]
    for p, q in zip(frame, frame[1:] + frame[:1]):
        _wall(F, p, q, H_BOTTOM - 0.06, H_BOTTOM, 0.05, 0)
    for (x0, y0), (x1, y1) in ((legs[0], legs[1]), (legs[2], legs[3]), (legs[4], legs[5]), (legs[0], legs[2]),
                               (legs[2], legs[4]), (legs[1], legs[3])):
        F.cyl((x0, y0, floor + 0.16), (x1, y1, floor + 0.16), 0.016, mi=0, seg=8)
    F.build(f"{HARPSI} Stand", [M["stand"]], collection=C, parent=rig)
    return lid


def build_harpsichord_keys(M, rig, C):
    """61 keys as concert_piano.build_keys makes them, the colours the other way round."""
    for m in range(H_LOW, H_HIGH + 1):
        black = (m % 12) in cp._ACC
        if black:
            size = (cp.BLACK_W, cp.BLACK_L, cp.WHITE_T + cp.BLACK_RISE)
            centre = (0.0, -cp.BLACK_L / 2, (cp.BLACK_RISE - cp.WHITE_T) / 2)
        else:
            size = (cp.WHITE_W - cp.KEY_GAP, cp.WHITE_L, cp.WHITE_T)
            centre = (0.0, -cp.WHITE_L / 2, -cp.WHITE_T / 2)
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
        bmesh.ops.translate(bm, vec=Vector(centre), verts=bm.verts)
        sk.mesh_obj(f"{HARPSI} Key {m}", bm, loc=(cp.piano_key_x(m), 0.0, 0.0),
                    mats=[M["bone"] if black else M["ebony"]], collection=C, parent=rig)


def add_harpsichord():
    sk.LAYOUT[HARPSI] = {"pos": list(HARPSI_POS), "seated": True, "facing": list(HARPSI_FACING)}
    rs._save_layout()
    M = harpsichord_materials()
    C = sk.coll(HARPSI, bpy.data.collections.get("Instruments") or bpy.data.collections.get("Concert Stage Set"))
    p, f, up = Vector(HARPSI_POS), Vector(HARPSI_FACING).normalized(), Vector((0, 0, 1))
    left = up.cross(f).normalized()
    xl, xr = _hx()
    # the middle of THIS keyboard in front of the player (the piano's 88 keys are centred on x = 0; these 61 are not)
    origin = p + f * KEY_REACH + up * KEY_HEIGHT + left * ((xl + xr) / 2)
    rig = sk.empty(HARPSI, loc=origin, collection=C, size=0.4, kind='ARROWS')
    rig.matrix_world = Matrix.Translation(origin) @ Matrix((-left, f, up)).transposed().to_4x4()
    build_harpsichord(M, rig, C)
    build_harpsichord_keys(M, rig, C)
    B = sk.Builder()                                          # the bench, as concert_piano.build_bench
    Rb = Matrix((-left, f, up)).transposed().to_4x4()
    B.box(p + up * 0.47 - f * 0.02, (0.80, 0.34, 0.06), mi=0, rot=Rb)
    for sx in (-1, 1):
        for sy in (-1, 1):
            leg = p + (-left) * (sx * 0.34) + f * (sy * 0.12 - 0.02)
            B.cyl(leg, leg + up * 0.44, 0.022, mi=1, seg=10)
    B.build(f"Bench - {HARPSI}", [M["bench"], M["stand"]], collection=sk.coll("Furniture & Stands"))
    x, y, _z = HARPSI_POS
    sk.stage_light(cs.SPECIAL_LIGHT[HARPSI], 'SPOT', (x + 0.6, -2.8, 7.3), (x + 0.45, y, 1.0), (1.0, 0.95, 0.88), 2600,
                   "specials", spot_deg=26, blend=0.45, size=0.15)
    rs.LIGHTS[HARPSI] = cs.SPECIAL_LIGHT[HARPSI]
    bpy.context.view_layer.update()
    print(f"[brandenburg] harpsichord: keys {H_LOW}-{H_HIGH}, {xr - xl:.2f} m of keyboard, case {H_LEN:.2f} m long")
    return rig


def harpsichord_cams():
    rig = bpy.data.objects[HARPSI]
    mw = rig.matrix_world
    xl, xr = _hx()
    cx = (xl + xr) / 2
    cams = {   # (location, target) in rig coordinates, lens - after concert_piano.CAMS
        "Cam 89 Harpsichord Keys": ((xr + 0.20, -0.26, 0.16), (cx - 0.06, -0.07, 0.03), 45),
        "Cam 90 Harpsichord Player": ((xr + 0.75, -1.45, 0.75), (cx - 0.05, -0.25, 0.25), 40),
    }
    for name, (loc, tgt_loc, lens) in cams.items():
        cam, tgt = cc._camera(name, lens)
        cam.location, tgt.location = mw @ Vector(loc), mw @ Vector(tgt_loc)
    pts = cc._player_points(HARPSI)
    for n in (f"{HARPSI} Case", f"{HARPSI} Lid"):
        ob = bpy.data.objects[n]
        pts += [ob.matrix_world @ Vector(c) for c in ob.bound_box]
    cam, tgt = cc._camera("Cam 91 Harpsichord (lid side)", 45)
    cam.location, tgt.location = cc._fit(pts, 6, 12, 45)


# ─────────────────────────────── recorder ───────────────────────────────
# along the clarinet rig's x, from the lips: (x, radius). The hands (concert_poses.hands_clarinet) are at
# x = 0.30-0.52 on a tube 12.5-13 mm in radius, so the recorder is that there.
RECORDER = [(0.000, 0.0060), (0.012, 0.0100), (0.040, 0.0150), (0.060, 0.0162), (0.175, 0.0158), (0.185, 0.0190),
            (0.200, 0.0200), (0.212, 0.0170), (0.222, 0.0138), (0.300, 0.0127), (0.400, 0.0127), (0.530, 0.0128),
            (0.545, 0.0165), (0.560, 0.0185), (0.572, 0.0150), (0.585, 0.0128), (0.620, 0.0150), (0.648, 0.0205),
            (0.656, 0.0215)]
RECORDER_IVORY = ((0.178, 0.215), (0.540, 0.575), (0.640, 0.656))      # the rings at the joints and the foot


def make_recorder(key="Recorder"):
    rig = bpy.data.objects[key]
    for ob in list(rig.children_recursive):
        bpy.data.objects.remove(ob, do_unlink=True)
    wood = sk.wood("Recorder Boxwood", (0.74, 0.55, 0.26), (0.63, 0.44, 0.19), scale=60, rough=0.35, coat=0.4, axis='X')
    ivory = sk.mat("Recorder Ivory", (0.90, 0.86, 0.74), rough=0.35, coat=0.3)
    dark = bpy.data.materials.get("Tone Hole Dark") or sk.mat("Tone Hole Dark", (0.01, 0.01, 0.01), rough=0.9)
    B = sk.Builder()
    for (x0, r0), (x1, r1) in zip(RECORDER[:-1], RECORDER[1:]):
        xm = (x0 + x1) / 2
        mi = 1 if any(a <= xm <= b for a, b in RECORDER_IVORY) else 0
        B.cyl((x0, 0, 0), (x1, 0, 0), r0, mi=mi, seg=20, r2=r1)
    B.box((0.052, 0.0, 0.0150), (0.014, 0.011, 0.006), mi=2)                 # the window, on the front
    B.cyl((0.6565, 0, 0), (0.6575, 0, 0), 0.0105, mi=2, seg=16)              # the bore at the foot
    hole = lambda x, ang, r=0.0034: B.disc(
        (x, math.sin(math.radians(ang)) * 0.0128, math.cos(math.radians(ang)) * 0.0128), r,
        normal=(0, math.sin(math.radians(ang)), math.cos(math.radians(ang))), mi=2, seg=12, thick=0.0010)
    for x in (0.300, 0.342, 0.384, 0.430, 0.464, 0.498):
        hole(x, 0)
    hole(0.522, 0, 0.0026); hole(0.531, 0, 0.0026)                           # the little finger's double hole
    hole(0.270, 180)                                                         # the thumb hole, behind
    ob = B.build(f"{key} Body", [wood, ivory, dark], collection=rig.users_collection[0], parent=rig, smooth=True)
    print(f"[brandenburg] {key}: a recorder {RECORDER[-1][0] * 100:.0f} cm long in place of the clarinet")
    return ob


# ─────────────────────────────── double bass ───────────────────────────────
def make_bass(key="Double Bass"):
    """The cloned cello, BASS_SCALE times the size about its lower end, that end just above the podium;
    the podium under the player and the stool."""
    rig = bpy.data.objects[key]
    bpy.context.view_layer.update()
    body = bpy.data.objects[f"{key} Body"]
    low = min((body.matrix_world @ v.co for v in body.data.vertices), key=lambda p: p.z)
    x, y, z = sk.LAYOUT[key]["pos"]
    T = (Matrix.Translation(Vector((low.x, low.y, z + BASS_CLEAR))) @ Matrix.Scale(BASS_SCALE, 4)
         @ Matrix.Translation(-low))
    rig.matrix_world = T @ rig.matrix_world
    old = bpy.data.objects.get(f"{key} Podium")
    if old:
        bpy.data.objects.remove(old, do_unlink=True)
    p, f, l, up = sk.frame_for(key)
    mat_ = sk.mat("Podium Black", (0.02, 0.02, 0.022), rough=0.6)
    Rb = Matrix((-l, f, up)).transposed().to_4x4()
    c = Vector((x, y, 0.0)) + f * 0.28 + up * (z / 2)
    B = sk.Builder()
    B.box(c, (1.25, 1.45, z), mi=0, rot=Rb)
    B.build(f"{key} Podium", [mat_], collection=sk.coll("Furniture & Stands"))
    bpy.context.view_layer.update()
    print(f"[brandenburg] {key}: the cello x{BASS_SCALE:g}, on a {z:.2f} m podium")


def make_trumpet(key="Trumpet"):
    """The trumpet TRUMPET_SCALE times the size about the rim of its mouthpiece, which stays at the lips."""
    rig = bpy.data.objects[key]
    bpy.context.view_layer.update()
    p, f, l, up = sk.frame_for(key)
    rim = cpe._rim(key, f)
    c = rim[1] if rim else Vector(sk.head_mouth(key))
    rig.matrix_world = Matrix.Translation(c) @ Matrix.Scale(TRUMPET_SCALE, 4) @ Matrix.Translation(-c) @ rig.matrix_world
    rig["rest_matrix"] = [v for row in rig.matrix_world for v in row]      # concert_poses.lower_instrument
    bpy.context.view_layer.update()
    print(f"[brandenburg] {key}: x{TRUMPET_SCALE:g} about the mouthpiece")


def dolly_runs(players):
    """{dolly camera: [y, z, target y, z, x from, x to, lens]}: along its players, never past the backdrop."""
    out = {}
    for name, (lens, who) in DOLLY.items():
        y, z, ty, tz, _x0, _x1, _lens = cc.DOLLY_CAMS[name]
        xs = [sk.LAYOUT[k]["pos"][0] for k in (who or players)]
        lim = BACKDROP_HALF - DOLLY_MARGIN - (BACKDROP_Y - y) * 18.0 / lens
        x0, x1 = max(min(xs) - 0.4, -lim), min(max(xs) + 0.4, lim)
        out[name] = [y, z, ty, tz, x0, x1, lens]
        cam = bpy.data.objects.get(name)
        if cam is not None:
            cam.data.lens = lens
        print(f"[brandenburg] {name}: {lens} mm, x {x0:+.2f} .. {x1:+.2f} (the backdrop allows +-{lim:.2f})")
    return out


# ─────────────────────────────── build ───────────────────────────────
def _tables():
    co.SECOND, co.LAYOUT, co.GROUP_CAMS = dict(CLONES), dict(LAYOUT), dict(GROUP_CAMS)
    for k, v in OWNED.items():
        rs.OWNED[k] = v
    co._tables()
    for k, (_c, _az, _el, _lens) in SOLO_CAMS.items():
        rs.CAMS.setdefault(k, [])


def cast():
    return [k for k in cp.PLAYERS if k in CAST]


def build(people=True):
    cp.load_layout()
    _tables()
    for dst in CLONES:
        if bpy.data.objects.get(dst) is None:
            co.add_second(dst)
    make_recorder()
    moved = list(CLONES)
    for key, xy in LAYOUT.items():
        if key in CLONES:
            continue
        x, y = xy[:2]
        z = xy[2] if len(xy) > 2 else 0.0
        if (Vector(sk.LAYOUT[key]["pos"]) - Vector((x, y, z))).length > 1e-4:
            rs.move_player(key, (x, y, z), rebuild=False)
            moved.append(key)
    make_bass()
    make_trumpet()
    add_harpsichord()
    hidden = duo.hide_others(set(CAST))
    for name in ("Riser", "Riser Skirt", "Riser Nosing Tape"):
        ob = bpy.data.objects.get(name)
        if ob is not None:
            ob.hide_render = ob.hide_viewport = True
    print(f"[brandenburg] hid {len(hidden)} objects of the players who are not in this piece, and the riser")
    rs.rebuild_players(moved + [HARPSI])
    for dst in CLONES:
        if cp.kind(dst) in ("Violin", "Viola", "Cello"):
            cp.build_bow(f"{dst} Bow", {"Cello": 0.715, "Viola": 0.74}.get(cp.kind(dst), 0.745), sk.coll("Strings (bowed)"))
    bpy.context.view_layer.update()
    for key in cast():
        cp.pose(key)
    bpy.context.view_layer.update()

    cc.GROUP_CAMS = dict(GROUP_CAMS)
    cc.build_group_cams()
    for key, (name, az, el, lens) in SOLO_CAMS.items():
        cam, tgt = cc._camera(name, lens)
        cam.location, tgt.location = cc._fit(cc._player_points(key), az, el, lens)
    harpsichord_cams()
    co.place_cams()
    tighten()
    players = cast()
    dol = dolly_runs(players)
    ens = {
        "players": players,
        "player_cams": {k: [c for c in cs.PLAYER_CAMS.get(k, []) if c in bpy.data.objects] for k in players},
        "group_cams": {name: [list(pl), az, el, lens] for name, (pl, az, el, lens) in GROUP_CAMS.items()},
        "wide_cams": [c for c in WIDE if c in bpy.data.objects],
        "dolly_cams": dol,
        "voice_map": VOICE_MAP,
        "options": OPTIONS,
    }
    retitle(ens)
    bpy.data.objects["Stage Controls"]["ensemble_json"] = json.dumps(ens)
    print(f"[brandenburg] {len(players)} players: {', '.join(players)}")
    co.dress_hall()
    if people:
        seat_people()


# Shared shots kept from the full orchestra frame other players here: what each shows on this stage, and
# whose shot it is. old name -> (new name, the players it features)
RETITLE = {
    "Cam 5 Cello & Violin": ("Cam 5 Trumpet & Recorder", ["Trumpet", "Recorder"]),
    "Cam 9 Trumpet & Trombone (riser)": ("Cam 9 Ripieno Strings & Harpsichord", [HARPSI]),
    "Cam 21 Viola & Violin": ("Cam 21 Violin, Cellos & Bass", ["Cello", "Cello 2", "Double Bass"]),
}


def retitle(ens):
    """Rename the RETITLE cameras (and their targets) and hand each to the players it shows, in ens."""
    for old, (new, players) in RETITLE.items():
        for suffix in ("", " Target"):
            ob = bpy.data.objects.get(old + suffix)
            if ob is not None:
                ob.name = new + suffix
        for k in list(ens["player_cams"]):
            ens["player_cams"][k] = [c for c in ens["player_cams"][k] if c not in (old, new)]
        if new in bpy.data.objects:
            for k in players:
                ens["player_cams"].setdefault(k, []).append(new)
    ens["player_cams"] = {k: v for k, v in ens["player_cams"].items() if v}
    return ens


def tighten(aspect=16 / 9):
    """Aim each TIGHT camera at the middle of the band and lengthen its lens until the band fills the frame."""
    pts = [p for key in cast() for p in cc._player_points(key)]
    lo = Vector([min(p[i] for p in pts) for i in range(3)]); hi = Vector([max(p[i] for p in pts) for i in range(3)])
    mid = (lo + hi) / 2
    for name in TIGHT:
        cam, tgt = bpy.data.objects.get(name), bpy.data.objects.get(name + " Target")
        if cam is None or tgt is None:
            print(f"[brandenburg] {name}: no camera or target, left as it was")
            continue
        tgt.location = mid
        fwd = (mid - cam.location).normalized()
        right = fwd.cross(Vector((0, 0, 1))).normalized(); up = right.cross(fwd)
        th = max(max(abs((p - cam.location).dot(right)) / (p - cam.location).dot(fwd),
                     aspect * abs((p - cam.location).dot(up)) / (p - cam.location).dot(fwd)) for p in pts)
        cam.data.lens = 18.0 * cc.FIT / th
        print(f"[brandenburg] {name}: lens {cam.data.lens:.1f} mm")


def seat_people():
    """MakeHuman people over the puppets: the orchestra's (Orchestra_People.blend), this piece's three new
    players (Brandenburg_People.blend, concert_people.py build --only) and the pianist at the harpsichord."""
    import concert_human as chm
    files = [f for f in (cpe.PEOPLE, REPO_DIR / "Brandenburg_People.blend") if f.is_file()]
    keys = [k for k in CAST if k != HARPSI]
    for i, f in enumerate(files):
        cpe.seat(f, keys=keys, keep=i > 0)
    if not files:
        print("[brandenburg] no people files: the puppets play")
    human = REPO_DIR / "Pianist_Human.blend"
    if human.is_file():
        chm.seat(HARPSI, human)


def preview(out_dir, res=(1600, 900)):
    sc = bpy.context.scene
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.render.resolution_percentage = 100
    cam = bpy.data.objects.new("Brandenburg Plan", bpy.data.cameras.new("Brandenburg Plan"))
    sc.collection.objects.link(cam)
    cam.data.type, cam.data.ortho_scale = 'ORTHO', 13.0
    cam.location, cam.rotation_euler = (0.0, 0.3, 6.5), (0.0, 0.0, 0.0)
    cam.data.clip_end = 20.0
    hall = bpy.data.collections.get("Hall")
    hid = [o for o in (hall.all_objects if hall else []) if not o.hide_render]
    for o in hid:
        o.hide_render = True
    names = ["Cam 1 Audience Wide", "Cam 49 Whole Band", "Cam 40 Soloists (recorder, trumpet, oboe, violin)",
             "Cam 43 Continuo (harpsichord, cellos, double bass)", "Cam 91 Harpsichord (lid side)",
             "Cam 89 Harpsichord Keys", "Cam 90 Harpsichord Player", "Cam 87 Recorder", "Cam 88 Double Bass",
             "Cam 42 Ripieno Violins", "Cam 44 Violas"]
    shots = [("plan", cam)] + [(n.split(" ", 2)[1], bpy.data.objects[n]) for n in names if n in bpy.data.objects]
    for i, (tag, c) in enumerate(shots):
        if i == 1:
            for o in hid:
                o.hide_render = False
        sc.camera = c
        sc.render.filepath = str(Path(out_dir) / f"brandenburg_{tag}.png")
        bpy.ops.render.render(write_still=True)
        print(f"[brandenburg] {sc.render.filepath}")
    bpy.data.objects.remove(cam)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="Alcorcon_Brandenburg.blend")
    p.add_argument("--preview", default=None, help="directory for a plan view and stills")
    p.add_argument("--puppets", action="store_true", help="leave the MakeHuman people out")
    p.add_argument("--force", action="store_true", help="save even if two players overlap")
    args = p.parse_args(argv)
    build(people=not args.puppets)
    co.cast = cast                                           # the overlap check: this piece's players only
    bad = co.check()
    if args.preview:
        preview(args.preview)
    if bad and not args.force:
        sys.exit(f"[brandenburg] {len(bad)} pairs of players overlap (see above): not saved. Move them in LAYOUT.")
    out = str((REPO_DIR / args.out).resolve()) if not Path(args.out).is_absolute() else args.out
    import concert_camera_panel as ccp                       # the sidebar's list of cameras, kept in the file
    txt = bpy.data.texts.get(ccp.TEXT_NAME) or bpy.data.texts.new(ccp.TEXT_NAME)
    txt.clear(); txt.write((REPO_DIR / "concert_camera_panel.py").read_text()); txt.use_module = True
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=out, copy=True)
    print(f"[brandenburg] saved {out}")


if __name__ == "__main__":
    main()
