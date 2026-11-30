#!/usr/bin/env python3
"""
concert_orchestra.py - the full orchestra, more of it and closer together, in the Alcorcón hall.

    blender --background Alcorcon_Hall.blend --python concert_orchestra.py -- --out Alcorcon_Orchestra.blend
    blender --background Alcorcon_Hall.blend --python concert_orchestra.py -- --out Alcorcon_Orchestra.blend \
        --preview /tmp/orch_stills            # also a plan view and a still from the wide camera (EEVEE)
    blender --background Alcorcon_Orchestra.blend --python concert_orchestra.py -- --check    # overlaps only

Alcorcon_Hall.blend (concert_hall.py: Concert_Stage.blend's players inside the Teatro Buero Vallejo) is not
changed. The new file has:

  * second desks - Violin 2, Cello 2, Flute 2, Trumpet 2 (SECOND below): each a copy of the first player's
    rig, bow, stool, close-up camera and special light (concert_restage.clone_player), with a body of its
    own (concert_poses.PLAYERS / KIND, concert_faces.STYLES). At render time the desks of a section share
    the part (concert_stage.SECTIONS, share_part): divisi when the part has several notes at once, unison
    when it has one;
  * everyone moved in toward the middle (LAYOUT below), the outer players by most;
  * group cameras re-framed for the new places and the new players, and the cast written to "Stage
    Controls" ensemble_json, which concert_stage.py reads - so the farm renders it with the usual command
    and BLEND=Alcorcon_Orchestra.blend.

check() measures the plan-view gap between every pair of players - body, arms, instrument, bow, stool,
stand and amp, as a convex outline - and the build stops if any two are closer than MIN_GAP.

To add a desk: a PLAYERS/KIND entry in concert_poses.py, a STYLES entry in concert_faces.py, SECTIONS,
PLAYER_CAMS and SPECIAL_LIGHT entries in concert_stage.py, and a line in SECOND and LAYOUT here.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

REPO_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_DIR))
import concert_stagekit as sk          # noqa: E402
import concert_poses as cp             # noqa: E402
import concert_restage as rs           # noqa: E402
import concert_cameras as cc           # noqa: E402
import concert_stage as cs             # noqa: E402
import concert_recital as cr           # noqa: E402
import concert_audience as ca          # noqa: E402
import concert_people as cpe           # noqa: E402

# second desk -> (the player copied, {that player's camera: the copy's name})
SECOND = {
    "Violin 2": ("Violin", {"Cam 12 Violin Close": "Cam 75 Violin 2 Close"}),
    "Cello 2": ("Cello", {"Cam 13 Cello Close": "Cam 76 Cello 2 Close"}),
    "Flute 2": ("Flute", {"Cam 28 Flute (second row)": "Cam 77 Flute 2 (second row)"}),
    "Trumpet 2": ("Trumpet", {"Cam 22 Trumpet Hands": "Cam 78 Trumpet 2 Hands"}),
    "Oboe 2": ("Oboe", {"Cam 34 Oboe Player": "Cam 81 Oboe 2 Player", "Cam 7 Oboe Keys": "Cam 82 Oboe 2 Keys"}),
    "Clarinet 2": ("Clarinet", {}),
    "Bassoon 2": ("Bassoon", {"Cam 23 Bassoon Close": "Cam 83 Bassoon 2 Close"}),
}
# Where everyone stands or sits: (x, y); the height stays (0 on the deck, 0.5 on the riser). The audience
# looks along +y and +x is their right. Players not listed stay where Concert_Stage.blend has them.
LAYOUT = {
    # front row
    "Finger Piano 2": (-4.75, -1.60), "Violin": (-3.45, -1.25), "Violin 2": (-2.30, -1.40),
    "Oboe 2": (2.35, -1.20), "Finger Piano": (3.95, -1.60),
    # second row
    "Cello": (-4.55, 0.25), "Cello 2": (-3.35, 0.45), "French Horn": (-2.15, 0.55),
    # copies of riser players, down on the deck (a third number is the floor they stand on)
    "Bassoon 2": (-0.80, 0.10, 0.0), "Clarinet 2": (0.55, 0.45, 0.0),
    "Flute": (1.80, 0.40), "Flute 2": (2.95, 0.30), "Bass Finger Piano": (4.45, 0.05),
    # beside the riser
    "Tuba": (-5.80, 1.60), "Baritone Flying V": (5.80, 1.60),
    # the riser's front edge
    "Trumpet": (-1.45, 1.93), "Trumpet 2": (-0.45, 1.93), "Clarinet": (0.80, 1.93),
}
MIN_GAP = 0.05          # metres between two players' outlines, plan view

# what concert_restage does not yet list for the players moved or copied here
OWNED = {"Cello": ["Cello Bow", "Stool - Cello"], "Flute": [],
         "Bass Finger Piano": ["Bass Finger Piano Stand", "Stool - Bass Finger Piano",
                               "Stool Footring - Bass Finger Piano", "Pignose Amp - Bass Finger Piano",
                               "Cable - Bass Finger Piano", "Cable - Bass Finger Piano Plugs"],
         "Tuba": ["Tuba Rest", "Stool - Tuba"],
         "Violin 2": ["Violin 2 Bow"], "Cello 2": ["Cello 2 Bow", "Stool - Cello 2"], "Flute 2": [], "Trumpet 2": [],
         "Bassoon": ["Bassoon Seat Strap", "Stool - Bassoon"], "Oboe 2": [], "Clarinet 2": [],
         "Bassoon 2": ["Bassoon 2 Seat Strap", "Stool - Bassoon 2"]}
CAMS = {"Bassoon": ["Cam 23 Bassoon Close"], "Cello": ["Cam 13 Cello Close"], "Flute": ["Cam 28 Flute (second row)"],
        "Bass Finger Piano": ["Cam 16 Bass Finger Piano (player view)", "Cam 19 Bass Finger Piano Overhead",
                              "Cam 30 Bass Finger Piano Hands (front)"]}
GROUP_CAMS = {
    "Cam 40 Strings (violins, viola, cellos)": (("Violin", "Violin 2", "Viola", "Cello", "Cello 2"), -14, 13, 35),
    "Cam 41 Centre (horn, viola, oboes, second-row winds)":
        (("French Horn", "Viola", "Oboe", "Oboe 2", "Bassoon 2", "Clarinet 2", "Flute"), 0, 14, 35),
    "Cam 42 Front Right (oboes, flutes, finger piano, bass finger piano)":
        (("Oboe", "Oboe 2", "Flute", "Flute 2", "Finger Piano", "Bass Finger Piano"), 18, 12, 35),
    "Cam 43 Riser (trumpets, clarinet, vibraphone, trombone, bassoon)":
        (("Trumpet", "Trumpet 2", "Clarinet", "Vibraphone", "Trombone", "Bassoon"), 0, 24, 40),
    "Cam 44 Low Brass (tuba, marimba 2, trombone, horn)": (("Tuba", "Marimba 2", "Trombone", "French Horn"), -32, 20, 35),
    "Cam 45 Bass Side (marimba, bassoon, baritone, bass finger piano)":
        (("Marimba", "Bassoon", "Baritone Flying V", "Bass Finger Piano"), 32, 20, 35),
    "Cam 46 Riser Right (clarinet, bassoon, marimba)": (("Clarinet", "Bassoon", "Marimba"), 15, 26, 40),
    "Cam 47 Mallets (marimba 2, vibraphone, marimba)": (("Marimba 2", "Vibraphone", "Marimba"), 0, 28, 35),
    "Cam 48 Low End (finger piano 2, cellos, tuba)": (("Finger Piano 2", "Cello", "Cello 2", "Tuba"), -40, 14, 35),
    "Cam 49 Riser Left (trumpets, trombone, marimba 2)": (("Trumpet", "Trumpet 2", "Trombone", "Marimba 2"), -15, 26, 40),
    "Cam 79 Violins (violin, violin 2)": (("Violin", "Violin 2"), -8, 10, 50),
    "Cam 80 Flutes (flute, flute 2)": (("Flute", "Flute 2"), 10, 12, 50),
    "Cam 84 Oboes (oboe, oboe 2)": (("Oboe", "Oboe 2"), 8, 10, 50),
    "Cam 85 Clarinet 2": (("Bassoon 2", "Clarinet 2"), 0, 12, 50),
}


# The house cameras of a recital (concert_recital.STILL_CAMS / PAN_CAMS, same names), framed on the orchestra:
# name -> (location, target, lens), and for a pan (location, target at the start, at the end, lens).
RECITAL_CAMS = {
    "still": {"Cam 71 Pianist over the Heads": ((-2.0, -12.6, 1.30), (0.0, 0.8, 1.7), 30),
              # the two cameras on the apron stand where the audience's picture was taken, and at its mirror
              # image (concert_audience.PLATE_POS): they see the picture, not the patrons
              "Cam 72 House from Stage Left": ((5.3, -4.25, 2.2), (-2.5, -11.0, 0.6), 26)},
    "pan": {"Cam 73 Pan Pianist to House": ((-5.3, -4.25, 2.2), (1.0, 0.6, 1.3), (-0.2, -7.8, 0.6), 30),
            # from the back corner of the stage, over the riser: from its place in the house (the piano
            # recital's) it looked across the patrons from the side and behind, where they are plain figures
            "Cam 74 Pan House to Pianist": ((6.4, 3.4, 3.5), (-3.0, -13.0, 0.6), (0.0, 0.2, 1.3), 28)},
}


# The stage house of the hall (concert_hall.py): the proscenium opening and the walls and ceiling behind it.
# A camera has to stand inside the house or look in through the opening.
PROSC_Y, PROSC_HALF, PROSC_TOP = -4.0, 7.5, 8.0      # the curtain line, just upstage of the piers
HOUSE_HALF, HOUSE_TOP = 10.35, 9.45
PROSC_MARGIN = 1.6          # clear of the opening's edge: the open curtain is gathered just inside it
PROSC_DEPTH = 0.4           # a camera this far upstage of the curtain line is inside the house
# Cameras that the hall or the closer seating blocked (concert_stills.py's report): name -> what to change.
#   "loc": absolute; "from": the player whose place (x, y) "off" is added to, so the camera follows a
#   change of LAYOUT; "lens"; "target_up": the target raised by this much.
CAM_PLACE = {
    "Cam 3 Overhead": dict(loc=(0.0, -1.2, 9.0), lens=19),                      # was above the stage ceiling
    "Cam 8 Stage Right Side": dict(loc=(9.6, -1.5, 2.6), lens=26),              # was outside the stage wall
    # the cellos sit behind the violins now: from the side, past the people in front
    "Cam 13 Cello Close": {"from": "Cello", "off": (0.50, -1.15, 1.2), "lens": 26, "target_up": 0.12},
    "Cam 76 Cello 2 Close": {"from": "Cello 2", "off": (0.50, -1.15, 1.2), "lens": 26, "target_up": 0.12},
    # the mallet players from the side: people are taller than the puppets were, and lost their heads
    "Cam 33 Marimba Player (side, full figure)": dict(target_up=0.45),
    "Cam 36 Marimba 2 Player (side, full figure)": dict(target_up=0.45),
    "Cam 18 Flying V & Amp": {"from": "Baritone Flying V", "off": (-0.35, -2.5, 1.55), "lens": 30, "target_up": 0.2},
    "Cam 26 French Horn": dict(target_up=0.18),
    # the violins are under the chin now, 6 cm higher: the close-ups take in the whole head
    "Cam 12 Violin Close": dict(lens=38, target_up=0.07),
    "Cam 75 Violin 2 Close": dict(lens=38, target_up=0.07),
}


def place_cams():
    """CAM_PLACE, and every group camera that looks in from the house turned toward the middle until it
    sees all its players through the proscenium opening (at -32 degrees the low brass camera stood behind
    the pier and filmed brick)."""
    for name, spec in CAM_PLACE.items():
        cam = bpy.data.objects.get(name)
        if cam is None:
            continue
        if "loc" in spec:
            cam.location = spec["loc"]
        if "from" in spec:
            x, y, _z = sk.LAYOUT[spec["from"]]["pos"]
            cam.location = (x + spec["off"][0], y + spec["off"][1], spec["off"][2])
        if "lens" in spec:
            cam.data.lens = spec["lens"]
        tgt = bpy.data.objects.get(name + " Target")
        if tgt is not None and spec.get("target_up"):
            tgt.location.z += spec["target_up"]
    for name, (players, az, el, lens) in GROUP_CAMS.items():
        pts = [p for key in players for p in cc._player_points(key)]
        cam, tgt = bpy.data.objects[name], bpy.data.objects[name + " Target"]
        a, step, found = az, (-2.0 if az > 0 else 2.0), None
        while found is None:
            for ln in [lens] + [v for v in GROUP_WIDER if v < lens]:      # nearer with a wider lens, before turning
                loc, tloc = cc._fit(pts, a, el, ln)
                cam.location, tgt.location, cam.data.lens = loc, tloc, ln
                if _through_opening(Vector(loc), pts) and _frame_clear(cam) <= FRAME_CLEAR:
                    found = ln
                    break
            if found is None:
                if abs(a) < 2.0:
                    found = lens
                    cam.location, tgt.location = cc._fit(pts, a, el, lens)
                    cam.data.lens = lens
                    print(f"[orchestra] {name}: no clear view found; left facing the stage square on")
                    break
                a += step
        if a != az or found != lens:
            print(f"[orchestra] {name}: {az:g} degrees, {lens:g} mm -> {a:g} degrees, {found:g} mm, to see past "
                  f"the proscenium and the curtain")


GROUP_WIDER = (28, 24)      # lenses (mm) a group camera may use to come nearer, inside the curtain line
FRAME_CLEAR = 0.01          # the share of a group camera's picture the curtain, the piers or the house may take


def _frame_clear(cam, nx=24, ny=14):
    """The share of the camera's picture in which the first thing seen is on the house side of the curtain
    line (the curtain, gathered at the sides; the piers, the valance, the walls of the house)."""
    scene = bpy.data.scenes["Concert Stage"]
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    M = cam.matrix_world
    o = M.translation
    fr = [M @ v for v in cam.data.view_frame(scene=scene)]   # top right, bottom right, bottom left, top left
    tr, br, bl, tl = fr
    bad = 0
    for j in range(ny):
        for i in range(nx):
            u, v = (i + 0.5) / nx, (j + 0.5) / ny
            d = (tl.lerp(tr, u).lerp(bl.lerp(br, u), v) - o).normalized()
            hit, loc, _n, _i, ob, _m = scene.ray_cast(dg, o + d * 0.05, d)
            if hit and loc.y < PROSC_Y + 0.6 and not ob.hide_render:
                bad += 1
    return bad / (nx * ny)


def _through_opening(loc, pts):
    """A camera inside the stage house, or one in the hall whose lines to all the points pass through the
    proscenium opening."""
    if loc.y >= PROSC_Y + PROSC_DEPTH:
        return abs(loc.x) < HOUSE_HALF - 0.3 and loc.z < HOUSE_TOP - 0.3
    for p in pts:
        p = Vector(p)
        if p.y <= loc.y:
            continue
        c = loc.lerp(p, (PROSC_Y - loc.y) / (p.y - loc.y))
        if abs(c.x) > PROSC_HALF - PROSC_MARGIN or c.z > PROSC_TOP - 0.3:
            return False
    return True


def dress_hall():
    """The recital's house curtain, audience and house cameras (concert_recital.build), so a piece with a
    .recital.json (make_recital.py) plays here as the piano recitals do: title on the closed curtain,
    applause as it parts, looks at the house, applause and the curtain at the end."""
    bpy.data.objects["Stage Controls"]["recital_cams_json"] = json.dumps(RECITAL_CAMS)
    if not cr.has_stage():
        cr.build()
    else:
        cr.cameras()
    cr.set_curtain(1.0)
    if ca.PLATE.is_file():
        ca.hang(ca.PLATE)
    else:
        print(f"[orchestra] no {ca.PLATE}: the cameras on the stage will see the patrons (see concert_audience.py)")


def tuba_rest(key="Tuba"):
    """A tuba rest: a post on a round foot with a padded cradle under the bottom bow. The instrument's
    body hangs a forearm's length in front of the mouthpiece, beyond the knees of a person sitting with
    their lips on it - without the rest it was held up by nothing."""
    import bmesh
    rig = bpy.data.objects.get(key)
    if rig is None:
        return
    old = bpy.data.objects.get(f"{key} Rest")
    if old:
        bpy.data.objects.remove(old, do_unlink=True)
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ v.co for o in rig.children_recursive if o.type == 'MESH' and not o.hide_render
           for v in o.data.vertices]
    if not pts:
        return
    low = min(p.z for p in pts)
    near = [p for p in pts if p.z < low + 0.02]
    c = sum(near, Vector()) / len(near)
    floor = sk.LAYOUT[key]["pos"][2]
    top = low - 0.004
    bm = bmesh.new()

    def disc(z0, z1, r0, r1, mat):
        g = bmesh.ops.create_cone(bm, cap_ends=True, segments=24, radius1=r0, radius2=r1, depth=z1 - z0)
        for v in g["verts"]:
            v.co += Vector((c.x, c.y, (z0 + z1) / 2))
            for f_ in v.link_faces:
                f_.material_index = mat

    disc(floor, floor + 0.012, 0.15, 0.14, 0)                 # the foot
    disc(floor + 0.012, top - 0.03, 0.013, 0.011, 0)          # the post
    disc(top - 0.03, top - 0.012, 0.03, 0.07, 0)              # the cradle's cup
    disc(top - 0.012, top, 0.072, 0.066, 1)                   # its pad
    me = bpy.data.meshes.new(f"{key} Rest")
    bm.to_mesh(me); bm.free()
    for name, col, rough, metal in (("Tuba Rest Steel", (0.03, 0.03, 0.035), 0.35, 1.0), ("Tuba Rest Pad", (0.012, 0.012, 0.012), 0.9, 0.0)):
        m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = (*col, 1); b.inputs["Roughness"].default_value = rough
        b.inputs["Metallic"].default_value = metal
        me.materials.append(m)
    ob = bpy.data.objects.new(f"{key} Rest", me)
    (rig.users_collection[0] if rig.users_collection else bpy.context.scene.collection).objects.link(ob)
    print(f"[orchestra] {key} rest: {top - floor:.2f} m high at {c.x:+.2f}, {c.y:+.2f}")


def _tables():
    for k, v in OWNED.items():
        rs.OWNED.setdefault(k, v)
    for k, v in CAMS.items():
        rs.CAMS.setdefault(k, v)
    for dst, (_src, cams) in SECOND.items():
        rs.CAMS[dst] = list(cams.values())
    rs.LIGHTS.update({k: v for k, v in cs.SPECIAL_LIGHT.items() if k != "Piano"})


def cast():
    """The players on this stage, in concert_poses.PLAYERS' order."""
    return [k for k in cp.PLAYERS if k in sk.LAYOUT and bpy.data.objects.get(k) is not None]


# ─────────────────────────────── second desks ───────────────────────────────
def add_second(dst):
    src, cams = SECOND[dst]
    z = LAYOUT[dst][2] if len(LAYOUT[dst]) > 2 else sk.LAYOUT[src]["pos"][2]
    pos = (*LAYOUT[dst][:2], z)
    T = rs.player_transform(src, pos)
    mapping = rs.clone_player(src, dst, pos, cam_names=cams, light_name=cs.SPECIAL_LIGHT[dst])
    for ob, new in mapping.items():
        if "rest_matrix" in new:                              # a wind rig's at-the-lips matrix (cp.lower_instrument)
            rs._carry_rest(new, T)
        if " Live String " in new.name:                       # re-shaped every frame: each desk needs its own mesh
            new.data = ob.data.copy()
    rs.hang_light(dst)
    print(f"[orchestra] {dst}: a copy of {src} at {pos[0]:+.2f}, {pos[1]:+.2f} ({len(mapping)} objects)")


# ─────────────────────────────── overlaps ───────────────────────────────
def _hull(pts):
    pts = sorted(set((round(x, 4), round(y, 4)) for x, y in pts))
    if len(pts) < 3:
        return pts
    cross = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, hi = [], []
    for p in pts:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    for p in reversed(pts):
        while len(hi) >= 2 and cross(hi[-2], hi[-1], p) <= 0:
            hi.pop()
        hi.append(p)
    return lo[:-1] + hi[:-1]


def _gap(A, B):
    """Distance between two convex outlines; negative (how deep) when they overlap."""
    best = -1e9
    for P, Q in ((A, B), (B, A)):
        for i in range(len(P)):
            ax, ay = P[i]; bx, by = P[(i + 1) % len(P)]
            nx, ny = by - ay, ax - bx
            L = math.hypot(nx, ny)
            if L < 1e-9:
                continue
            nx, ny = nx / L, ny / L
            best = max(best, min((x - ax) * nx + (y - ay) * ny for x, y in Q))
    return best


def footprint(key):
    """The player in plan: the convex outline of the body, arms, instrument and everything they own."""
    obs = [o for o in bpy.data.objects if o.name == cp.body_name(key) or o.name.startswith(cp.body_name(key) + " ")]
    rig = bpy.data.objects[key]
    obs += [rig] + list(rig.children_recursive)
    obs += [bpy.data.objects[n] for n in rs.OWNED.get(key, []) if n in bpy.data.objects and not n.startswith("Cable")]
    obs += [o for o in bpy.data.objects if o.name.startswith(f"{key} Mallet ")]
    pts = []
    for o in obs:
        if o.type not in ('MESH', 'CURVE') or o.hide_render:
            continue
        pts += [(p.x, p.y) for p in (o.matrix_world @ Vector(c) for c in o.bound_box)]
    return _hull(pts)


def check(verbose=True):
    """[(gap, a, b)] for every pair of players closer than MIN_GAP in plan (riser and deck alike)."""
    bpy.context.view_layer.update()
    keys = cast()
    hull = {k: footprint(k) for k in keys}
    near, bad = [], []
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            g = _gap(hull[a], hull[b])
            if g < 0.40:
                near.append((g, a, b))
            if g < MIN_GAP:
                bad.append((g, a, b))
    if verbose:
        for g, a, b in sorted(near):
            print(f"[orchestra] {'OVERLAP' if g < MIN_GAP else 'gap    '} {g * 100:6.1f} cm  {a} / {b}")
        xs = [x for h in hull.values() for x, _y in h]
        print(f"[orchestra] {len(keys)} players, {min(xs):+.2f} .. {max(xs):+.2f} m across")
    return bad


# ─────────────────────────────── build ───────────────────────────────
def build():
    cp.load_layout()
    _tables()
    for dst in SECOND:
        if bpy.data.objects.get(dst) is None:
            add_second(dst)
    import concert_tuba
    concert_tuba.rebuild()
    moved = list(SECOND)
    for key, xy in LAYOUT.items():
        if key in SECOND:
            continue
        x, y = xy[:2]
        z = xy[2] if len(xy) > 2 else sk.LAYOUT[key]["pos"][2]
        if (Vector(sk.LAYOUT[key]["pos"]) - Vector((x, y, z))).length > 1e-4:
            rs.move_player(key, (x, y, z), rebuild=False)
            moved.append(key)
    rs.rebuild_players(moved)
    for dst in SECOND:
        if cp.kind(dst) in ("Violin", "Cello"):
            cp.build_bow(f"{dst} Bow", 0.715 if cp.kind(dst) == "Cello" else 0.745, sk.coll("Strings (bowed)"))
    bpy.context.view_layer.update()
    for key in cast():
        cp.pose(key)
    bpy.context.view_layer.update()
    cc.GROUP_CAMS = dict(GROUP_CAMS)
    for ob in [o for o in bpy.data.objects if o.type == 'CAMERA' and o.name[:7] in ("Cam 79 ", "Cam 80 ", "Cam 84 ", "Cam 85 ")]:
        bpy.data.objects.remove(ob)
    cc.build_group_cams()
    place_cams()
    players = cast()
    ens = {
        "players": players,
        "player_cams": {k: [c for c in cs.PLAYER_CAMS.get(k, []) if c in bpy.data.objects] for k in players},
        "group_cams": {name: [list(pl), az, el, lens] for name, (pl, az, el, lens) in GROUP_CAMS.items()},
        "wide_cams": [c for c in cs.WIDE_CAMS if c in bpy.data.objects],
        "dolly_cams": list(cc.DOLLY_CAMS),
    }
    ens["player_cams"] = {k: v for k, v in ens["player_cams"].items() if v}
    bpy.data.objects["Stage Controls"]["ensemble_json"] = json.dumps(ens)
    print(f"[orchestra] {len(players)} players; moved or new: {', '.join(moved)}")
    dress_hall()
    if cpe.PEOPLE.is_file():                                  # MakeHuman people over the puppets (concert_people.py)
        cpe.seat(cpe.PEOPLE)
    else:
        print(f"[orchestra] no {cpe.PEOPLE.name}: the puppets play (see concert_people.py)")
    tuba_rest()


def preview(out_dir):
    """A plan view (orthographic, the hall hidden) and the wide shot, EEVEE."""
    sc = bpy.context.scene
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    sc.render.resolution_x, sc.render.resolution_y = 1600, 900
    cam = bpy.data.objects.new("Orchestra Plan", bpy.data.cameras.new("Orchestra Plan"))
    sc.collection.objects.link(cam)
    cam.data.type, cam.data.ortho_scale = 'ORTHO', 15.0
    cam.location, cam.rotation_euler = (0.0, 0.8, 6.5), (0.0, 0.0, 0.0)
    cam.data.clip_end = 20.0
    hall = bpy.data.collections.get("Hall")
    hidden = [o for o in (hall.all_objects if hall else []) if not o.hide_render]
    for o in hidden:
        o.hide_render = True
    shots = [("plan", cam)] + [(n.split(" ", 2)[1], bpy.data.objects[n]) for n in
                               ("Cam 1 Audience Wide", "Cam 40 Strings (violins, viola, cellos)",
                                "Cam 41 Centre (horn, viola, oboes, second-row winds)",
                                "Cam 43 Riser (trumpets, clarinet, vibraphone, trombone, bassoon)")
                               if n in bpy.data.objects]
    for i, (tag, c) in enumerate(shots):
        if i == 1:
            for o in hidden:
                o.hide_render = False
        sc.camera = c
        sc.render.filepath = str(Path(out_dir) / f"orchestra_{tag}.png")
        bpy.ops.render.render(write_still=True)
        print(f"[orchestra] {sc.render.filepath}")
    bpy.data.objects.remove(cam)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="Alcorcon_Orchestra.blend")
    p.add_argument("--preview", default=None, help="directory for a plan view and stills")
    p.add_argument("--check", action="store_true", help="only measure the gaps between the players of the open file")
    p.add_argument("--force", action="store_true", help="save even if two players overlap")
    args = p.parse_args(argv)
    if args.check:
        cp.load_layout(); _tables()
        sys.exit(1 if check() else 0)
    build()
    bad = check()
    if args.preview:
        preview(args.preview)
    if bad and not args.force:
        sys.exit(f"[orchestra] {len(bad)} pairs of players overlap (see above): not saved. Move them in LAYOUT.")
    out = str((REPO_DIR / args.out).resolve()) if not Path(args.out).is_absolute() else args.out
    bpy.ops.wm.save_as_mainfile(filepath=out, copy=True)
    print(f"[orchestra] saved {out}")


if __name__ == "__main__":
    main()
