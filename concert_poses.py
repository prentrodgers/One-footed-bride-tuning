"""
concert_poses.py - players for Concert_Stage.blend, posed by musical state.

Each musician is a static BODY mesh (torso, head, legs, shoulders) plus two
PUPPET arms: upper arm, forearm, wrist, palm, four three-joint fingers and a
thumb, every piece its own object sharing a handful of unit meshes. Posing a
player is then just setting ~76 object matrices (microseconds), where
rebuilding a musician mesh costs ~0.6 s - far too slow to do per frame on the
render farm.

The per-instrument functions below (hands_<instrument>) turn a musical state
(frets and strings, bow position, keys down, mallet targets, slide position)
into hand targets {kc, tips[4], thumb, optional wrist/elbow} in world space,
exactly as the stage was hand-posed over Blender MCP. With no state they give
that rest pose.

Used two ways:
  * interactively (Blender MCP):  build_all() converts the musicians to puppets
  * per frame (concert_stage.py): pose(key, state) moves one player
"""
import json
import math

import bmesh
import bpy
from mathutils import Matrix, Vector

import concert_stagekit as sk
import concert_faces as cf

UP = Vector((0, 0, 1))
UA, FA = 0.30, 0.28          # upper arm, forearm (adult proportions)
PROTRACT = 0.05              # how far a shoulder may come forward to reach

# player key -> (musician index, lean, knee_spread)
PLAYERS = {
    "Baritone Flying V": (0, 0.05, 0.04), "Violin": (1, 0.0, 0.04), "Finger Piano": (2, 0.10, 0.08),
    "Bass Finger Piano": (3, 0.10, 0.08), "Flute": (4, 0.0, 0.04), "Clarinet": (5, 0.0, 0.04),
    "Oboe": (6, 0.0, 0.04), "Marimba": (7, 0.07, 0.04), "Cello": (8, 0.12, 0.15),   # cellist leans over the strings
    "Trumpet": (9, 0.0, 0.04),
    "Tuba": (10, 0.02, 0.10), "Bassoon": (11, 0.02, 0.20), "Viola": (12, 0.0, 0.04), "French Horn": (13, 0.03, 0.04),
    "Trombone": (14, 0.0, 0.04), "Vibraphone": (15, 0.05, 0.04),
    # second players, splitting a voice by stereo position (concert_stage.SPLIT): stage right
    "Marimba 2": (16, 0.07, 0.04), "Finger Piano 2": (17, 0.10, 0.08),
    # the grand piano (concert_piano.py): seated side-on to the house, facing the layout's "facing"
    "Piano": (18, 0.08, 0.10),
    # second desks (concert_orchestra.py): copies of a player's rig, sharing that player's part
    # (concert_stage.SECTIONS). KIND, below, says whose copy each is.
    "Violin 2": (19, 0.0, 0.04), "Cello 2": (20, 0.12, 0.15), "Flute 2": (21, 0.0, 0.04), "Trumpet 2": (22, 0.0, 0.04),
    "Oboe 2": (23, 0.0, 0.04), "Clarinet 2": (24, 0.0, 0.04), "Bassoon 2": (25, 0.02, 0.20),
    # the Brandenburg stage (concert_brandenburg.py): a third violinist, a recorder (a clarinettist's hands
    # on a recorder), a double bass (a cellist's on a bigger instrument) and a harpsichord (a pianist's)
    "Violin 3": (26, 0.0, 0.04), "Recorder": (27, 0.0, 0.04), "Double Bass": (28, 0.10, 0.15),
    "Harpsichord": (29, 0.08, 0.10),
    # its ripieno desks: two violins to a part, four violas
    "Violin 4": (30, 0.0, 0.04), "Violin 5": (31, 0.0, 0.04),
    "Viola 2": (32, 0.0, 0.04), "Viola 3": (33, 0.0, 0.04), "Viola 4": (34, 0.0, 0.04),
}
# A second desk -> the player it copies. Every table in these modules that is keyed by player (a dict, a
# set or a tuple of names) gets the copy's name beside the original's by alias_tables(), so a second desk
# is built, posed and filmed by the code written for the first; kind(key) is for the few places that
# compare a name outright.
KIND = {"Violin 2": "Violin", "Cello 2": "Cello", "Flute 2": "Flute", "Trumpet 2": "Trumpet",
        "Oboe 2": "Oboe", "Clarinet 2": "Clarinet", "Bassoon 2": "Bassoon",
        "Violin 3": "Violin", "Recorder": "Clarinet", "Double Bass": "Cello", "Harpsichord": "Piano",
        "Violin 4": "Violin", "Violin 5": "Violin", "Viola 2": "Viola", "Viola 3": "Viola", "Viola 4": "Viola"}
NO_ALIAS = {"PLAYERS", "KIND", "HANDS", "LAYOUT", "PLAYER_CAMS", "SPECIAL_LIGHT", "STYLES", "SECTIONS"}


def kind(key):
    return KIND.get(key, key)


def alias_tables(ns):
    """Give every player-keyed dict, set and tuple of names in the namespace `ns` (a module's globals)
    an entry for each second desk, the same as the player it copies."""
    for name, val in list(ns.items()):
        if name in NO_ALIAS or name.startswith("__"):
            continue
        for dst, src in KIND.items():
            if isinstance(val, dict) and src in val and dst not in val:
                val[dst] = val[src]
            elif isinstance(val, set) and src in val:
                val.add(dst)
            elif isinstance(val, tuple) and src in val and dst not in val and all(isinstance(x, str) for x in val):
                val = ns[name] = val + (dst,)


def load_layout():
    ctrl = bpy.data.objects["Stage Controls"]
    sk.LAYOUT = json.loads(ctrl["layout_json"])
    return sk.LAYOUT


def body_name(key):
    return f"Musician {PLAYERS[key][0] + 1} - {key}"


def frame(key):
    return sk.frame_for(key)


def shoulders(key):
    p, f, l, up = frame(key)
    idx, lean, _ = PLAYERS[key]
    seated = sk.LAYOUT[key]["seated"]
    pel = p + UP * (0.53 if seated else 0.96) + (f * 0.02 if seated else Vector())
    neckb = pel + UP * ((0.50 if seated else 0.47) + 0.04) + f * lean
    return {"L": neckb - UP * 0.05 + l * 0.19, "R": neckb - UP * 0.05 - l * 0.19}


def _mats(i):
    return [sk.mat(f"Skin {i}", sk.SKINS[i % 12], rough=0.45), sk.mat(f"Shirt {i}", sk.SHIRTS[i % 12], rough=0.75),
            sk.mat("Concert Black Cloth", (0.03, 0.03, 0.035), rough=0.85), sk.mat("Shoe Leather", (0.015, 0.012, 0.01), rough=0.35),
            sk.mat(f"Hair {i}", sk.HAIRS[i % 12], rough=0.55), sk.mat("Eye Dark", (0.01, 0.01, 0.01), rough=0.2),
            sk.mat("Fingernail", (0.86, 0.62, 0.58), rough=0.3, coat=0.4)]


# ─────────────────────────────── body ───────────────────────────────
def head_frame(key):
    """(head centre, right, forward) exactly as build_body places the head, in the body mesh's space."""
    idx, lean, _ = PLAYERS[key]
    p, f, l, up = frame(key)
    seated = sk.LAYOUT[key]["seated"]
    pel = p + UP * (0.53 if seated else 0.96) + (f * 0.02 if seated else Vector())
    neckb = pel + UP * ((0.50 if seated else 0.47) + 0.04) + f * lean
    return neckb + UP * 0.155 + f * (0.01 + lean * 0.5), -l, f


def build_body(key, leg_style="normal"):
    """Torso, head, legs and shoulder caps - everything that does not move while playing."""
    idx, lean, knee_spread = PLAYERS[key]
    p, f, l, up = frame(key); right = -l
    seated = sk.LAYOUT[key]["seated"]
    B = sk.Builder()
    Rb = Matrix((right, f, UP)).transposed().to_4x4()
    pel = p + UP * (0.53 if seated else 0.96) + (f * 0.02 if seated else Vector())
    neckb = pel + UP * ((0.50 if seated else 0.47) + 0.04) + f * lean
    axis = (neckb - pel).normalized()
    Rt = Matrix((right, axis.cross(right).normalized(), axis)).transposed().to_4x4()
    # Torso: a lofted shape, fullest at the chest and narrowest at the waist - the old single ellipsoid
    # was deepest at the stomach and gave everyone a belly. Trousers from the belt down, shirt above.
    fwd = axis.cross(right).normalized()
    Lt = (neckb - pel).length
    bm = B.bm
    bm.verts.index_update()
    breath = []                                     # (vertex, position with a full breath)
    rings = []
    for s, a, b, o in TORSO_PROFILE:
        c = pel + axis * (s * Lt) + fwd * o
        w = math.exp(-((s - 0.40) / 0.14) ** 2)     # the diaphragm and abdomen swell, the chest barely
        ring = []
        for k in range(TORSO_SEG):
            th = 2 * math.pi * k / TORSO_SEG
            cs, sn = math.cos(th), math.sin(th)
            v = bm.verts.new(c + right * (a * cs) + fwd * (b * sn))
            ring.append(v)
            breath.append((v, c + right * (a * (1 + BREATH_SIDE * w) * cs)
                           + fwd * (b * sn * (1 + BREATH_DEPTH * w * max(0.0, sn) ** 0.7 + BREATH_SIDE * 0.8 * w))))
        rings.append((s, ring))
    for (s0, r0), (s1, r1) in zip(rings[:-1], rings[1:]):
        for k in range(TORSO_SEG):
            fc = bm.faces.new((r0[k], r0[(k + 1) % TORSO_SEG], r1[(k + 1) % TORSO_SEG], r1[k]))
            fc.material_index = 2 if s0 < BELT_S else 1
    bm.faces.new(list(reversed(rings[0][1]))).material_index = 2
    bm.faces.new(rings[-1][1]).material_index = 1
    # belt
    a_b, b_b = _profile_at(BELT_S)
    cb = pel + axis * (BELT_S * Lt)
    band = [[bm.verts.new(cb + axis * dz + right * ((a_b + 0.005) * math.cos(2 * math.pi * k / 48)) + fwd * ((b_b + 0.005) * math.sin(2 * math.pi * k / 48)))
             for k in range(48)] for dz in (-0.017, 0.017)]
    for k in range(48):                      # a smooth 3.4 cm leather band
        bm.faces.new((band[0][k], band[0][(k + 1) % 48], band[1][(k + 1) % 48], band[1][k])).material_index = 3
    B.box(cb + fwd * (b_b + 0.010), (0.045, 0.006, 0.030), mi=6, rot=Rt)          # buckle
    # seat of the trousers, rounding the bottom of the torso into the hips
    B.sphere(pel - UP * 0.015, 1.0, mi=2, scale=(0.168, 0.118, 0.105), rot=Rb, seg=20, rings=10)
    head = neckb + UP * 0.155 + f * (0.01 + lean * 0.5)
    # The neck and head (face, hair, glasses, cap) are their own object, a child of the body, so they can
    # turn and nod (pose_head). Built in the body's own space, so the skin's face map lines up exactly.
    HB = sk.Builder()
    HB.cyl(neckb - UP * 0.02, head - UP * 0.075 - f * 0.012, 0.050, mi=0, seg=16, r2=0.046)
    cf.build_head(HB, head, right, f, key, idx)
    # Shoulder girdle. The torso ellipsoid narrows toward its top, so a lone ball at each shoulder
    # floated outside it with a gap underneath. Instead: a broad upper chest, a trapezius slope from
    # the neck out to each shoulder, and a deltoid cap over the joint. The cap is bigger than the upper
    # arm (0.047) so the arm's top is always buried in it, whichever way the arm points.
    B.sphere(neckb - UP * 0.12 + f * 0.005, 1.0, mi=1, scale=(0.205, 0.118, 0.13), rot=Rt, seg=24, rings=12)
    for S in shoulders(key).values():
        B.cyl(neckb - UP * 0.015, S + UP * 0.012, 0.050, mi=1, seg=14, r2=0.056)
        B.sphere(S - UP * 0.008, 1.0, mi=1, scale=(0.062, 0.066, 0.064), rot=Rb, seg=16, rings=10)
    skirt = key in SKIRTS
    knees = []
    legs_b = sk.Builder()
    for side in (1, -1):
        hip = pel + l * side * 0.095
        B.sphere(hip - UP * 0.01, 0.084, mi=2, seg=16, rings=10)          # hip joint: thigh flows out of the seat
        if key in STEPPERS:                  # legs are separate puppet pieces (see build_legs): they step
            continue
        if seated:
            knee = hip + f * 0.44 + UP * 0.03 + l * side * knee_spread + l * LEG_SHIFT.get((key, side), 0.0)
            lift = 0.15 if (leg_style == "footstool" and side == 1) else 0.0
            if lift:
                knee = knee + UP * 0.12
            ankle = Vector((knee.x, knee.y, p.z + 0.09 + lift)) + f * 0.04
        else:
            knee = hip - UP * 0.44 + f * 0.02 + l * side * 0.02
            ankle = Vector((knee.x, knee.y, p.z + 0.09)) + l * side * 0.02
        knees.append(knee)
        d = (knee - hip).normalized()
        LB = legs_b if key in SWAYERS else B         # a swaying player's legs stay put
        LB.cyl(hip - d * 0.03, knee, 0.080, mi=2, seg=16, r2=0.060); LB.sphere(knee, 0.060, mi=2, seg=14, rings=8)
        LB.cyl(knee, ankle, 0.056, mi=2, seg=16, r2=0.050)
        if not skirt:                        # trouser cuff breaking over the shoe
            LB.cyl(ankle - UP * 0.035, ankle + UP * 0.02, 0.054, mi=2, seg=16)
        LB.box(ankle + f * 0.06 - UP * 0.05, (0.10, 0.27, 0.08), mi=3, rot=Rb)
    if skirt:
        _skirt(B, key, p, f, right, pel, axis, fwd, Lt, seated, knees)
    bm.verts.index_update()
    breath = [(v.index, pos) for v, pos in breath]
    mats = _mats(idx)
    cf.skin_texture(mats[0], (head, right, f)); cf.hair_texture(mats[4]); cf.cloth_texture(mats[2])
    mats += [sk.mat("Belt Buckle Brass", (0.8, 0.6, 0.3), metal=1.0, rough=0.3)] + cf.face_materials(idx, sk.SKINS[idx % 12])
    ob = B.build(body_name(key), mats, collection=sk.coll("Musicians"), smooth=True)
    ob["player"] = key
    cf.mark_skin_body(ob)
    hob = HB.build(body_name(key) + " Head", mats, collection=sk.coll("Musicians"), smooth=True)
    hob.parent = ob
    hob.matrix_parent_inverse = Matrix.Identity(4)
    hob["pivot"], hob["fwd"], hob["left"] = tuple(neckb - UP * 0.02), tuple(f), tuple(l)
    hob["centre"] = tuple(head)
    cf.mark_skin_body(hob)
    add_blink(key)
    if key in SWAYERS:
        old = bpy.data.objects.get(body_name(key) + " Legs")
        if old:
            bpy.data.objects.remove(old, do_unlink=True)
        legs_b.build(body_name(key) + " Legs", mats, collection=sk.coll("Musicians"), smooth=True)
    else:
        legs_b.bm.free()
    if key in BREATHERS:                     # a shape key the animation drives: inhale before a phrase, exhale through it
        ob.shape_key_add(name="Basis", from_mix=False)
        kb = ob.shape_key_add(name="Breath", from_mix=False)
        for i, pos in breath:
            kb.data[i].co = pos
        kb.value = BREATH_REST
    return ob


# torso shape: (fraction of pelvis->neck, half-width, half-depth, forward offset)
TORSO_PROFILE = [(0.00, 0.158, 0.104, 0.000), (0.12, 0.150, 0.099, 0.000), (0.26, 0.140, 0.093, 0.003),
                 (0.40, 0.146, 0.096, 0.006), (0.55, 0.162, 0.106, 0.008), (0.70, 0.176, 0.112, 0.008),
                 (0.84, 0.180, 0.108, 0.004), (0.93, 0.160, 0.094, 0.000), (0.98, 0.110, 0.070, -0.004),
                 (1.00, 0.055, 0.045, -0.004)]
TORSO_SEG = 24
BELT_S = 0.14
BREATH_DEPTH = 0.65          # a full breath pushes the front of the abdomen out ~7 cm (was 0.30, ~3 cm: the
                             # inhale before a phrase was hard to see)
BREATH_SIDE = 0.09           # ... and the waist widens a little (was 0.05)
BREATH_REST = 0.30
BREATHERS = {"Flute", "Clarinet", "Oboe", "Bassoon", "Trumpet", "Trombone", "Tuba", "French Horn"}
SKIRTS = {"Cello", "Tuba", "Bassoon", "Marimba"}     # the players referred to as "she"
# Instrument between the knees: how far each skirt ring's middle falls away between the legs (m), for the rings
# waist, seat, mid-thigh, knees, below the knee, hem. The bassoon's boot comes down almost to the seat.
SKIRT_SAG = {"Cello": [0.0, 0.0, 0.12, 0.26, 0.30, 0.22],
             "Bassoon": [0.0, 0.03, 0.40, 0.42, 0.36, 0.24]}
SWAYERS = {"Baritone Flying V"}                      # sways with the beat from the hips (legs a separate object)
LEG_SHIFT = {("Baritone Flying V", -1): 0.10}        # (player, side -1 = right): knee moves toward the left (m)


def _profile_at(s):
    for (s0, a0, b0, _), (s1, a1, b1, _) in zip(TORSO_PROFILE[:-1], TORSO_PROFILE[1:]):
        if s0 <= s <= s1:
            u = (s - s0) / (s1 - s0)
            return a0 + (a1 - a0) * u, b0 + (b1 - b0) * u
    return TORSO_PROFILE[-1][1], TORSO_PROFILE[-1][2]


def _skirt(B, key, p, f, right, pel, axis, fwd, Lt, seated, knees):
    """A long concert skirt lofted from the belt through the hips to a hem at mid-calf. Seated, it drapes
    over the thighs and knees and falls from the knees; standing, it hangs straight with a slight flare."""
    a0, b0 = _profile_at(BELT_S)
    waist = (pel + axis * (BELT_S * Lt), right, fwd, a0 + 0.006, b0 + 0.006)
    if seated:
        kc = (knees[0] + knees[1]) / 2
        half = (knees[0] - knees[1]).length / 2
        fd = (f - UP).normalized(); tilt = (UP + f).normalized()
        rings = [waist,
                 (pel - UP * 0.01 + f * 0.01, right, f, 0.190, 0.140),
                 (pel.lerp(kc, 0.5) + UP * 0.05, right, UP, half + 0.110, 0.090),
                 (kc + f * 0.01 + UP * 0.012, right, UP, half + 0.095, 0.080),
                 (kc + f * 0.065 - UP * 0.10, right, tilt, half + 0.105, 0.095),
                 (Vector((kc.x, kc.y, p.z + 0.24)) + f * 0.06, right, f, half + 0.125, 0.150)]
    else:
        rings = [waist,
                 (pel - UP * 0.02, right, f, 0.186, 0.132),
                 (pel - UP * 0.30 + f * 0.01, right, f, 0.205, 0.150),
                 (Vector((pel.x, pel.y, p.z + 0.30)) + f * 0.02, right, f, 0.225, 0.172)]
    seg = 28
    # With an instrument between the knees the cloth over the gap drops away between the legs, below
    # the instrument, instead of stretching across it: sag = how far each ring's middle falls.
    sag = SKIRT_SAG[key] if (seated and key in SKIRT_SAG) else [0.0] * len(rings)
    gap = max(0.05, (knees[0] - knees[1]).length / 2 - 0.02) if seated else 1.0

    def vert(i, k, c, ea, eb, a, b):
        th = 2 * math.pi * k / seg
        v = c + ea * (a * math.cos(th)) + eb * (b * math.sin(th))
        x = a * math.cos(th)
        if sag[i] and abs(x) < gap:        # the whole cross-section drops (top AND underside), a trough of cloth
            w = 1 - (x / gap) ** 2
            v = v - UP * (sag[i] * w)
            if i >= 3 and (v - c).dot(f) > 0:   # below the knees the front falls back between the legs too
                v = v - f * (min((v - c).dot(f), 0.22) * w * 0.9)
            v.z = max(v.z, p.z + 0.03 + (0.012 if math.sin(th) > 0 else 0.0))
        return v
    vr = [[B.bm.verts.new(vert(i, k, *ring)) for k in range(seg)] for i, ring in enumerate(rings)]
    for r0, r1 in zip(vr[:-1], vr[1:]):
        for k in range(seg):
            B.bm.faces.new((r0[k], r0[(k + 1) % seg], r1[(k + 1) % seg], r1[k])).material_index = 2


# ─────────────────────────────── puppet arms ───────────────────────────────
# (part, kind, material 0=skin 1=shirt, base radius, taper)
_FINGER_R = [(0.0092, 0.0086, 0.0080, 0.0074)] * 3 + [(0.0080, 0.0075, 0.0070, 0.0066)]
_FINGER_L = (0.080, 0.088, 0.083, 0.066)

# A player's own hands, where the close-ups need them (the pianist's fill Cam 66): real adult proportions
# (knuckle to tip 7.2, 8.0, 7.5, 6.0 cm; the fingers tapering to the tip), a shaped palm in place of the
# ellipsoid, and fingernails. The other players keep the generic hand their fingerings were tuned to.
HAND_STYLE = {
    "Piano": {"flen": (0.072, 0.080, 0.075, 0.060),
              "fr": [(0.0086, 0.0079, 0.0071, 0.0062)] * 3 + [(0.0074, 0.0068, 0.0062, 0.0055)],
              "knuckle_r": 0.0084, "thumb_r": (0.0100, 0.0087, 0.0072),
              # the thumb's visible part starts at its knuckle halfway along the palm, so its tip reaches
              # the keys a little behind the fingertips, as a pianist's does
              "thumb_base": 0.050, "thumb_l": (0.036, 0.030)},
}


def _parts(key=None):
    st = HAND_STYLE.get(key)
    parts = [("upper", "cyl", 1, 0.047, 0.040 / 0.047), ("elbow", "sph", 1, 0.040, 1), ("forearm", "cyl", 1, 0.038, 0.029 / 0.038),
             ("wrist", "sph", 0, 0.024, 1), ("palm", "palm" if st else "sph", 0, 1.0, 1)]
    for i in range(4):
        rr = st["fr"][i] if st else _FINGER_R[i]
        parts.append((f"f{i}k", "sphh" if st else "sph", 0, st["knuckle_r"] if st else 0.0095, 1))
        if st:                                       # one smooth tapering tube through the joints, a round tip
            parts.append((f"f{i}c", "tube", 0, tuple(rr), 1))
            parts.append((f"f{i}j2", "sphh", 0, rr[3], 1))
            parts.append((f"f{i}n", "sph", 6, rr[3], 1))
        else:
            for j in range(3):
                parts.append((f"f{i}s{j}", "cyl", 0, rr[j], rr[j + 1] / rr[j]))
                parts.append((f"f{i}j{j}", "sph", 0, rr[j + 1], 1))
    tr = st["thumb_r"] if st else (0.0104, 0.0092, 0.0080)
    if st:
        parts += [("tc", "tube", 0, tuple(tr), 1), ("tj1", "sphh", 0, tr[2], 1), ("tn", "sph", 6, tr[2], 1)]
    else:
        parts += [("t0", "cyl", 0, tr[0], tr[1] / tr[0]), ("tj0", "sph", 0, tr[1], 1),
                  ("t1", "cyl", 0, tr[1], tr[2] / tr[1]), ("tj1", "sph", 0, tr[2], 1)]
    return parts


TUBE_N = 13                                          # points along a finger tube


def _tube_obj(name):
    """A finger as a curve: a poly spline of TUBE_N points, bevelled round, its radius set per point."""
    cu = bpy.data.curves.get(name) or bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '3D'
    cu.splines.clear()
    sp = cu.splines.new('POLY')
    sp.points.add(TUBE_N - 1)
    cu.bevel_mode = 'ROUND'
    cu.bevel_depth = 1.0                             # the points' radius is the tube's radius in metres
    cu.bevel_resolution = 4
    cu.use_fill_caps = True
    sp.use_smooth = True
    if not cu.materials:
        cu.materials.append(None)
    return bpy.data.objects.new(name, cu)


def _catmull(pts, n):
    """n points along a Catmull-Rom curve through pts (ends held), with the fraction of the way along."""
    P = [pts[0] * 2 - pts[1]] + list(pts) + [pts[-1] * 2 - pts[-2]]
    out = []
    segs = len(pts) - 1
    for k in range(n):
        u = k / (n - 1) * segs
        i = min(int(u), segs - 1)
        t = u - i
        p0, p1, p2, p3 = P[i], P[i + 1], P[i + 2], P[i + 3]
        out.append((0.5 * (2 * p1 + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                           + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3), u / segs, i, t))
    return out


def _set_tube(ob, pts, radii):
    """Lay the tube through the joint points, the radius tapering joint to joint."""
    sp = ob.data.splines[0]
    for (c, _f, i, t), p in zip(_catmull(pts, TUBE_N), sp.points):
        p.co = (c.x, c.y, c.z, 1.0)
        p.radius = radii[i] + (radii[i + 1] - radii[i]) * t


def _palm_mesh(bm):
    """A unit palm: z from the wrist (0) to the knuckles (1), x across (+-1, the thumb at -x), y the back
    of the hand (+). A rounded slab: square-ish in plan, a little wider at the knuckles, arched across the
    back and flatter underneath, with the ball of the thumb filling out the lower thumb side."""
    bmesh.ops.create_uvsphere(bm, u_segments=20, v_segments=14, radius=1.0)
    sq = lambda v, e: math.copysign(abs(v) ** e, v)
    for v in bm.verts:
        x, y, z = v.co
        zz = (sq(z, 0.55) + 1) / 2                          # 0 wrist .. 1 knuckles, squared-off ends
        xx = sq(x, 0.6) * (0.84 + 0.16 * zz)                # boxy sides, widening toward the knuckles
        yy = y * (1.0 - 0.30 * xx * xx) if y > 0 else y * 0.75
        if y < 0 and xx < -0.2 and zz < 0.6:                # the thenar pad
            yy -= 0.35 * (-xx - 0.2) * (0.6 - zz) * 2.5 * abs(y)
        v.co = (xx, yy, zz)


def _unit_mesh(kind, taper):
    name = (f"PUP {kind} {taper:.3f}" if kind in ("cyl", "cylh")
            else {"box": "PUP box", "palm": "PUP palm", "sphh": "PUP sphh"}.get(kind, "PUP sph"))
    me = bpy.data.meshes.get(name)
    if me:
        return me
    bm = bmesh.new()
    if kind == "palm":
        _palm_mesh(bm)
    elif kind in ("cyl", "cylh"):       # unit length along +Z from 0 to 1, radius 1 at the base
        bmesh.ops.create_cone(bm, cap_ends=True, segments=24 if kind == "cylh" else 12, radius1=1.0, radius2=taper,
                              depth=1.0, matrix=Matrix.Translation((0, 0, 0.5)))
    elif kind == "box":
        bmesh.ops.create_cube(bm, size=1.0)
    elif kind == "sphh":
        bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=16, radius=1.0)
    else:
        bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=1.0)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me); bm.free()
    for poly in me.polygons:
        poly.use_smooth = True
    me.materials.append(None)
    return me


def build_puppet(key):
    """Create (or recreate) the 2 x 38 arm/hand objects for a player."""
    idx = PLAYERS[key][0]
    mats = _mats(idx)
    col = sk.coll("Musicians")
    pup = {}
    st = HAND_STYLE.get(key)
    for side in ("L", "R"):
        for part, kind, mi, r, taper in _parts(key):
            name = f"{body_name(key)} {side} {part}"
            old = bpy.data.objects.get(name)
            if old:
                bpy.data.objects.remove(old, do_unlink=True)
            ob = _tube_obj(name) if kind == "tube" else bpy.data.objects.new(name, _unit_mesh(kind, taper))
            col.objects.link(ob)
            ob.material_slots[0].link = 'OBJECT'
            ob.material_slots[0].material = mats[mi]
            if kind == "tube":
                ob["radii"] = list(r)
                r = r[-1]
            ob["r"] = r
            if part == "palm" and st:
                ob["flen"] = list(st["flen"])
                ob["thumb_base"] = st["thumb_base"]
                ob["thumb_l"] = list(st["thumb_l"])
            pup[(side, part)] = ob
    return pup


# ─────────────────────────────── stepping legs (standing mallet players) ───────────────────────────────
STEPPERS = {"Marimba", "Marimba 2", "Vibraphone"}
_FEET = {}                            # a stepping player's ankles at the last pose (for concert_people)
THIGH, SHIN = 0.44, 0.44
TORSO_H = 0.50                        # pelvis to shoulders: the lever the upper body leans on
_LEG_PARTS = [("thigh", "cyl", 2, 0.080, 0.060 / 0.080), ("knee", "sph", 2, 0.060, 1),
              ("shin", "cyl", 2, 0.056, 0.050 / 0.056), ("cuff", "cyl", 2, 0.054, 1.0), ("shoe", "box", 3, 1.0, 1)]


def build_legs(key):
    mats = _mats(PLAYERS[key][0]); col = sk.coll("Musicians")
    for side in ("L", "R"):
        for part, kind, mi, r, taper in _LEG_PARTS:
            name = f"{body_name(key)} {side} {part}"
            old = bpy.data.objects.get(name)
            if old:
                bpy.data.objects.remove(old, do_unlink=True)
            ob = bpy.data.objects.new(name, _unit_mesh(kind, taper)); col.objects.link(ob)
            ob.material_slots[0].link = 'OBJECT'; ob.material_slots[0].material = mats[mi]
            ob["r"] = r


def _ik2(S, H, pole, a, b):
    d = (H - S).length
    if d > a + b - 0.002:
        H = S + (H - S).normalized() * (a + b - 0.002); d = (H - S).length
    dv = (H - S).normalized()
    x = (a * a - b * b + d * d) / (2 * d); h = math.sqrt(max(a * a - x * x, 0.0))
    pp = pole - pole.dot(dv) * dv
    pp = pp.normalized() if pp.length > 1e-6 else Vector((0, 1, 0))
    return S + dv * x + pp * h, H


def pose_stepper(key, st):
    """Planted feet, a lean from the hips, a step when a note is out of reach.
    st["stance"] = {"L"/"R": (offset along the player's left, lift)}; st["lean"] = shoulder shift (m).
    Returns the shoulder positions for the arms."""
    p, f, l, up = frame(key)
    stance = st.get("stance") or {"L": (0.0, 0.0), "R": (0.0, 0.0)}
    dx = (stance["L"][0] + stance["R"][0]) / 2
    pel0 = p + UP * 0.96
    pel = pel0 + l * dx
    a = math.asin(max(-0.6, min(0.6, st.get("lean", 0.0) / TORSO_H)))
    side_lean = Matrix.Rotation(a, 4, UP.cross(l))
    # bend forward from the hips just as far as the hands need to reach the far bars (never back)
    fwd = Matrix.Identity(4)
    wrists = st.get("_wrists")
    if wrists:
        reach = UA + FA - 0.01
        # the smallest bend (<= ~17 deg) that does the most good: a reach off to the side is not helped
        # by bending forward, so then she stays upright and the arms and a step do the reaching
        def excess(b):
            Mt = Matrix.Translation(pel) @ side_lean @ Matrix.Rotation(b, 4, l) @ Matrix.Translation(-pel0)
            return max(max(0.0, (Vector(wrists[s]) - Mt @ sh).length - reach) for s, sh in shoulders(key).items())
        best_b, best_e = 0.0, excess(0.0)
        for k in range(1, 16):
            e = excess(0.02 * k)
            if e < best_e - 0.004:
                best_b, best_e = 0.02 * k, e
            if e == 0.0:
                break
        fwd = Matrix.Rotation(best_b, 4, l)
    Mb = Matrix.Translation(pel) @ side_lean @ fwd @ Matrix.Translation(-pel0)
    body = bpy.data.objects.get(body_name(key))
    if body:
        body.matrix_world = Mb
    Rb = Matrix((-l, f, UP)).transposed().to_4x4()
    g = lambda side, part: bpy.data.objects[f"{body_name(key)} {side} {part}"]
    feet = _FEET.setdefault(key, {})
    for side, sg in (("L", 1), ("R", -1)):
        hip = pel + l * sg * 0.095
        foot = p + l * (sg * 0.135 + stance[side][0]) + f * 0.02 + UP * (0.09 + stance[side][1])
        feet[side] = foot.copy()
        K, A = _ik2(hip, foot, f, THIGH, SHIN)
        _seg(g(side, "thigh"), hip, K); _ball(g(side, "knee"), K); _seg(g(side, "shin"), K, A)
        cuff = g(side, "cuff")
        if key in SKIRTS:
            cuff.hide_render = cuff.hide_viewport = True
        else:
            _seg(cuff, A - UP * 0.035, A + UP * 0.02)
        g(side, "shoe").matrix_world = Matrix.Translation(A + f * 0.06 - UP * 0.05) @ Rb @ Matrix.Diagonal((0.10, 0.27, 0.08, 1.0))
    return {side: Mb @ s for side, s in shoulders(key).items()}


def get_puppet(key):
    return {(side, part): bpy.data.objects[f"{body_name(key)} {side} {part}"] for side in ("L", "R") for part, *_ in _parts(key)}


def _seg(ob, a, b):
    d = b - a
    r = ob["r"]
    ob.matrix_world = Matrix.Translation(a) @ sk.look_rot(d) @ Matrix.Diagonal((r, r, max(d.length, 1e-4), 1.0))


def _ball(ob, c, scale=1.0, rot=None):
    r = ob["r"] * scale
    ob.matrix_world = Matrix.Translation(c) @ (rot if rot is not None else Matrix.Identity(4)) @ Matrix.Diagonal((r, r, r, 1.0))


def _bez(p0, c, p1, t):
    return (1 - t) ** 2 * p0 + 2 * (1 - t) * t * c + t * t * p1


def _elbow(S, H, pole):
    d = (H - S).length
    if d > UA + FA - 0.005:
        H = S + (H - S).normalized() * (UA + FA - 0.005); d = (H - S).length
    dv = (H - S).normalized()
    x = (UA * UA - FA * FA + d * d) / (2 * d); h = math.sqrt(max(UA * UA - x * x, 0.0))
    pp = pole - pole.dot(dv) * dv
    pp = pp.normalized() if pp.length > 1e-6 else Vector((0, 0, -1))
    return S + dv * x + pp * h, H


def _wrist_for(S, spec):
    if "wrist" in spec:
        return Vector(spec["wrist"])
    kc = Vector(spec["kc"])
    return kc + ((S - kc).normalized() - UP * 0.45).normalized() * 0.085


def pose_arm(pup, side, S, spec, pole, rec=None):
    W = _wrist_for(S, spec)
    over = (W - S).length - (UA + FA - 0.005)
    if over > 0:                             # reaching: the shoulder comes forward a little first
        S = S + (W - S).normalized() * min(over, PROTRACT)
    dlt = Vector()
    if "elbow" in spec:
        E = Vector(spec["elbow"])
    else:
        E, W2 = _elbow(S, W, pole)
        if (W2 - W).length > 1e-4:          # out of reach: slide the hand toward the shoulder
            dlt = W2 - W
            spec = dict(spec, kc=Vector(spec["kc"]) + dlt, tips=[Vector(t) + dlt for t in spec["tips"]], thumb=Vector(spec["thumb"]) + dlt)
            W = W2
    g = lambda part: pup[(side, part)]
    _seg(g("upper"), S, E); _ball(g("elbow"), E); _seg(g("forearm"), E, W)
    wr = g("wrist"); rw = wr["r"]
    wr.matrix_world = Matrix.Translation(W) @ sk.look_rot(W - E) @ Matrix.Diagonal((rw * 1.3, rw, rw, 1.0))
    kc = Vector(spec["kc"]); tips = [Vector(t) for t in spec["tips"]]; th = Vector(spec["thumb"])
    pd = kc - W; plen = pd.length; pd.normalize()
    ac = tips[3] - tips[0]; ac = ac - ac.dot(pd) * pd
    if ac.length < 1e-5:
        ac = pd.orthogonal()
    ac.normalize()
    ny = pd.cross(ac).normalized()
    Rp = Matrix((ac, ny, pd)).transposed().to_4x4()
    palm = g("palm")
    shaped = palm.data.name == "PUP palm"
    if not shaped:
        palm.matrix_world = Matrix.Translation((W + kc) / 2) @ Rp @ Matrix.Diagonal((0.041, 0.016, plen / 2 + 0.010, 1.0))
    flen = tuple(palm["flen"]) if "flen" in palm else _FINGER_L
    # palm side: the way the fingers curl. Given explicitly where it matters (a hand on a fingerboard),
    # otherwise toward where the fingertips are
    if "palm" in spec:
        n = Vector(spec["palm"]); n = n - n.dot(pd) * pd
        n = n.normalized() if n.length > 1e-6 else -ny
    else:
        c = sum(tips, Vector()) / 4 - kc
        n = c - c.dot(pd) * pd
        n = n.normalized() if n.length > 0.004 else -ny
    # Bend toward the palm AND back from the pointing direction: identical to bending toward n wherever the
    # fingertip lies ahead of the knuckle, and still well defined when it lies straight toward the palm
    # (fingers reaching over a fingerboard), where bending toward n alone picked a random plane.
    bend = n - pd
    back = -n                                                # the back of the hand
    if rec is not None:                                      # the solution, for a person laid over the puppet
        rec.update(S=S.copy(), E=Vector(E), W=W.copy(), kc=kc.copy(), tips=[t.copy() for t in tips], thumb=th.copy(),
                   n=n.copy(), pd=pd.copy(), ac=ac.copy())   # (concert_people.HumanPlayer)
    if shaped:                                               # x across (thumb at -x), y the back, z wrist -> knuckles
        xa = ac - ac.dot(back) * back
        xa.normalize()
        Rs = Matrix((xa, back, pd)).transposed().to_4x4()
        palm.matrix_world = (Matrix.Translation(W - pd * 0.006 - back * 0.002) @ Rs
                             @ Matrix.Diagonal((0.040, 0.0135, plen + 0.010, 1.0)))
    knuckles = [Vector(k) for k in spec["knuckles"]] if "knuckles" in spec else None
    for i in range(4):
        k = knuckles[i] if knuckles else kc + ac * (-0.027 + 0.018 * i)
        pts = finger_chain(k, tips[i], bend, [flen[i] * s for s in PHALANX], pd)
        _ball(g(f"f{i}k"), k)
        if (side, f"f{i}c") in pup:
            tube = g(f"f{i}c")
            _set_tube(tube, pts, tube["radii"])
            _ball(g(f"f{i}j2"), pts[3])
        else:
            for j in range(3):
                _seg(g(f"f{i}s{j}"), pts[j], pts[j + 1]); _ball(g(f"f{i}j{j}"), pts[j + 1])
        if (side, f"f{i}n") in pup:
            side_ax = ac.cross(pd)
            sgn = 1.0 if side_ax.dot(back) > 0 else -1.0     # the fingers bend about the knuckle line (ac)
            _nail(g(f"f{i}n"), pts[2], pts[3], ac, lambda along: sgn * ac.cross(along))
    base = W + pd * palm.get("thumb_base", 0.028) - ac * 0.030
    pts = finger_chain(base, th, bend, tuple(palm["thumb_l"]) if "thumb_l" in palm else THUMB_L, pd, coupling=(1.0,))
    if (side, "tc") in pup:
        tube = g("tc")
        _set_tube(tube, pts, tube["radii"])
        _ball(g("tj1"), pts[2])
    else:
        _seg(g("t0"), pts[0], pts[1]); _ball(g("tj0"), pts[1]); _seg(g("t1"), pts[1], pts[2]); _ball(g("tj1"), pts[2])
    if (side, "tn") in pup:                                  # the thumb's nail faces back and out, away from the fingers
        _nail(g("tn"), pts[1], pts[2], ac, lambda along: (back - ac) - (back - ac).dot(along) * along)
    return dlt


def _nail(ob, a, b, ac, dorsal_of):
    """A fingernail on the distal phalanx a -> b: a thin oval on its back, over the last part of the bone."""
    along = b - a
    L = along.length
    if L < 1e-5:
        return
    along /= L
    d = dorsal_of(along)
    d = d - d.dot(along) * along
    if d.length < 1e-6:
        d = along.orthogonal()
    d.normalize()
    x = d.cross(along)
    r = ob["r"]
    c = a + along * (L * 0.70) + d * (r * 0.78)
    ob.matrix_world = (Matrix.Translation(c) @ Matrix((x, d, along)).transposed().to_4x4()
                       @ Matrix.Diagonal((r * 0.80, r * 0.30, L * 0.36, 1.0)))


PHALANX = (0.48, 0.29, 0.23)      # proximal, middle, distal share of a finger's length
THUMB_L = (0.034, 0.030)          # thumb: proximal + distal phalanx, from the base at the palm


def finger_chain(K, T, n, lengths, rest_dir, coupling=(1.0, 0.7)):
    """Joint positions [K, p1, ..., tip] of a finger with FIXED bone lengths reaching toward T.
    The joints after the first bend together (DIP = 0.7 x PIP, as real fingers do) toward the palm
    side n; the first joint aims the whole finger. A target beyond reach leaves the finger straight
    and pointing at it, a little short - a finger never stretches to meet a key."""
    D = T - K
    dist = D.length
    if dist < 1e-6:
        D = rest_dir.copy(); dist = 1e-6
    x = D.normalized()
    y = n - n.dot(x) * x
    if y.length < 1e-6:
        y = x.orthogonal()
    y.normalize()
    angles = lambda th: [0.0] + [th * c for c in coupling]
    def end(th):
        a = 0.0; px = py = 0.0
        for L, da in zip(lengths, angles(th)):
            a += da; px += L * math.cos(a); py += L * math.sin(a)
        return px, py
    total = sum(lengths)
    if dist >= total:
        th = 0.0
    else:
        lo, hi = 0.0, 2.3
        if math.hypot(*end(hi)) > dist:
            th = hi
        else:
            for _ in range(28):
                mid = (lo + hi) / 2
                if math.hypot(*end(mid)) > dist: lo = mid
                else: hi = mid
            th = (lo + hi) / 2
    ex, ey = end(th)
    phi = -math.atan2(ey, ex)                   # aim the curled finger so its tip lies on the line to T
    pts = [K.copy()]; a = phi
    for L, da in zip(lengths, angles(th)):
        a += da
        pts.append(pts[-1] + L * (math.cos(a) * x + math.sin(a) * y))
    return pts


# ─────────────────────────────── helpers shared by the instruments ───────────────────────────────
def _M(name):
    mw = bpy.data.objects[name].matrix_world
    return mw, (lambda v: mw @ Vector(v))


def _lift(pts, direction, lifts):
    return [Vector(p) + direction * (lifts[i] if lifts else 0.0) for i, p in enumerate(pts)]


def _side_hand(key, side, tips, thumb, front, axis):
    """Woodwind hand: knuckles on the hand's own side of the tube, a little behind it."""
    c = sum(tips, Vector()) / 4
    lat = shoulders(key)[side] - c
    lat -= lat.dot(axis) * axis; lat -= lat.dot(front) * front; lat.normalize()
    return dict(kc=c + lat * 0.050 - front * 0.020, tips=tips, thumb=thumb)


def _radial(mw, pts_local, extra=0.0075, lifts=None):
    out = []
    for i, q in enumerate(pts_local):
        q = Vector(q); a = mw @ Vector((q.x, 0, 0)); w = mw @ q
        out.append(w + (w - a).normalized() * (extra + (lifts[i] if lifts else 0.0)))
    return out


# ─────────────────────────────── instruments ───────────────────────────────
# Every function: (state dict or None) -> (hands {"L": spec, "R": spec}, pole {"L": v, "R": v})
# plus it may move its own auxiliary objects (bows, mallets, slide).

# ---- baritone Flying V (27" scale, joins at fret 16) ----
_V_SCALE = 0.686
_V_XN = _V_SCALE * (1 - 2 ** (-16 / 12)); _V_XS = _V_XN - _V_SCALE
_vfx = lambda n: _V_XN - _V_SCALE * (1 - 2 ** (-n / 12))


FRET_BACK = 0.006          # the middle of a stopping fingertip, this far behind its fret bar (m)


def guitar_string_point(x, i):
    t = (_V_XN - x) / (_V_XN - _V_XS)
    yn = 0.018 - 0.0072 * i; ys = 0.026 - 0.0104 * i
    # 1.3 mm over the frets at the nut, rising toward the saddle: ~1.5 mm at the 1st fret, ~2.5 mm at the 12th,
    # 3 mm at the last (2026-10-09: the saddle, bridge pickup and neck pickup lowered 3 / 4.5 mm in the .blend;
    # was + 0.0055 * t, 4 mm at the 12th fret - an action that made every stop look like hard work)
    return Vector((x, yn + (ys - yn) * t, 0.0125 + 0.0025 * t))


def hands_guitar(state=None):
    st = state or {}
    key = "Baritone Flying V"
    mw, M = _M(key)
    Zg = (mw.to_3x3() @ Vector((0, 0, 1))).normalized()
    p, f, l, up = frame(key)
    # (fret, string) for index..little finger; frets and strings may be fractions while a finger travels.
    # lift 0 = the pad holding the string down onto the fret
    stops = st.get("stops", [(2, 3), (3, 3), (4, 3), (5, 3)])
    lifts = st.get("lifts", [0.006] * 4)
    tl = []
    for (n, s), lift in zip(stops, lifts):
        n = max(n, 1)
        # right behind the fret bar, the pad's edge all but touching it: where a string takes the least
        # pressure to stop (2026-12-15; it was a quarter of the way back toward the fret before)
        x = _vfx(n) + min(FRET_BACK, 0.25 * (_vfx(n - 1) - _vfx(n)))
        pressed = press_depth(key, _vfx(n), int(round(s))) if lift < 1e-6 else 0.0     # string held down onto the fret
        tl.append(guitar_string_point(x, s) + Vector((0, 0, 0.0052 + lift - pressed)))   # pad pressing the string (0.0078 left 1.6-1.9 mm of air)
    tips = [mw @ t for t in tl]
    set_live_strings(key, st.get("strings", {}))
    # The hand comes up from under the treble edge: its knuckles lie 4 cm to the treble side of the strings
    # being stopped and 2 cm in front of them, one level with each finger's fret (as far as a hand spreads),
    # so each finger arches over the strings and comes down on its tip. The hand therefore drops below the
    # neck for the high strings and comes round over the edge for the low ones. (2026-12-15: the knuckles
    # were fixed at the treble edge, 2 cm from the first string - no room for a finger to arch, so the
    # fingers stood off the neck beside it.) The wrist is under the neck, the thumb behind it.
    ky = sum(t.y for t in tl) / 4 - 0.040
    kz = sum(t.z for t in tl) / 4 + 0.020
    xs = [t.x for t in tl]; kx = sum(xs) / 4
    span = xs[0] - xs[3]
    kgap = max(3 * KNUCKLE_GAP[0], min(3 * KNUCKLE_GAP[1], span)) / span if span > 1e-6 else 0.0
    knuckles = [Vector((kx + (x - kx) * kgap if kgap else kx + (1.5 - i) * KNUCKLE_GAP[0], ky, kz)) for i, x in enumerate(xs)]
    R3 = mw.to_3x3()
    lh = dict(kc=M((kx, ky, kz)), knuckles=[mw @ k for k in knuckles], tips=tips,
              wrist=M((kx + 0.012, ky - 0.030, kz - 0.078)),
              thumb=M((kx + 0.012, min(0.010, ky + 0.055), -0.026)),
              palm=(R3 @ Vector((0, 1.0, -0.30))).normalized())
    dz = st.get("pick_dy", 0.0)                                         # strumming: pick travels across the strings (local y)
    # Right hand as one connected chain lined up on the pick: the forearm comes in over the upper
    # wing (where the arm rests and keeps the V from tipping forward), the wrist floats 6 cm over
    # the strings, knuckles straight behind the pick, index and thumb pinching it, the other three
    # fingers loosely curled toward the bridge, clear of the strings.
    P = Vector((_V_XS + 0.115, 0.012 + dz, 0.0200))                     # the pick (rig-local; 2.5 mm lower with the action)
    E0 = Vector((-0.40, 0.205, 0.045))                                  # forearm rest on the upper wing
    d = Vector((P.x - E0.x, P.y - E0.y, 0.0)).normalized()              # forearm direction, over the top
    s = Vector((d.y, -d.x, 0.0))                                        # across the hand, toward the pinky
    z = Vector((0, 0, 1))
    rh = dict(wrist=M(P - d * 0.125 + z * 0.060), kc=M(P - d * 0.035 + z * 0.052),
              tips=[M(P + z * 0.004), M(P + s * 0.020 - d * 0.010 + z * 0.020),
                    M(P + s * 0.036 - d * 0.018 + z * 0.024), M(P + s * 0.050 - d * 0.025 + z * 0.026)],
              thumb=M(P + z * 0.010 - d * 0.006))
    pick = bpy.data.objects.get("Baritone Flying V Pick")
    if pick:
        pick.location = Vector((0, dz, 0))
    pole_r = (M(E0) - M(P - d * 0.125 + z * 0.060)).normalized() + Zg * 0.3
    return {"L": lh, "R": rh}, {"L": -UP + l * 0.9 + f * 0.2, "R": pole_r}


# ---- violin / viola (viola = violin geometry scaled 1.15 by its rig) ----
_vol = None


def _violin_geo():
    global _vol
    if _vol is None:
        ol, cx = sk.outline((-0.262, 0.094, 0.102), (-0.086, 0.086, 0.083), n=96, k=0.025)
        _vol = dict(x_b=-0.195, x_n=0.133, fb_end=0.133 - 0.270, z_sn=0.0265,
                    z_bt=sk.arch_z(ol, cx, -0.195, 0, 0.0155, 0.0155) + 0.033, sp_b=0.0113, sp_n=0.0055)
    return _vol


_cel = None


def _cello_geo():
    global _cel
    if _cel is None:
        ol, cx = sk.outline((-0.555, 0.20, 0.220), (-0.180, 0.18, 0.172), n=96, k=0.05)
        _cel = dict(x_b=-0.40, x_n=0.29, fb_end=0.29 - 0.58, z_sn=0.081,
                    z_bt=sk.arch_z(ol, cx, -0.40, 0, 0.06, 0.026) + 0.09, sp_b=0.0155, sp_n=0.0078)
    return _cel


def bowed_string_point(G, x, i):
    t = (G["x_n"] - x) / (G["x_n"] - G["x_b"])
    yn = G["sp_n"] * (1.5 - i); yb = G["sp_b"] * (1.5 - i)
    return Vector((x, yn + (yb - yn) * t, G["z_sn"] + (G["z_bt"] - G["z_sn"]) * t))


# ─────────────────────────────── live strings ───────────────────────────────
# Each string's playing length (nut to bridge/saddle) is its own object, re-shaped every frame: the
# stopped string is pressed down to the fingerboard (onto the fret on the guitar) where the finger
# stops it, and the part between the stop and the bridge vibrates. Everything is in the instrument
# rig's own frame (x along the neck toward the scroll, y across the strings, z up off the top).
LIVE_RINGS, LIVE_SEG = 48, 6
_live_cache = {}


def _live_spec(key):
    """-> (strings [(nut point, bridge point, radius, material)], press(x, i) depth at a stop x)."""
    key = kind(key)
    if key in ("Violin", "Viola", "Cello"):
        G = _cello_geo() if key == "Cello" else _violin_geo()
        radii = [0.00072, 0.00056, 0.00046, 0.00037] if key == "Cello" else [0.00040, 0.00037, 0.00032, 0.00013]
        clear = 0.008 if key == "Cello" else 0.0045
        mats = ["Silver-Wound String"] * 3 + ["Silver-Wound String" if key != "Violin" else "Plain Steel String"]
        strings = []
        for i, r in enumerate(radii):
            N = bowed_string_point(G, G["x_n"], i) + Vector((0, 0, r))
            B = bowed_string_point(G, G["x_b"], i) + Vector((0, 0, r))
            strings.append((N, B, r, mats[i]))
        # the string is 1 mm above the fingerboard at the nut and `clear` above it at the fingerboard's end
        press = lambda x, i: 0.0008 + (clear - 0.0008) * max(0.0, min(1.0, (G["x_n"] - x) / (G["x_n"] - G["fb_end"])))
        return strings, press, G["x_n"], G["x_b"]
    radii = [0.000838, 0.000635, 0.000483, 0.000356, 0.000229, 0.000178]
    mats = ["Nickel Wound String"] * 4 + ["Plain Steel String"] * 2
    strings = [(guitar_string_point(_V_XN, i) + Vector((0, 0, r)), guitar_string_point(_V_XS, i) + Vector((0, 0, r)), r, mats[i])
               for i, r in enumerate(radii)]
    press = lambda x, i: guitar_string_point(x, i).z + radii[i] - (0.0112 + radii[i])      # down onto the fret crown
    return strings, press, _V_XN, _V_XS


def build_live_strings(key, strings_obj):
    """Split the playing lengths out of the static string mesh into live objects (run once, over MCP)."""
    import bmesh as _bm
    rig = bpy.data.objects[key]
    strings, press, x_n, x_b = _live_spec(key)
    ob = bpy.data.objects[strings_obj]
    bm = _bm.new(); bm.from_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    seen, kill = set(), []
    for v in bm.verts:                                   # mesh islands = the individual string segments
        if v.index in seen:
            continue
        isl, stack = [], [v]
        while stack:
            w = stack.pop()
            if w.index in seen:
                continue
            seen.add(w.index); isl.append(w)
            stack.extend(e.other_vert(w) for e in w.link_edges)
        xs = [q.co.x for q in isl]
        if min(xs) < min(x_n, x_b) + 0.02 and max(xs) > max(x_n, x_b) - 0.02:
            kill.extend(isl)                             # the one spanning nut to bridge: replaced by a live string
    _bm.ops.delete(bm, geom=kill, context='VERTS')
    bm.to_mesh(ob.data); bm.free()
    col = rig.users_collection[0]
    for i, (N, B, r, mname) in enumerate(strings):
        name = f"{key} Live String {i}"
        old = bpy.data.objects.get(name)
        if old:
            bpy.data.objects.remove(old, do_unlink=True)
        me = bpy.data.meshes.new(name)
        verts, faces = [], []
        for k in range(LIVE_RINGS):
            c = N.lerp(B, k / (LIVE_RINGS - 1))
            for j in range(LIVE_SEG):
                a = 2 * math.pi * j / LIVE_SEG
                verts.append(c + Vector((0, r * math.cos(a), r * math.sin(a))))
        for k in range(LIVE_RINGS - 1):
            for j in range(LIVE_SEG):
                a, b = k * LIVE_SEG + j, k * LIVE_SEG + (j + 1) % LIVE_SEG
                faces.append((a, b, b + LIVE_SEG, a + LIVE_SEG))
        me.from_pydata(verts, [], faces)
        for p in me.polygons:
            p.use_smooth = True
        me.materials.append(bpy.data.materials.get(mname))
        so = bpy.data.objects.new(name, me); col.objects.link(so)
        so.parent = rig; so.matrix_parent_inverse = Matrix.Identity(4)
    _live_cache.pop(key, None)


def set_live_strings(key, specs):
    """specs: {string index: {"d": stop distance from the nut (0 = open), "disp": signed vibration (m),
    "press": False to keep the stop as the end of the vibrating length without holding the string down}}.
    Strings not listed lie straight and still."""
    if key not in _live_cache:
        strings, press, x_n, x_b = _live_spec(key)
        objs = [bpy.data.objects.get(f"{key} Live String {i}") for i in range(len(strings))]
        if not all(objs):
            _live_cache[key] = None
        else:
            _live_cache[key] = (strings, press, x_n, x_b, objs, {})
    cache = _live_cache[key]
    if cache is None:
        return
    strings, press, x_n, x_b, objs, last = cache
    L = x_n - x_b
    for i, (N, B, r, _m) in enumerate(strings):
        sp = specs.get(i)
        sig = None if sp is None else (round(sp.get("d", 0.0), 5), round(sp.get("disp", 0.0), 6), sp.get("press", True))
        if last.get(i) == sig:
            continue
        last[i] = sig
        d = sp.get("d", 0.0) if sp else 0.0
        disp = sp.get("disp", 0.0) if sp else 0.0
        us = max(0.0, min(0.95, d / L)) if d > 0 else 0.0       # stop point, as a fraction from the nut
        depth = press(x_n - d, i) if d > 0 and sp.get("press", True) else 0.0
        co = []
        if d > 0:                                               # rings spread so one sits exactly at the stop
            k1 = max(2, min(LIVE_RINGS - 3, round(us * (LIVE_RINGS - 1)) + 1))
            us_list = [us * k / (k1 - 1) for k in range(k1)] + \
                      [us + (1 - us) * k / (LIVE_RINGS - k1) for k in range(1, LIVE_RINGS - k1 + 1)]
        else:
            us_list = [k / (LIVE_RINGS - 1) for k in range(LIVE_RINGS)]
        for u in us_list:
            c = N.lerp(B, u)
            if d > 0:                                           # pressed down at the stop, straight to nut and bridge
                c.z -= depth * (u / us if u <= us else (1 - u) / (1 - us))
            if disp and u > us:                                 # the vibrating length, stop to bridge
                w = math.sin(math.pi * (u - us) / (1 - us))
                c.y += disp * w; c.z += 0.35 * disp * w
            for j in range(LIVE_SEG):
                a = 2 * math.pi * j / LIVE_SEG
                co.extend((c.x, c.y + r * math.cos(a), c.z + r * math.sin(a)))
        me = objs[i].data
        me.vertices.foreach_set("co", co)
        me.update()


def press_depth(key, x, i):
    return _live_spec(key)[1](x, i)


def bow_at_rest(key, frog, along, normal, w):
    """The bow on its way (w = 0..1) from the string to the player's side: held by the frog beside the
    right hip (a seated player's thigh), pointing down and a little forward, the hair turned inward."""
    if w <= 0.0:
        return frog, along, normal
    p, f, l, up = frame(key); right = -l
    S = shoulders(key)["R"]
    if sk.LAYOUT[key]["seated"]:
        frog1, along1 = S - UP * 0.52 + right * 0.09 + f * 0.05, (UP * 0.70 - f * 0.62 - right * 0.18).normalized()
    else:                                                    # the arm hanging loose, all but straight
        frog1, along1 = S - UP * 0.61 + right * 0.05 + f * 0.03, (UP * 0.92 - f * 0.36 - right * 0.06).normalized()
    # (`along` runs from the tip to the frog, so these point up and back: the tip hangs down and forward)
    # out and round, not through the instrument: the hand swings forward of the straight line midway
    bulge = (f * 0.10 + right * 0.08) * math.sin(math.pi * w)
    a = (along * (1.0 - w) + along1 * w)
    n = (normal * (1.0 - w) + (-right) * w)
    return frog + (frog1 - frog) * w + bulge, (a.normalized() if a.length > 1e-6 else along1), n


def rest_pole(key, pole, w):
    """The bow arm's elbow, as the bow comes down: behind the arm, not out to the side."""
    if w <= 0.0:
        return pole
    p, f, l, up = frame(key)
    return pole * (1.0 - w) + (-f * 1.0 - UP * 0.15 - l * 0.10) * w


def pose_bow(bow_name, frog, along, normal):
    ob = bpy.data.objects.get(bow_name)
    if not ob:
        return
    a = along.normalized(); n = (normal - normal.dot(a) * a).normalized(); s = a.cross(n).normalized()
    ob.matrix_world = Matrix.Translation(frog) @ Matrix((s, a, n)).transposed().to_4x4()


def reachable_frog_dist(key, contact, along, fd, reach=0.60, least=0.10):
    """Shorten a bow stroke so the frog stays within the bow arm's reach: the hand holds the frog,
    so a frog out of reach would leave the bow floating. Reach = upper arm + forearm (0.56 m) plus
    the wrist-to-grip distance, less a little so the elbow is never locked straight. `least` keeps
    the frog clear of the string, so the hand never ends up on the instrument."""
    S = shoulders(key)["R"]
    while fd > least and (contact + along * fd - S).length > reach:
        fd -= 0.01
    return max(fd, least)


def bow_grip(frog, along, normal, player_fwd):
    a = Vector(along).normalized(); n = Vector(normal); n = (n - n.dot(a) * a).normalized()
    s = a.cross(n).normalized()
    if s.dot(player_fwd) < 0:
        s = -s
    G = Vector(frog) + n * 0.017 - a * 0.030                 # on the stick, just in front of the frog
    # "above": the stick side, tipped toward the sky, so the back of the hand faces up
    h = n + UP; h = (h - h.dot(a) * a).normalized()
    s = (s - s.dot(h) * h).normalized()
    # Back of the hand on top, knuckles over the stick, wrist a little higher toward the arm; index,
    # middle and ring fingers drape over the stick from above (index furthest toward the tip), the pinky
    # curved with its tip on top of the stick, the bent thumb under the stick against the frog.
    kc = G + h * 0.036 - s * 0.010 + a * 0.004
    tips = [G - a * 0.030 + s * 0.008 - h * 0.004, G - a * 0.012 + s * 0.010 - h * 0.006,
            G + a * 0.006 + s * 0.009 - h * 0.005, G + a * 0.022 + h * 0.008]
    return dict(kc=kc, wrist=kc + a * 0.072 + h * 0.020 - s * 0.012, tips=tips,
                thumb=G - h * 0.008 + a * 0.002 - s * 0.004, palm=-h)


def _stopping_hand(G, M, shift, knuckle, thumb, heel_x, wrist=None, top_z=None):
    """Left-hand knuckles, thumb (and, over the body, wrist) for a stopping position `shift` metres
    up the neck. knuckle/thumb = (distance below the nut, local y, depth BELOW THE STRING). Both
    follow the strings, which rise toward the bridge, so a hand in a high position stays above
    the fingerboard instead of sinking into it; the thumb stops at the neck heel (x = heel_x),
    where a player's thumb leaves the neck and the hand comes over the upper bout.
    wrist = (offset toward the scroll, local y, depth below the knuckles): used once the knuckles
    pass the heel, with the wrist held at least top_z high so the palm clears the top plate."""
    s_z = lambda x: G["z_sn"] + (G["z_bt"] - G["z_sn"]) * (G["x_n"] - x) / (G["x_n"] - G["x_b"])
    kx = G["x_n"] - knuckle[0] - shift
    kz = s_z(kx) - knuckle[2]
    tx = max(G["x_n"] - thumb[0] - shift, heel_x)
    spec = dict(kc=M((kx, knuckle[1], kz)), thumb=M((tx, thumb[1], s_z(tx) - thumb[2])))
    if wrist and kx < heel_x + 0.04:
        spec["wrist"] = M((kx + wrist[0], wrist[1], max(kz - wrist[2], top_z)))
    return spec


def stopping_hand(G, mw, tips, shift, ks, knuckle_out, knuckle_dz, wrist_out, wrist_below, thumb_x, thumb_dz,
                  high_wrist=None, lifted=None, wrist_x=0.012, hand_d=None, curl=None):
    """A left hand stopping strings, in the instrument's own frame (x along the neck toward the scroll,
    y across the strings, z out of the top). ks = the side the knuckles are on (+1/-1 in y): the palm
    faces the neck from that side and the fingers arch over the fingerboard onto the strings.
    Knuckles sit at string height just outside the fingerboard edge, the wrist below the neck; the
    thumb opposite under the neck, stopping at the heel (x = 0) in high positions, where the hand
    comes over the upper bout with the wrist raised beside the body (high_wrist = (out, z))."""
    s_z = lambda x: G["z_sn"] + (G["z_bt"] - G["z_sn"]) * (G["x_n"] - x) / (G["x_n"] - G["x_b"])
    inv = mw.inverted()
    tl = [inv @ Vector(t) for t in tips]
    down = [t for t, up_ in zip(tl, lifted or [False] * 4) if not up_] or tl
    if hand_d is not None:                              # anchored to its position: over its four finger spots
        kx = G["x_n"] - hand_d
    else:                                               # hand centred on the stopping fingers
        kx = sum(t.x for t in down) / len(down) + (0.0 if len(down) == 4 else
             sum(-0.027 + 0.018 * i for i, up_ in enumerate(lifted) if not up_) / len(down))
    kc = Vector((kx, ks * knuckle_out, s_z(kx) + knuckle_dz))
    knuckles = None
    if hand_d is not None:
        # One knuckle level with each finger's spot along the neck (as far as a hand can spread or close),
        # beside the fingerboard and above the strings: each finger arches over and comes straight down,
        # crossing the neck at a right angle - the cellist's hand.
        sc = mw.to_scale().x
        gmin, gmax = KNUCKLE_GAP[0] / sc, KNUCKLE_GAP[1] / sc
        xs = [t.x for t in tl]                          # index nearest the nut (largest x) .. little finger
        span = xs[0] - xs[3]
        if span > 1e-6:
            k = max(3 * gmin, min(3 * gmax, span)) / span
            m = sum(xs) / 4
            xs = [kx + (x - m) * k for x in xs]
        else:
            xs = [kx + (1.5 - i) * gmin for i in range(4)]
        knuckles = [Vector((x, ks * knuckle_out, s_z(x) + knuckle_dz)) for x in xs]
    W = Vector((kx + wrist_x, ks * wrist_out, s_z(kx) - wrist_below))
    if high_wrist is not None:                          # past the heel: over the body
        u = max(0.0, min(1.0, (0.02 - kx) / 0.06))
        Wh = Vector((kx + 0.004, ks * high_wrist[0], high_wrist[1]))     # beside the bout: fingers come ACROSS the neck
        W = W.lerp(Wh, u); kc.z += 0.024 * u; kc.y += ks * 0.006 * u
        if knuckles:
            knuckles = [k + Vector((0, ks * 0.006 * u, 0.024 * u)) for k in knuckles]
    tx = max(kx + thumb_x, min(0.0, kx + 0.045))       # at the heel, or under the fingerboard's edge within reach
    th = Vector((tx, -ks * 0.004, s_z(tx) - thumb_dz))
    R3 = mw.to_3x3()
    if lifted and hand_d is None:                       # a finger not stopping a note curls above the strings, by its knuckle
        # (an anchored hand's spare fingers hover over their own spots instead: tips given 1.2 cm up)
        tips = list(tips)
        for i, up_ in enumerate(lifted):
            if up_:
                kxi = kc.x - (-0.027 + 0.018 * i)
                tips[i] = mw @ Vector((kxi, kc.y - ks * 0.030, max(s_z(kxi) + 0.008, kc.z - 0.010)))
    # the side the fingers curl toward: across the neck and up from knuckles below the strings; for an anchored
    # hand (knuckles above the strings) `curl` = (across, up) in the instrument's frame: over and down
    c = Vector((0, -ks, 0.35)) if curl is None or hand_d is None else Vector((0, -ks * curl[0], curl[1]))
    spec = dict(kc=mw @ kc, wrist=mw @ W, tips=tips, thumb=mw @ th, palm=(R3 @ c).normalized())
    if knuckles:
        spec["knuckles"] = [mw @ k for k in knuckles]
        spec["kc"] = sum(spec["knuckles"], Vector()) / 4
    return spec


KNUCKLE_GAP = (0.016, 0.024)        # a hand's knuckles: as close / as spread as they go along the neck (m)


# The violinist's left hand (stopping_hand's arguments, in the instrument's own frame). The viola is the same
# model scaled 1.15, so its neck sits ~8 cm farther from the player's shoulder: with the violin's hand (also
# scaled up) the straighter arm left the hand bent back, fingers up, at ~66 deg to the forearm (violin ~47).
# The viola's hand is the violinist's size again (divided by the scale) with the wrist drawn back toward
# the player, so it continues the forearm the way the violinist's does.
# The knuckles sit 4.5 cm out from the strings on the E side, 1 cm above them: far enough for the fingers to
# arch over the fingerboard and come straight down (~19 deg off perpendicular; at 3.6 cm out and 1.6 cm up
# the fingers came in at a slant from below, 39 deg; closer and higher, an 8 cm finger hooks back).
LEFT_HAND = {
    "Violin": dict(knuckle_out=0.045, knuckle_dz=0.010, wrist_out=0.034, wrist_below=0.072, thumb_x=0.018,
                   thumb_dz=0.020, high_wrist=(0.082, 0.068), wrist_x=0.012),
}
VIOLA_WRIST = (0.0, 0.060)          # the viola's wrist: toward the player along the neck, below the strings (m)


def _left_hand_args(key, scale):
    if kind(key) != "Viola":
        return LEFT_HAND["Violin"]
    a = {k: v if k == "curl" or v is None else (tuple(x / scale for x in v) if isinstance(v, tuple) else v / scale)
         for k, v in LEFT_HAND["Violin"].items()}             # lengths to the viola's own units; a direction stays
    a["wrist_x"], a["wrist_below"] = VIOLA_WRIST[0] / scale, VIOLA_WRIST[1] / scale
    return a


def hands_violin(state=None, key="Violin"):
    st = state or {}
    G = _violin_geo()
    mw, M = _M(key)
    R3 = mw.to_3x3()
    Zw = (R3 @ Vector((0, 0, 1))).normalized(); Yw = (R3 @ Vector((0, 1, 0))).normalized()
    p, f, l, up = frame(key); right = -l
    stops = st.get("stops", [(0.034, 2, 0.0), (0.060, 3, 0.004), (0.084, 1, 0.0), (0.104, 2, 0.006)])   # (dist from nut, string, lift)
    shift = st.get("shift", 0.0)                                                                       # hand position along the neck
    # the stopping finger presses its string down to the fingerboard
    tips = [mw @ bowed_string_point(G, G["x_n"] - d, s) + Zw * (0.0065 + lift - (press_depth(key, G["x_n"] - d, s) if lift == 0 else 0.0))
            for d, s, lift in stops]
    set_live_strings(key, st.get("strings", {}))
    # knuckles on the E-string side (-y), wrist under the neck, thumb under the G side
    lh = stopping_hand(G, mw, tips, shift, ks=-1, **_left_hand_args(key, mw.to_scale().x),
                       lifted=[lift > 0 for _d, _s, lift in stops] if "stops" in st else None, hand_d=st.get("hand_d"))
    xc = G["x_b"] + (G["fb_end"] - G["x_b"]) * 0.4
    bow_string = st.get("bow_string", 1.5)
    contact = mw @ (bowed_string_point(G, xc, bow_string) + Vector((0, 0, 0.0005)))
    along = Yw if Yw.dot(right) > 0 else -Yw
    tilt = (bow_string - 1.5) * 0.12                         # lower strings -> bow arm rises
    along = (along + Zw * tilt).normalized()
    fd = reachable_frog_dist(key, contact, along, st.get("frog_dist", 0.22))
    frog = contact + along * fd                               # bow position: 0.05 (at the frog) .. 0.70 (at the tip)
    frog, along, Zw = bow_at_rest(key, frog, along, Zw, st.get("bow_rest", 0.0))
    pose_bow(f"{key} Bow", frog, along, Zw)
    rh = bow_grip(frog, along, Zw, f)
    return {"L": lh, "R": rh}, {"L": -UP + right * 0.5 + f * 0.1, "R": rest_pole(key, -UP + right * 0.9, st.get("bow_rest", 0.0))}


def hands_viola(state=None, key="Viola"):
    return hands_violin(state, key=key)


def hands_cello(state=None, key="Cello"):
    st = state or {}
    G = _cello_geo()
    mw, M = _M(key)
    R3 = mw.to_3x3()
    Zc = (R3 @ Vector((0, 0, 1))).normalized(); Yc = (R3 @ Vector((0, 1, 0))).normalized()
    p, f, l, up = frame(key); right = -l
    a_side = -1 if Yc.dot(l) < 0 else 1
    stops = st.get("stops", [(0.074, 2, 0.0), (0.110, 2, 0.0), (0.142, 2, 0.0), (0.174, 2, 0.0)])
    shift = st.get("shift", 0.0)
    tips = [mw @ bowed_string_point(G, G["x_n"] - d, s) + Zc * (0.0085 + lift - (press_depth(key, G["x_n"] - d, s) if lift == 0 else 0.0))
            for d, s, lift in stops]
    set_live_strings(key, st.get("strings", {}))
    # knuckles at the player's-left edge of the neck, fingers curved over onto the strings, thumb behind the
    # neck, wrist behind and to the left (the cello's back faces the player)
    lh = stopping_hand(G, mw, tips, shift, ks=a_side, knuckle_out=0.050, knuckle_dz=0.024, wrist_out=0.070,
                       wrist_below=0.070, thumb_x=0.025, thumb_dz=0.048, high_wrist=(0.19, 0.075),
                       lifted=[lift > 0 for _d, _s, lift in stops] if "stops" in st else None)
    # (the cellist's hand is the model the violin and viola were brought to: it stays as it was, centred on
    # its stopping fingers - anchoring it with one knuckle per spot left her widest stretches ~9 mm short)
    xc = G["x_b"] + (G["fb_end"] - G["x_b"]) * 0.35
    bow_string = st.get("bow_string", 1.5)
    contact = mw @ (bowed_string_point(G, xc, bow_string) + Vector((0, 0, 0.0008)))
    along = Yc if Yc.dot(right) > 0 else -Yc
    along = (along - UP * 0.15 + Zc * (bow_string - 1.5) * 0.12).normalized()
    frog = contact + along * reachable_frog_dist(key, contact, along, st.get("frog_dist", 0.30))
    frog, along, Zb = bow_at_rest(key, frog, along, Zc, st.get("bow_rest", 0.0))
    pose_bow(f"{key} Bow", frog, along, Zb)
    rh = bow_grip(frog, along, Zb, f)
    return {"L": lh, "R": rh}, {"L": l * 1.0 - UP * 0.25, "R": rest_pole(key, -UP + right * 0.7, st.get("bow_rest", 0.0))}


# ---- chromatic finger pianos (49 tines, piano layout) ----
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_ACC = {1, 3, 6, 8, 10}
FP_SPEC = {   # K (size), lowest MIDI, tine width, thickness, solder radius, natural pitch
    "Finger Piano": (1.0, 48, 0.0055, 0.0012, 0.0022, 0.0145),
    "Bass Finger Piano": (3.0, 24, 0.013, 0.0030, 0.0066, 0.0435),
    "Finger Piano 2": (1.0, 48, 0.0055, 0.0012, 0.0022, 0.0145),
}


def tine_length(f, b, h, m_tip, E=200e9, rho=7850.0):
    I = b * h ** 3 / 12; A = b * h; lo, hi = 0.004, 0.8
    for _ in range(60):
        L = (lo + hi) / 2
        fL = math.sqrt((3 * E * I / L ** 3) / (m_tip + 0.2357 * rho * A * L)) / (2 * math.pi)
        lo, hi = (L, hi) if fL > f else (lo, L)
    return (lo + hi) / 2


_fp_cache = {}


def fp_tines(key):
    """Every tine of a finger piano, low to high: name, midi, acc, x, tip point (rig-local), bridge y."""
    if key in _fp_cache:
        return _fp_cache[key]
    K, midi0, b, h, sr, pn = FP_SPEC[key]
    m_tip = 8400.0 * (4 / 3) * math.pi * sr ** 3 * 0.6
    notes = []
    for k in range(49):
        midi = midi0 + k; pc = midi % 12
        f = 440.0 * 2 ** ((midi - 69) / 12)
        notes.append(dict(name=f"{NAMES[pc]}{midi // 12 - 1}", midi=midi, acc=pc in _ACC, L=tine_length(f, b, h, m_tip)))
    nat = [n for n in notes if not n["acc"]]
    for j, n in enumerate(nat):
        n["x"] = (j - (len(nat) - 1) / 2) * pn
    for i, n in enumerate(notes):
        if n["acc"]:
            n["x"] = (notes[i - 1]["x"] + notes[i + 1]["x"]) / 2
    Lmax = max(n["L"] for n in notes)
    D = 0.030 * K + 0.022 * K + Lmax + 0.020 * K + 0.022 * K
    Hb = 0.035 * K
    y_tn = -D / 2 + 0.030 * K
    for n in notes:
        tier = 1 if n["acc"] else 0
        dz = 0.010 * K * tier
        y_tip = y_tn + 0.022 * K * tier
        y_b = y_tip + n["L"]
        z0 = Hb + 0.011 * K + h / 2 + dz
        n["y_bridge"] = y_b; n["z0"] = z0
        n["tip"] = Vector((n["x"], y_tip + 0.011 * K, z0 + 0.10 * (y_b - (y_tip + 0.011 * K)) + h / 2))
    _fp_cache[key] = notes
    return notes


FP_SLOPE = 0.10                  # tines rise 10 % from the bridge toward the tip


def build_fp_tines(key):
    """Replace a finger piano's single tine mesh with one object per tine, each pivoting at its
    bridge, so a plucked tine can bend and ring on its own. Same geometry as the stage build."""
    K, midi0, b, h, sr, pn = FP_SPEC[key]
    rig = bpy.data.objects[key]
    col = rig.users_collection[0]
    for ob in [o for o in rig.children if o.name.startswith(f"{key} Tine")]:
        bpy.data.objects.remove(ob, do_unlink=True)
    mats = [bpy.data.materials["Spring Steel Tine"], bpy.data.materials["Solder Drop (tin alloy)"], bpy.data.materials["Tine Marker Red"]]
    tilt = Matrix.Rotation(-math.atan(FP_SLOPE), 4, 'X')
    for n in fp_tines(key):
        y_b, z0, L = n["y_bridge"], n["z0"], n["L"]
        y_tip, y_root = y_b - L, y_b + 0.018 * K
        zl = lambda y: z0 + FP_SLOPE * (y_b - y)
        o = Vector((n["x"], y_b, z0))                         # pivot: where the tine leaves the bridge
        B = sk.Builder()
        yc = (y_root + y_tip) / 2
        B.box(Vector((n["x"], yc, zl(yc))) - o, (b, (y_root - y_tip) * math.sqrt(1 + FP_SLOPE ** 2), h), mi=0, rot=tilt)
        ys = y_tip + 0.0022 * K
        B.sphere(Vector((n["x"], ys, zl(ys) + h / 2 + sr * 0.35)) - o, sr, mi=1, scale=(1.0, 1.1, 0.6), seg=14, rings=8)
        if n["name"].startswith("C") and not n["acc"]:
            ym = y_tip + 0.012 * K
            B.disc(Vector((n["x"], ym, zl(ym) + h / 2 + 0.0002)) - o, b * 0.28, mi=2, seg=12, thick=0.0003)
        ob = B.build(f"{key} Tine {n['name']}", mats, loc=o, collection=col, parent=rig)
        ob["midi"] = n["midi"]; ob["L"] = L
    _tine_objs.pop(key, None)


_tine_objs = {}


TINE_GLOW = (1.0, 0.78, 0.45)    # warm glow of a ringing tine, scaled by how loud it still is


def ensure_tine_glow():
    """Tine steel emits its object's colour (Object Info), so each tine can glow on its own while it
    rings; an object colour of black (the default) leaves plain steel."""
    m = bpy.data.materials["Spring Steel Tine"]
    nt = m.node_tree
    if "Tine Glow" in nt.nodes:
        return
    b = nt.nodes["Principled BSDF"]
    oi = nt.nodes.new("ShaderNodeObjectInfo"); oi.name = oi.label = "Tine Glow"
    nt.links.new(oi.outputs["Color"], b.inputs["Emission Color"])
    b.inputs["Emission Strength"].default_value = 2.0


def set_tine_bends(key, bends, glow=None):
    """bends: {midi: tip deflection in metres, + = pressed down}; glow: {midi: 0..1}.
    Every other tine rests straight and dark."""
    glow = glow or {}
    objs = _tine_objs.get(key)
    if objs is None:
        objs = _tine_objs[key] = [(o, o["midi"], o["L"]) for o in bpy.data.objects[key].children if "midi" in o]
    for ob, midi, L in objs:
        a = bends.get(midi, 0.0) / L
        if ob.rotation_euler.x != a:
            ob.rotation_euler.x = a
        g = glow.get(midi, 0.0)
        col = (TINE_GLOW[0] * g, TINE_GLOW[1] * g, TINE_GLOW[2] * g, 1.0)
        if tuple(ob.color) != col:
            ob.color = col


FP_DIGIT_X = [-0.027 + 0.018 * j for j in range(4)] + [-0.045]   # knuckle offsets index..pinky, thumb (along the hand)


def fp_tip_line(key):
    """(y, z) of the natural tines' tips in the rig frame - the line the fingers work along."""
    nat = [n for n in fp_tines(key) if not n["acc"]]
    return sum(n["tip"].y for n in nat) / len(nat), sum(n["tip"].z for n in nat) / len(nat)


def hands_finger_piano(state=None, key="Finger Piano"):
    """state: {"bend": {midi: metres}, "hover": metres,
               "L"/"R": {"x": hand position along the rig X axis,
                         "digits": {0-3 index..pinky, 4 thumb: {"m": midi, "dy", "dz", "ride"}}}}
    Digits in "digits" are plucking (on or near their tine); every other digit rests in a relaxed
    curve beside them, at hover height, so it is always within the finger's reach."""
    st = state or {}
    notes = fp_tines(key); by_midi = {n["midi"]: n for n in notes}
    nat = [n for n in notes if not n["acc"]]
    mw = bpy.data.objects[key].matrix_world
    R3 = mw.to_3x3()
    Xk = (R3 @ Vector((1, 0, 0))).normalized(); Yk = (R3 @ Vector((0, 1, 0))).normalized(); Zk = (R3 @ Vector((0, 0, 1))).normalized()
    bends = st.get("bend", {})
    set_tine_bends(key, bends, st.get("glow"))
    hover = st.get("hover", 0.010)
    y_line, z_line = fp_tip_line(key)

    def tip(d):
        n = by_midi[d["m"]]
        p = n["tip"]
        if d.get("ride") and bends.get(d["m"]):             # finger on the tip: it moves with the bent tine
            o = Vector((n["x"], n["y_bridge"], n["z0"]))
            p = Matrix.Rotation(bends[d["m"]] / n["L"], 3, 'X') @ (p - o) + o
        return mw @ p + Zk * (0.0085 + d.get("dz", 0.0)) + Yk * d.get("dy", 0.0)
    rest_x = {"L": nat[9]["x"], "R": nat[18]["x"]}
    hands = {}
    for side in ("L", "R"):
        hs = st.get(side, {})
        sgn = 1.0 if side == "R" else -1.0                   # right hand: index -> pinky runs up in pitch (+X)
        ac = Xk * sgn
        digits = hs.get("digits", {})
        targets = {j: tip(d) for j, d in digits.items()}
        # The hand only positions: its knuckles follow the planned hand position (which glides between
        # notes) at a fixed height over the tines, and each pluck is made by the finger alone - the
        # arm never pumps up and down with the notes. (It's a FINGER piano.)
        hx = hs.get("x")
        if hx is None and targets:                           # no plan yet: sit behind the digit being used
            j0 = min(targets)
            hx = (mw.inverted() @ targets[j0]).x - (1.0 if side == "R" else -1.0) * FP_DIGIT_X[j0]
        if hx is None:
            hx = rest_x[side]
        kc = mw @ Vector((hx, y_line, z_line)) + Zk * (0.0085 + hover + 0.05) - Yk * 0.035
        # resting fingers hover over the tines in a relaxed curve, ready to drop
        rest = lambda j: kc - Zk * (0.05 - hover * 0.8) + Yk * 0.035 + ac * FP_DIGIT_X[j] * 1.1
        tips = [targets.get(j, rest(j)) for j in range(4)]
        # Palm down, like a pianist's: the wrist sits behind the knuckles and level with them, in the
        # plane of the instrument, so the fingers reach forward and curl down onto the tines. (Left to
        # the arm, the wrist of a low instrument ends up above the knuckles and the hand hangs palm-back.)
        W = kc - Yk * 0.085 - Zk * 0.012
        if 4 in targets:
            thumb = targets[4]
        else:                                                # resting thumb: curled from its own base (as pose_arm builds it)
            pd = (kc - W).normalized()
            base = W + pd * 0.028 - ac * 0.030
            # a relaxed thumb: forward and a little down, near its full length. (A target only 4 cm away
            # made the fixed-length thumb curl up into a knot beside the index finger.)
            thumb = base + pd * 0.048 - ac * 0.010 - Zk * 0.024
        hands[side] = dict(kc=kc, tips=tips, thumb=thumb, wrist=W)
    return hands, {}


def hands_bass_finger_piano(state=None):
    return hands_finger_piano(state, key="Bass Finger Piano")


# ---- marimba / vibraphone (4 mallets, Stevens grip) ----
MALLET_SETS = {"Marimba": ("Marimba", 0.90, 0.55, 0.18, 0.34, -0.30, 0.075, 0.035),
               "Marimba 2": ("Marimba 2", 0.90, 0.55, 0.18, 0.34, -0.30, 0.075, 0.035),
               "Vibraphone": ("Vibraphone", 0.86, 0.44, 0.19, 0.28, -0.26, 0.070, 0.030)}
# key: (rig, bar top z, hand y offset, head y offset, L hand x, R hand x, mallet spread, head height)
# The marimbas (two players since the stereo split) and the vibraphone play one mallet per hand, gripped in
# the fist (mallet_fist); the outer mallets are hidden.
MALLETS_PER_HAND = {"Marimba": 1, "Marimba 2": 1, "Vibraphone": 1}


def mallet_heads_rest(key):
    rig, top, hy, heady, xl, xr, spread, hz = MALLET_SETS[key]
    o = bpy.data.objects[rig].matrix_world.translation
    tz = o.z + top
    xl, xr = o.x + xl, o.x + xr                 # relative to the instrument wherever it stands (not x = 0)
    if MALLETS_PER_HAND.get(key, 2) == 1:       # one mallet in each hand, a little wider apart
        return {"L": (Vector((xl, o.y + heady, tz + hz)),) * 2, "R": (Vector((xr, o.y + heady, tz + hz)),) * 2}
    return {"L": (Vector((xl - spread, o.y + heady, tz + hz)), Vector((xl + spread, o.y + heady, tz + hz))),
            "R": (Vector((xr + spread, o.y + heady, tz + hz)), Vector((xr - spread, o.y + heady, tz + hz)))}   # (inner, outer)


def hands_mallets(state=None, key="Marimba"):
    """state: {"heads": {"L": (inner, outer), "R": (inner, outer)}} world head positions; hands follow their mallets."""
    st = state or {}
    rig, top, hy, heady, xl, xr, spread, hz = MALLET_SETS[key]
    o = bpy.data.objects[rig].matrix_world.translation
    tz = o.z + top
    heads = st.get("heads")
    thetas = st.get("theta")
    if heads is None:                                        # rest: heads over the bars, hovering
        rest = mallet_heads_rest(key)
        heads = {s: tuple(Vector((h.x, h.y, tz + 0.031)) for h in rest[s]) for s in rest}
    if thetas is None:
        thetas = {"L": (MALLET_HOVER, MALLET_HOVER), "R": (MALLET_HOVER, MALLET_HOVER)}
    set_bar_vibration(key, st.get("bars", {}))
    p, f, l, up = frame(key)
    hands = {}
    for side in ("L", "R"):
        inner, outer = heads[side]                           # where each head meets its bar
        inward = Vector((-1 if side == "L" else 1, 0, 0))
        mid = (inner + outer) / 2
        # The hand is placed from the contact points: the grip sits a fixed distance back along the shafts
        # (toward the player and up). The stroke is the mallet pivoting at the grip - wrist and fingers -
        # so the head swings up to about hand level and comes down hard onto the bar while the hand stays.
        d = (-f * 0.80 + UP * 0.60).normalized()
        # Grip near the butt (~6 cm of the 40 cm shaft behind the hand), less far back when the two heads
        # are spread wide, so the farther head's shaft still reaches into the palm.
        w = (inner - outer).length / 2
        Gc = mid + d * min(0.31, max(0.25, math.sqrt(max(0.0, 0.315 ** 2 - w * w))))
        H = Gc - Vector((0, -0.026, -0.020))
        gi = H + Vector((0, -0.030, -0.018)) + inward * 0.018
        go = H + Vector((0, -0.020, -0.022)) - inward * 0.040
        one = MALLETS_PER_HAND.get(key, 2) == 1
        if one:                                              # one mallet per hand: the outer one is put away
            ob = bpy.data.objects.get(f"{key} Mallet {side} outer")
            if ob and not ob.hide_render:
                ob.hide_render = ob.hide_viewport = True
            # how far out the head is from her body's centre (her stance and lean): far out, the shaft
            # straightens so the hand comes in behind its head instead of out beyond it
            stance = st.get("stance") or {"L": (0.0, 0.0), "R": (0.0, 0.0)}
            centre = p + l * ((stance["L"][0] + stance["R"][0]) / 2 + st.get("lean", 0.0))
            far = (inner - centre).dot(-inward)
            toe = FIST_TOE_IN * max(0.0, min(1.0, (FIST_TOE_OFF[1] - far) / (FIST_TOE_OFF[1] - FIST_TOE_OFF[0])))
            hands[side] = mallet_fist(key, side, inner, thetas[side][0], f, inward, toe)
            continue
        for g, base, ang, tag in ((gi, inner, thetas[side][0], "inner"), (go, outer, thetas[side][1], "outer")):
            v = base - g
            axis = v.cross(UP)
            h = g + (Matrix.Rotation(ang, 3, axis.normalized()) @ v if axis.length > 1e-6 else v)
            ob = bpy.data.objects.get(f"{key} Mallet {side} {tag}")
            if ob:
                ob.matrix_world = Matrix.Translation(h) @ sk.look_rot(g - h)
        hands[side] = dict(kc=H + Vector((0, -0.055, 0.020)),
                           tips=[gi + Vector((0, -0.012, -0.010)), (gi + go) / 2 + Vector((0, -0.010, -0.018)),
                                 go + Vector((0, -0.006, -0.011)), go + Vector((0, 0.012, -0.012))],
                           thumb=gi + Vector((0, -0.004, 0.011)) + inward * 0.004)
    out = FIST_ELBOW_OUT if MALLETS_PER_HAND.get(key, 2) == 1 else 0.8     # how far the elbows go out
    return hands, {"L": -UP + l * out - f * 0.3, "R": -UP - l * out - f * 0.3}


MALLET_HOVER = math.radians(8)

# One mallet per hand, held like a drumstick: palm down, the shaft across the palm from the crook of the
# thumb and index finger to the heel of the hand, every finger wrapped round it, the wrist straight behind
# the knuckles. The stroke turns hand and mallet together about a point behind the wrist: mostly wrist,
# a little forearm, and the grip never changes.
MALLET_LEN = 0.40                   # build_mallets' length
FIST_GRIP = 0.29                    # head to the fulcrum (the butt lies under the heel of the hand)
FIST_RISE = 0.42                    # the shaft climbs toward the hand about 23 deg: hand and forearm nearly level
FIST_TOE_IN = math.radians(20)      # the shaft angles inward from straight ahead, the hand outward of its head
FIST_TOE_OFF = (0.25, 0.55)         # ... less as the head goes out from her centre: all of it within 0.25 m,
                                    # none at 0.55 m (arm's length), so a far reach isn't made longer
FIST_ACROSS = math.radians(40)      # the shaft crosses the palm this far from the hand's own direction
FIST_PIVOT = 0.12                   # the stroke pivots this far behind the wrist
FIST_STROKE = 0.6                   # share of the stroke angle the hand turns (its head swings ~ as far as before)
FIST_PALM = 0.022                   # the shaft runs this far under the knuckles, against the palm
# Fingertip targets this far behind (toward the wrist) and below the shaft, and lower again per finger
# from the index: every finger's middle joint passes under the shaft, so the fingers wrap it (the ring
# and little fingers meet the shaft farther back under the palm and need the deeper curl).
FIST_TIP = (0.025, 0.018)
FIST_TIP_STEP = 0.006
# The elbows rest a little away from the torso (the arm's pole leans out this much from straight down: at
# rest they are ~1.4 x shoulder width apart). Straight down tucked them against the ribs; with the shaft
# crossing the palm at 40 deg the hand still points along the forearm (median wrist angle ~20 deg).
FIST_ELBOW_OUT = 0.4


def mallet_fist(key, side, contact, ang, f, inward, toe=FIST_TOE_IN):
    """Hand targets (and the mallet) for one mallet gripped in the fist; `contact` is where the head meets
    the bar, `ang` the stroke angle (0 = on the bar), `toe` how far the shaft angles inward."""
    d = (-f * math.cos(toe) - inward * math.sin(toe) + UP * FIST_RISE).normalized()
    G = contact + d * FIST_GRIP                              # the fulcrum, between thumb and index finger
    s = -d                                                   # along the shaft, toward the head
    u = (UP - UP.dot(s) * s).normalized()                    # back of the hand
    x = s.cross(u).normalized()
    if x.dot(inward) > 0:                                    # toward the little finger: outward
        x = -x
    ca, sa = math.cos(FIST_ACROSS), math.sin(FIST_ACROSS)
    pd = s * ca + x * sa                                     # wrist -> knuckles
    ac = x * ca - s * sa                                     # index -> little finger
    kc = G + ac * 0.027 + u * FIST_PALM                      # the index knuckle sits right over the fulcrum
    W = kc - pd * 0.085 + u * 0.004                          # wrist in line behind the knuckles
    # the stroke: hand and mallet turn together about a point behind the wrist
    P = W - pd * FIST_PIVOT
    k = s.cross(UP)
    R = Matrix.Rotation(ang * FIST_STROKE, 3, k.normalized()) if k.length > 1e-6 else Matrix.Identity(3)
    rot = lambda p: P + R @ (p - P)
    G, kc, W = rot(G), rot(kc), rot(W)
    s, u, pd, ac = R @ s, R @ u, R @ pd, R @ ac
    head = G + s * FIST_GRIP
    ob = bpy.data.objects.get(f"{key} Mallet {side} inner")
    if ob:
        ob.matrix_world = Matrix.Translation(head) @ sk.look_rot(G - head)
    # Each finger closes round the shaft where it crosses that finger's plane: down in front of it and
    # back under it, the tip ending behind and below, so the finger wraps it instead of pointing at the bars.
    tips = []
    for i in range(4):
        ki = kc + ac * (-0.027 + 0.018 * i)
        t = max(-(MALLET_LEN - FIST_GRIP) + 0.01, ac.dot(ki - G) / ac.dot(s))     # not past the butt
        tips.append(G + s * t - u * (FIST_TIP[1] + FIST_TIP_STEP * i) - pd * FIST_TIP[0])
    thumb = G + s * 0.022 - ac * 0.012 + u * 0.006           # along the inner side of the shaft
    return dict(kc=kc, tips=tips, thumb=thumb, wrist=W, palm=-u)


# ---- live bars: each bar its own object, bending in its first free-free mode after a stroke ----
# (rig, lowest MIDI, count, L0, w_low, w_high, gap, centre gap, top natural, top accidental, thickness, material, old mesh)
BAR_GEO = {"Marimba": ("Marimba", 45, 52, 0.52, 0.068, 0.044, 0.010, 0.020, 0.90, 0.92, 0.022, "Honduran Rosewood", "Marimba Bars"),
           "Marimba 2": ("Marimba 2", 45, 52, 0.52, 0.068, 0.044, 0.010, 0.020, 0.90, 0.92, 0.022, "Honduran Rosewood", "Marimba 2 Bars"),
           "Vibraphone": ("Vibraphone", 53, 37, 0.37, 0.057, 0.043, 0.009, 0.020, 0.86, 0.86, 0.013, "Vibe Bar Aluminium", "Vibraphone Bars")}
BAR_ST = 17                         # stations along a bar
_bar_cache = {}


def _mode1(xi):
    """First bending mode of a free-free bar, ends = +1; nodes at 0.224 and 0.776 of the length."""
    b, s = 4.7300, 0.9825
    v = math.cosh(b * xi) + math.cos(b * xi) - s * (math.sinh(b * xi) + math.sin(b * xi))
    return v / 2.0


def _bar_layout(key):
    rig, m0, K, L0, wl, wh, gap, cen, tn, ta, T, _m, _o = BAR_GEO[key]
    notes = []
    for k in range(K):
        midi = m0 + k
        notes.append(dict(midi=midi, acc=(midi % 12) in _ACC, L=L0 * 2 ** (-k / 24), w=wl - (wl - wh) * k / (K - 1)))
    nat = [n for n in notes if not n["acc"]]
    x = (sum(n["w"] for n in nat) + gap * (len(nat) - 1)) / 2
    for n in nat:
        n["x"] = x - n["w"] / 2; x -= n["w"] + gap
    for i, n in enumerate(notes):
        if n["acc"]:
            n["x"] = (notes[i - 1]["x"] + notes[i + 1]["x"]) / 2
        s = -1 if n["acc"] else 1
        n["y0"], n["y1"] = s * cen, s * (cen + n["L"])
        n["top"] = ta if n["acc"] else tn
    return notes, T


def build_live_bars(key):
    rig_name, *_rest = BAR_GEO[key]
    mat_name, old_name = BAR_GEO[key][11], BAR_GEO[key][12]
    rig = bpy.data.objects[rig_name]
    col = rig.users_collection[0]
    old = bpy.data.objects.get(old_name)
    if old:
        bpy.data.objects.remove(old, do_unlink=True)
    notes, T = _bar_layout(key)
    for n in notes:
        name = f"{key} Bar {n['midi']}"
        o = bpy.data.objects.get(name)
        if o:
            bpy.data.objects.remove(o, do_unlink=True)
        verts, faces = [], []
        for k in range(BAR_ST):
            y = n["y0"] + (n["y1"] - n["y0"]) * k / (BAR_ST - 1)
            for dx, z in ((-1, n["top"] - T), (1, n["top"] - T), (1, n["top"]), (-1, n["top"])):
                verts.append((n["x"] + dx * n["w"] / 2, y, z))
        for k in range(BAR_ST - 1):
            for j in range(4):
                a, b = k * 4 + j, k * 4 + (j + 1) % 4
                faces.append((a, b, b + 4, a + 4))
        faces.append((3, 2, 1, 0)); last = (BAR_ST - 1) * 4
        faces.append((last, last + 1, last + 2, last + 3))
        me = bpy.data.meshes.new(name); me.from_pydata(verts, [], faces)
        me.materials.append(bpy.data.materials.get(mat_name))
        ob = bpy.data.objects.new(name, me); col.objects.link(ob)
        ob.parent = rig; ob.matrix_parent_inverse = Matrix.Identity(4)
        ob["midi"] = n["midi"]
    _bar_cache.pop(key, None)


def set_bar_vibration(key, bars):
    """bars: {midi: signed displacement at the bar ends (m)}; the centre moves the other way, nodes stay."""
    if key not in _bar_cache:
        rig = bpy.data.objects.get(BAR_GEO[key][0])
        objs = {o["midi"]: o for o in (rig.children if rig else []) if "midi" in o and o.name.startswith(f"{key} Bar ")}
        if not objs:
            _bar_cache[key] = None
        else:
            base = {m: [v.co.copy() for v in o.data.vertices] for m, o in objs.items()}
            _bar_cache[key] = (objs, base, {}, [_mode1(k / (BAR_ST - 1)) for k in range(BAR_ST)])
    c = _bar_cache[key]
    if c is None:
        return
    objs, base, last, shape = c
    for m in set(last) | set(bars):
        d = bars.get(m, 0.0)
        if abs(d - last.get(m, 0.0)) < 1e-6 or m not in objs:
            continue
        co = []
        for i, v in enumerate(base[m]):
            co.extend((v.x, v.y, v.z + d * shape[i // 4]))
        me = objs[m].data; me.vertices.foreach_set("co", co); me.update()
        if d == 0.0:
            last.pop(m, None)
        else:
            last[m] = d


def hands_marimba(state=None):
    return hands_mallets(state, "Marimba")


def hands_vibraphone(state=None):
    return hands_mallets(state, "Vibraphone")


# ---- woodwinds: fingers on the keys; state {"lifts": {"L": [4], "R": [4]}} metres above the key ----
def hands_flute(state=None, key="Flute"):
    st = state or {}
    mw, M = _M(key)
    R0 = 0.0095
    kx = lambda n: 0.06 + 0.61 * 2 ** (-n / 12)
    top = lambda x, ang=0.0: (x, math.sin(math.radians(ang)) * (R0 + 0.0050), math.cos(math.radians(ang)) * (R0 + 0.0050))
    R3 = mw.to_3x3(); ax = (R3 @ Vector((1, 0, 0))).normalized(); fr = (R3 @ Vector((0, 0, 1))).normalized()
    lifts = st.get("lifts", {})
    p, f, l, up = frame(key)
    # Both hands play from the FRONT of the flute: the backs of the hands face the audience, the fingers
    # arch over the top onto the keys, the thumbs sit underneath. The left arm crosses in front of the
    # chest to get there, elbow forward - it used to reach from behind and pass through the body.
    away = (f - f.dot(ax) * ax).normalized()
    def front_hand(tips, thumb, out, drop):
        c = sum(tips, Vector()) / 4
        kc = c + away * out + fr * 0.018
        return dict(kc=kc, tips=tips, thumb=thumb, wrist=kc + away * 0.030 - fr * drop)
    # natural 3 cm spacing on the key touches, left hand just past the head joint (the keywork, not the
    # acoustic hole positions, decides where fingers go)
    # Left hand: knuckles in front (audience side), palm toward the player, fingers curling over the
    # top toward him. Right hand: the other way round - knuckles on the player's side, fingers
    # draped over the top toward the audience, thumb underneath. Fingers 2.4 cm apart.
    lh = front_hand(_radial(mw, [top(0.300), top(0.324), top(0.348), top(0.366, 35)], lifts=lifts.get("L")), M((0.322, 0.004, -0.013)), 0.030, 0.105)
    rh = front_hand(_radial(mw, [top(0.470), top(0.494), top(0.518), top(0.548, -30)], lifts=lifts.get("R")), M((0.485, -0.004, -0.013)), -0.034, 0.050)
    rh["wrist"] = Vector(rh["kc"]) - away * 0.070 - fr * 0.035
    # Elbows below the shoulders and forward of the chest, so the left arm passes in FRONT of the body
    # on its way across (checked against the torso: clear by 24 % of its radius at the upper arm).
    # The flute itself is angled ~33 degrees forward of the shoulder line, as flutists hold it.
    return {"L": lh, "R": rh}, {"L": -UP * 0.6 + f * 1.0 + l * 0.3, "R": -UP - l * 0.9 + f * 0.1}


def hands_clarinet(state=None, key="Clarinet"):
    st = state or {}
    mw, M = _M(key)
    p, f, l, up = frame(key)
    hx = lambda n: 0.584 * 2 ** (-n / 12) + 0.02
    rr = lambda x: 0.0125 if x < 0.39 else 0.0130
    fr_ = lambda x, ang=0.0: (x, math.sin(math.radians(ang)) * (rr(x) + 0.0020), math.cos(math.radians(ang)) * (rr(x) + 0.0020))
    latL = 1 if (mw.to_3x3().inverted() @ l).y > 0 else -1
    R3 = mw.to_3x3(); ax = (R3 @ Vector((1, 0, 0))).normalized(); fr = (R3 @ Vector((0, 0, 1))).normalized()
    lifts = st.get("lifts", {})
    # Natural hand spacing, not tone-hole spacing: the keywork brings the holes to the fingers.
    # Left hand (upper joint) 4.2 cm between fingertips, right hand (lower joint) 3.4 cm.
    lh = _side_hand(key, "L", _radial(mw, [fr_(0.300), fr_(0.342), fr_(0.384), fr_(0.402, 70 * latL)], lifts=lifts.get("L")), M(fr_(hx(13), 180)), fr, ax)
    rh = _side_hand(key, "R", _radial(mw, [fr_(0.430), fr_(0.464), fr_(0.498), fr_(0.522, -75 * latL)], lifts=lifts.get("R")), M((0.440, 0, -0.024)), fr, ax)
    return {"L": lh, "R": rh}, {"L": -UP + l * 0.7, "R": -UP - l * 0.7}


_OBOE_PROF = [(0.070, 0.0092), (0.075, 0.0118), (0.30, 0.0128), (0.31, 0.0135), (0.54, 0.0148), (0.55, 0.0158),
              (0.585, 0.0180), (0.615, 0.0200), (0.640, 0.0240), (0.655, 0.0305), (0.662, 0.0345)]


def _orad(x):
    for (x0, r0), (x1, r1) in zip(_OBOE_PROF[:-1], _OBOE_PROF[1:]):
        if x0 <= x <= x1:
            return r0 + (r1 - r0) * (x - x0) / (x1 - x0)
    return _OBOE_PROF[-1][1]


def hands_oboe(state=None, key="Oboe"):
    st = state or {}
    mw, M = _M(key)
    p, f, l, up = frame(key)
    ox = lambda n: 0.735 * 2 ** (-n / 12) - 0.075
    of = lambda x, ang=0.0, lift=0.0048: (x, math.sin(math.radians(ang)) * (_orad(x) + lift), math.cos(math.radians(ang)) * (_orad(x) + lift))
    latL = 1 if (mw.to_3x3().inverted() @ l).y > 0 else -1
    R3 = mw.to_3x3(); ax = (R3 @ Vector((1, 0, 0))).normalized(); fr = (R3 @ Vector((0, 0, 1))).normalized()
    lifts = st.get("lifts", {})
    # Natural spacing, 3 cm between fingertips and the hands ~10 cm apart: the covered keys and
    # their linkages bring the holes to the fingers, so the hands need not stretch along the bore.
    lh = _side_hand(key, "L", _radial(mw, [of(0.300), of(0.330), of(0.360), of(0.376, 75 * latL, 0.004)], lifts=lifts.get("L")), M(of(0.312, 180, 0.012)), fr, ax)
    rh = _side_hand(key, "R", _radial(mw, [of(0.405), of(0.435), of(0.465), of(0.482, -90 * latL, 0.005)], lifts=lifts.get("R")), M(of(0.40, 180, 0.020)), fr, ax)
    return {"L": lh, "R": rh}, {"L": -UP + l * 0.7, "R": -UP - l * 0.7}


BSN_LH = (0.500, 0.465, 0.430)   # wing-joint finger holes (z along the bassoon), index..ring
BSN_RH = (0.235, 0.205, 0.175)   # boot-joint finger holes


def hands_bassoon(state=None, key="Bassoon"):
    st = state or {}
    mw, M = _M(key)
    R3 = mw.to_3x3()
    Zw = (R3 @ Vector((0, 0, 1))).normalized(); Yw = (R3 @ Vector((0, 1, 0))).normalized()
    p, f, l, up = frame(key)
    XW, XL = 0.0, 0.047
    lifts = st.get("lifts", {})

    def hand(side, tips_local, thumb_local, over=0.0):
        lf = lifts.get(side) or [0.0] * 4
        tips = [mw @ Vector(t) + Yw * (0.0078 + lf[i]) for i, t in enumerate(tips_local)]
        c = sum(tips, Vector()) / 4
        lat = shoulders(key)[side] - c; lat -= lat.dot(Zw) * Zw; lat -= lat.dot(Yw) * Yw; lat.normalize()
        # over > 0: the hand sits OVER the front of the joint (knuckles in front of the holes, fingers
        # curling back onto them) instead of round the side, where the long joint would hide it
        kc = c + lat * 0.024 + Yw * over if over else c + lat * 0.048 - Yw * 0.020
        return dict(kc=kc, tips=tips, thumb=mw @ Vector(thumb_local))
    # compact hands, 3.5 / 3 cm between fingertips: left hand low on the wing joint, right hand
    # high on the boot, pinkies on the neighbouring key touches, thumbs on the back keys
    # pinkies rest just past the ring finger (their key touches sit there), not stretched to a far key
    lh = hand("L", [(XW, 0.0182, BSN_LH[0]), (XW, 0.0182, BSN_LH[1]), (XW, 0.0182, BSN_LH[2]), (XW + 0.012, 0.016, BSN_LH[2] - 0.022)], (XW, -0.030, BSN_LH[0] + 0.02))
    rh = hand("R", [(XW, 0.0306, BSN_RH[0]), (XW, 0.0306, BSN_RH[1]), (XW, 0.0306, BSN_RH[2]), (XW + 0.014, 0.028, BSN_RH[2] - 0.022)], (0.02, -0.040, BSN_RH[1]), over=0.04)
    return {"L": lh, "R": rh}, {"L": -UP + l * 0.8, "R": -UP - l * 0.8}


# ---- brass: state {"valves": [0/1 ...]} pressed; trombone {"slide": metres} ----
def hands_trumpet(state=None, key="Trumpet"):
    st = state or {}
    mw, T = _M(key)
    p, f, l, up = frame(key)
    v = st.get("valves", [1, 1, 1])
    press = lambda i: 0.0775 + (0.0 if v[i] else 0.010)
    rh = dict(kc=T((0.160, -0.040, 0.050)), tips=[T((0.130, 0.0, press(0))), T((0.155, 0.0, press(1))), T((0.180, 0.0, press(2))), T((0.206, -0.024, 0.018))],
              thumb=T((0.143, -0.018, -0.0148)))
    lh = dict(kc=T((0.190, 0.034, -0.046)), tips=[T((0.2045, -0.014, z)) for z in (-0.012, -0.035, -0.058, -0.080)], thumb=T((0.090, 0.002, -0.041)))
    return {"L": lh, "R": rh}, {"L": -UP + l * 0.8, "R": -UP - l * 0.9 - f * 0.2}


def hands_tuba(state=None):
    st = state or {}
    key = "Tuba"
    mw, M = _M(key)
    p, f, l, up = frame(key)
    BTN = 0.32 + 0.045
    v = st.get("valves", [1, 1, 1, 1])
    rh = dict(kc=M((0.0, -0.140, BTN + 0.050)),
              tips=[M((x, -0.10, BTN + 0.0078 + (0.0 if v[i] else 0.012))) for i, x in enumerate((-0.06, -0.02, 0.02, 0.06))],
              thumb=M((-0.086, -0.118, 0.17 + 0.10)))
    # left hand wraps the bell branch (x = -0.10) from outside: knuckles beside it, fingertips round the front
    rb = 0.089
    at = lambda deg, r=rb: (-0.10 + r * math.cos(math.radians(deg)), r * math.sin(math.radians(deg)))
    lh = dict(kc=M(at(190, 0.105) + (0.445,)), tips=[M(at(145) + (z,)) for z in (0.475, 0.455, 0.435, 0.415)],
              thumb=M(at(222) + (0.47,)))
    return {"L": lh, "R": rh}, {"L": -UP + l * 0.9, "R": -UP - l * 0.9 - f * 0.2}


_HORN_PADDLES = [Vector((-0.100, -0.050, 0.120)), Vector((-0.076, -0.052, 0.135)), Vector((-0.052, -0.050, 0.145)), Vector((-0.135, -0.040, 0.050))]


def hands_horn(state=None):
    st = state or {}
    key = "French Horn"
    mw, M = _M(key)
    p, f, l, up = frame(key)
    v = st.get("valves", [1, 1, 1, 0])          # 3 finger levers + thumb (Bb side)
    # Left hand: wrist below and behind the lever cluster, knuckles just above the levers, so every
    # finger arches over and curls DOWN onto its lever touch (pinky resting in the hook beside them);
    # before, the knuckles sat under the levers and the fingers pointed up into the air.
    tipsL = [mw @ (_HORN_PADDLES[i] + Vector((0, -0.010 - (0.0 if v[i] else 0.008), 0.010))) for i in (0, 1, 2)]
    tipsL.append(mw @ (_HORN_PADDLES[2] + Vector((0.020, -0.012, -0.008))))
    pc = sum(_HORN_PADDLES[:3], Vector()) / 3
    kc_l = pc + Vector((-0.006, -0.034, 0.026))          # 4-5 cm from the touches: the fingers must curl to reach
    lh = dict(kc=mw @ kc_l, wrist=mw @ (kc_l + Vector((-0.025, -0.040, -0.070))), tips=tipsL,
              thumb=mw @ (_HORN_PADDLES[3] + Vector((0, -0.012 - (0.0 if v[3] else 0.010), 0))))
    rim = Vector((0.36, 0.024, -0.146)); bx = rim.x
    rh = dict(wrist=M((bx + 0.03, rim.y, rim.z - 0.06)), kc=M((bx - 0.03, rim.y, rim.z - 0.065)),
              tips=[M((bx - 0.10, rim.y + dy, rim.z - 0.055)) for dy in (-0.030, -0.010, 0.010, 0.030)],
              thumb=M((bx - 0.05, rim.y + 0.045, rim.z - 0.03)))
    return {"L": lh, "R": rh}, {"L": -UP + l * 0.9, "R": -UP - l * 0.8 + f * 0.1}


def hands_trombone(state=None):
    st = state or {}
    key = "Trombone"
    mw, M = _M(key)
    p, f, l, up = frame(key)
    ext = st.get("slide", 0.06)
    outer = bpy.data.objects.get("Trombone Outer Slide Tubes")
    if outer:
        outer.location.x = ext
    YB = 0.13
    # Left hand grips the slide: all four fingers wrapped round the inner-slide brace (index at the
    # top, round the slide tube itself), thumb over the top of the slide tube. Nothing sticks up.
    # Palm in the gap between the slide and the bell section, clear of the bell brace (x 0.20-0.24),
    # fingers wrapped round the inner-slide brace (x 0.16) so their tips show on the far side, thumb
    # resting on top of the bell brace.
    lh = dict(kc=M((0.150, 0.052, -0.046)), wrist=M((0.160, 0.100, -0.085)),
              tips=[M((0.162, -0.010, -0.010)), M((0.162, -0.011, -0.032)), M((0.162, -0.011, -0.054)), M((0.160, -0.010, -0.074))],
              thumb=M((0.214, 0.064, 0.010)))
    xb = 0.40 + ext
    rh = dict(kc=M((xb, -0.060, -0.045)), tips=[M((xb + 0.008, -0.009, -0.030)), M((xb + 0.004, -0.009, -0.048)), M((xb - 0.002, -0.011, -0.066)), M((xb - 0.010, -0.018, -0.082))],
              thumb=M((xb + 0.004, -0.004, -0.010)))
    return {"L": lh, "R": rh}, {"L": -UP + l * 0.9 - f * 0.2, "R": -UP - l * 0.9}


# Resting winds take the instrument off the lips: (drop m, away from the face m, tilt in degrees about the
# player's left axis through the mouthpiece; + dips a forward-pointing bell). The hands follow, since every
# hands_* function reads the rig's live matrix.
LOWER = {"Flute": (0.055, 0.030, 0.0), "Clarinet": (0.060, 0.035, 0.0), "Oboe": (0.060, 0.035, 0.0),
         "Bassoon": (0.030, 0.045, 0.0), "Trumpet": (0.055, 0.025, 8.0), "Trombone": (0.055, 0.025, 6.0),
         "French Horn": (0.035, 0.040, 0.0), "Tuba": (0.012, 0.040, 0.0)}


# An accent on a woodwind (concert_stage.WindPlayer.accent): the far end of the instrument swings up about
# the lips by this many degrees at full strength - the bell of the clarinet and oboe (and a little of the
# bassoon's), the foot of the flute, which is held sideways and so turns about the way the player faces.
BELL_LIFT = {"Clarinet": 16.0, "Oboe": 14.0, "Flute": 9.0, "Bassoon": 4.0}


def lower_instrument(key, u, lift=0.0):
    """u = 0: at the lips (the rig's saved rest matrix); u = 1: fully lowered.
    lift 0..1: the bell raised for an accent (BELL_LIFT), the mouthpiece staying at the lips."""
    ob = bpy.data.objects.get(key)
    if ob is None:
        return
    if "rest_matrix" not in ob:
        ob["rest_matrix"] = [v for row in ob.matrix_world for v in row]
    r = list(ob["rest_matrix"])
    R = Matrix([r[0:4], r[4:8], r[8:12], r[12:16]])
    if u <= 0.0 and (lift <= 0.0 or key not in BELL_LIFT):
        ob.matrix_world = R
        return
    drop, away, tilt = LOWER[key]
    p, f, l, up = frame(key)
    m = Vector(sk.head_mouth(key))
    M = (Matrix.Translation(f * (away * u) - UP * (drop * u)) @ Matrix.Translation(m)
         @ Matrix.Rotation(math.radians(tilt * u), 4, l) @ Matrix.Translation(-m))
    if lift > 0.0 and key in BELL_LIFT:
        best = None
        for axis in ((f,) if kind(key) == "Flute" else (l,)):
            for sgn in (1.0, -1.0):
                Q = Matrix.Rotation(math.radians(sgn * BELL_LIFT[key] * lift), 4, axis)
                c = _far_end(ob, R, m, Q)
                if best is None or c > best[0]:
                    best = (c, Q)
        M = M @ Matrix.Translation(m) @ best[1] @ Matrix.Translation(-m)
    ob.matrix_world = M @ R


def _far_end(ob, R, m, Q):
    """Height, after turning by Q about the mouth m, of the corner of the rig's bounding box furthest from m."""
    cs = [R @ Vector(c) for c in ob.bound_box]
    if ob.type == 'EMPTY' or max((c - cs[0]).length for c in cs) < 1e-6:
        cs = [R @ ch.matrix_local @ Vector(c) for ch in ob.children for c in ch.bound_box] or [R.translation]
    far = max(cs, key=lambda c: (c - m).length)
    return (Q @ (far - m)).z


# ---- grand piano ----
# The rig is the empty "Piano": its origin is the middle of the keyboard's front edge at the top of the
# white keys, local X runs from the bass to the treble, local Y away from the player into the piano,
# local Z up. The keys are its children, "Piano Key <midi>", each pivoting at its back end.
PIANO_LOW, PIANO_HIGH = 21, 108                  # A0 .. C8
WHITE_W, WHITE_L, WHITE_T = 0.0235, 0.150, 0.020   # a white key: width, visible length, thickness
BLACK_W, BLACK_L, BLACK_RISE = 0.011, 0.095, 0.011  # a black key: width, length, how far it stands above the whites
KEY_DIP = 0.010                                  # a key goes down this far at its front
KEY_GAP = 0.0010
# A curved finger (the first joint nearly level, the second bent down, the last near vertical) puts its tip
# about 2.4 cm in front of its knuckle and 4.2 cm below it: the hand rides there, over the keys it plays.
PIANO_KC_BACK = 0.024                            # knuckles this far toward the player from the fingertips
PIANO_KC_UP = 0.042                              # ... and this far above the fingertips' centres
PIANO_DIGIT_X = [-0.030, -0.010, 0.010, 0.030, -0.052]   # knuckle offsets index..pinky, thumb (along the keys)
_WHITE_INDEX = {}
_i = 0
for _m in range(PIANO_LOW, PIANO_HIGH + 1):
    if (_m % 12) not in _ACC:
        _WHITE_INDEX[_m] = _i
        _i += 1
N_WHITE = _i


def piano_key_x(midi):
    """Centre of a key along the keyboard (rig X), 0 at the middle of the 52 white keys."""
    if midi in _WHITE_INDEX:
        return (_WHITE_INDEX[midi] + 0.5) * WHITE_W - N_WHITE * WHITE_W / 2
    return (_WHITE_INDEX[midi - 1] + 1.0) * WHITE_W - N_WHITE * WHITE_W / 2


def piano_key_spot(midi):
    """(x, y, z) in the rig where a finger plays this key: a white key near its front, a black key on its top."""
    if midi in _WHITE_INDEX:
        return Vector((piano_key_x(midi), -WHITE_L + 0.045, 0.0))
    return Vector((piano_key_x(midi), -BLACK_L + 0.035, BLACK_RISE))


def set_key_dips(key, dips):
    """dips: {midi: 0..1}; every key of the rig is set, so a released key comes back up."""
    ang = math.atan2(KEY_DIP, WHITE_L)
    for m in range(PIANO_LOW, PIANO_HIGH + 1):
        ob = bpy.data.objects.get(f"{key} Key {m}")
        if ob is not None:
            ob.rotation_euler.x = ang * max(0.0, min(1.0, dips.get(m, 0.0)))


def hands_piano(state=None, key="Piano"):
    """state: {"dips": {midi: 0..1},
               "L"/"R": {"x": hand position along the keyboard (rig X, or None: at rest),
                         "digits": {0-3 index..pinky, 4 thumb: {"m": midi, "dz": height above the key, "press": 0..1}}}}
    The hand's knuckles ride at a fixed height over the keys and glide along them (the planned x); each
    note is played by its finger alone, which drops onto the key and follows it down. Idle fingers rest
    curved over the keys beside the working ones."""
    st = state or {}
    ob = bpy.data.objects[key]
    mw = ob.matrix_world
    R3 = mw.to_3x3()
    Xk = (R3 @ Vector((1, 0, 0))).normalized(); Yk = (R3 @ Vector((0, 1, 0))).normalized(); Zk = (R3 @ Vector((0, 0, 1))).normalized()
    set_key_dips(key, st.get("dips", {}))
    hover = 0.012
    rest_x = {"L": piano_key_x(55), "R": piano_key_x(67)}      # G3 and G4: hands at rest either side of middle C
    hands = {}
    for side in ("L", "R"):
        hs = st.get(side, {})
        sgn = 1.0 if side == "R" else -1.0
        ac = Xk * sgn                                            # index -> pinky runs up the keys for the right hand
        digits = hs.get("digits", {})
        targets = {}
        for j, d in digits.items():
            spot = piano_key_spot(d["m"])
            down = KEY_DIP * d.get("press", 0.0) * (1.0 - (spot.y + WHITE_L) / WHITE_L * 0.0)   # the front of the key
            targets[j] = mw @ spot + Zk * (0.0085 + d.get("dz", 0.0) - down)
        hx = hs.get("x")
        if hx is None and targets:
            j0 = min(targets)
            hx = (mw.inverted() @ targets[j0]).x - sgn * PIANO_DIGIT_X[j0]
        if hx is None:
            hx = rest_x[side]
        rest_y = piano_key_spot(PIANO_LOW).y - PIANO_KC_BACK      # a hand over the white keys
        hy = hs.get("y", rest_y)
        # a finger on (or nearly on) its key must stay in front of its knuckle, or it would fold back under the
        # hand: a white key still held while the hand moves in toward the black keys pulls the hand back
        for j, d in digits.items():
            w = 1.0 if d.get("press", 0.0) > 0 else max(0.0, 1.0 - d.get("dz", 0.0) / hover)
            cap = piano_key_spot(d["m"]).y - PIANO_KC_BACK * 0.5
            hy -= max(0.0, hy - cap) * w
        kc = mw @ Vector((hx, hy, hs.get("z", 0.0))) + Zk * (0.0085 + PIANO_KC_UP)
        rest = lambda j: kc - Zk * (PIANO_KC_UP - hover) + Yk * PIANO_KC_BACK + ac * PIANO_DIGIT_X[j] * 1.05
        tips = [targets.get(j, rest(j)) for j in range(4)]
        W = kc - Yk * 0.080 + Zk * 0.004                         # the wrist about level with the knuckles, as pianists hold it
        if 4 in targets:
            thumb = targets[4]
        else:
            pd = (kc - W).normalized()
            base = W + pd * HAND_STYLE[key]["thumb_base"] - ac * 0.030
            thumb = base + pd * 0.046 - ac * 0.016 - Zk * 0.030
        hands[side] = dict(kc=kc, tips=tips, thumb=thumb, wrist=W)
    return hands, {}


HANDS = {
    "Piano": hands_piano,
    "Baritone Flying V": hands_guitar, "Violin": hands_violin, "Viola": hands_viola, "Cello": hands_cello,
    "Finger Piano": hands_finger_piano, "Bass Finger Piano": hands_bass_finger_piano,
    "Finger Piano 2": lambda state=None: hands_finger_piano(state, key="Finger Piano 2"),
    "Marimba": hands_marimba, "Vibraphone": hands_vibraphone,
    "Marimba 2": lambda state=None: hands_mallets(state, "Marimba 2"),
    "Flute": hands_flute, "Clarinet": hands_clarinet, "Oboe": hands_oboe, "Bassoon": hands_bassoon,
    "Trumpet": hands_trumpet, "Tuba": hands_tuba, "French Horn": hands_horn, "Trombone": hands_trombone,
}
for _dst, _src in KIND.items():                              # a second desk: the same hands, on its own rig
    HANDS[_dst] = (lambda fn, k: lambda state=None: fn(state, key=k))(HANDS[_src], _dst)
alias_tables(globals())
alias_tables(vars(cf))


# Blinking: a "Blink" shape key on each head brings the upper lid down over the eye to meet the lower lid.
# The lids are the scaled spheres concert_faces.build_head puts above and below each eyeball; they are
# found again by their exact ellipsoid, so the key can be added to a head already in the .blend.
LID_UP = ((0.0, 0.0070, 0.0010), (0.0140, 0.0131, 0.0066))      # (up, forward offset from the eye), radii
BLINK_REACH = 1.674          # the closed lid's height over its open height (top edge fixed under the brow)
BLINK_BULGE = (1.3, 0.0015)  # ... and it comes forward over the cornea: depth scale, extra forward (m)


def add_blink(key):
    hob = bpy.data.objects.get(body_name(key) + " Head")
    if hob is None or "centre" not in hob:
        return 0
    me = hob.data
    if me.shape_keys and "Blink" in me.shape_keys.key_blocks:
        return 0
    hc, f, l = Vector(hob["centre"]), Vector(hob["fwd"]), Vector(hob["left"])
    right = -l
    (_, du, df), (rx, ry, rz) = LID_UP
    moves = []
    for s in (-1, 1):
        ex = s * 0.032
        ec = hc + right * ex + f * (cf.front_y(ex, 0.022) - 0.0065) + UP * 0.022
        c = ec + UP * du + f * df
        for v in me.vertices:
            d = v.co - c
            X, Y, Z = d.dot(right), d.dot(f), d.dot(UP)
            if abs((X / rx) ** 2 + (Y / ry) ** 2 + (Z / rz) ** 2 - 1.0) < 2e-3:
                Z2 = rz - (rz - Z) * BLINK_REACH
                Y2 = Y * BLINK_BULGE[0] + BLINK_BULGE[1]
                moves.append((v.index, c + right * X + f * Y2 + UP * Z2))
    if not moves:
        return 0
    if not me.shape_keys:
        hob.shape_key_add(name="Basis", from_mix=False)
    kb = hob.shape_key_add(name="Blink", from_mix=False)
    for i, co in moves:
        kb.data[i].co = co
    kb.value = 0.0
    return len(moves)


def pose_head(key, angles=None, blink=0.0):
    """Turn the head (a child of the body, so it rides along with any sway or step) about the base of the
    neck: angles = (yaw, pitch) in radians, + yaw toward the player's left, + pitch looking down."""
    hob = bpy.data.objects.get(body_name(key) + " Head")
    if hob is None or "pivot" not in hob:
        return
    if hob.data.shape_keys and "Blink" in hob.data.shape_keys.key_blocks:
        hob.data.shape_keys.key_blocks["Blink"].value = blink
    yaw, pitch = angles or (0.0, 0.0)
    P, left = Vector(hob["pivot"]), Vector(hob["left"])
    hob.matrix_basis = (Matrix.Translation(P) @ Matrix.Rotation(yaw, 4, UP) @ Matrix.Rotation(pitch, 4, left)
                        @ Matrix.Translation(-P))


def pose(key, state=None, pup=None):
    """Pose one player (and its bow/mallets/slide) for a musical state.
    A violin or viola goes where its player's chin goes: the person's trunk leans with the bow arm's
    reach and the head turns a little, and an instrument left where it was slid about under the chin. So
    it is posed twice: once with the instrument at its seat (its "ofb_chin_base", concert_people.under_chin),
    and again with it moved to where that put the chin."""
    inst = bpy.data.objects.get(key)
    if (inst is not None and "ofb_chin_base" in inst and bpy.data.objects.get(f"Human - {key}") is not None
            and kind(key) != "Piano"):
        import concert_people
        human = concert_people.human_for(key)
        b = list(inst["ofb_chin_base"])
        base = Matrix([b[0:4], b[4:8], b[8:12], b[12:16]])
        inst.matrix_world = base
        _pose(key, state, pup)
        d = human.chin_point() - base @ Vector(concert_people.CHIN_REST)
        if d.length > 0.12:                                   # never thrown across the stage by a bad pose
            d = d.normalized() * 0.12
        inst.matrix_world = Matrix.Translation(d) @ base
    return _pose(key, state, pup)


def _pose(key, state=None, pup=None):
    human = None
    if bpy.data.objects.get(f"Human - {key}") is not None:   # a MakeHuman person sits there
        if kind(key) == "Piano":                             # concert_human.py: the same state moves bones
            import concert_human                              # instead of the puppet
            return concert_human.human_for(key).pose(state)
        import concert_people                                 # everyone else: the puppet is posed, unseen, and
        human = concert_people.human_for(key)                 # the person is laid over its solution
    recs = {"L": {}, "R": {}} if human else {}
    if key in LOWER:
        lower_instrument(key, (state or {}).get("lower", 0.0), (state or {}).get("bell", 0.0))
    hands, pole = HANDS[key](state)
    pup = pup or get_puppet(key)
    if key in BREATHERS:
        body = bpy.data.objects.get(body_name(key))
        if body and body.data.shape_keys:
            body.data.shape_keys.key_blocks["Breath"].value = (state or {}).get("breath", BREATH_REST)
    if key in STEPPERS:
        st = dict(state or {})
        st["_wrists"] = {s: _wrist_for(sh, hands[s]) for s, sh in shoulders(key).items()}
        S = pose_stepper(key, st)
    else:
        shift = Vector((state or {}).get("body_shift", (0.0, 0.0, 0.0)))
        body = bpy.data.objects.get(body_name(key))
        roll, nod = (state or {}).get("sway", (0.0, 0.0))
        p_, f_, l_, _u = frame(key)
        pel = p_ + UP * (0.53 if sk.LAYOUT[key]["seated"] else 0.96)
        Mb = Matrix.Translation(shift + pel) @ Matrix.Rotation(roll, 4, f_) @ Matrix.Rotation(nod, 4, l_) @ Matrix.Translation(-pel)
        if body:
            body.matrix_world = Mb
        S = {side: Mb @ s for side, s in shoulders(key).items()}
    pose_head(key, (state or {}).get("head"), (state or {}).get("blink", 0.0))
    p, f, l, up = frame(key)
    default_pole = {"L": -UP + l * 0.8 - f * 0.3, "R": -UP - l * 0.8 - f * 0.3}
    for side in ("L", "R"):
        dlt = pose_arm(pup, side, S[side], hands[side], pole.get(side, default_pole[side]), recs.get(side))
        if key in MALLET_SETS:
            if dlt.length > 1e-5:                           # the mallets go where the hand goes: never left behind
                for tag in ("inner", "outer"):
                    ob = bpy.data.objects.get(f"{key} Mallet {side} {tag}")
                    if ob:
                        ob.matrix_world = Matrix.Translation(dlt) @ ob.matrix_world
            regrip_mallets(key, side)
    if human:
        body = bpy.data.objects.get(body_name(key))
        human.pose(state, recs, body.matrix_world.copy() if body else Matrix.Identity(4), _FEET.get(key))


# Four-mallet grip, from the posed hand: (mallet, hand joints whose average the shaft passes through).
# Inner mallet in the crook between the thumb tip and the index finger's first joint; outer mallet
# between the middle and ring fingers, held by the curled ring and little fingers.
MALLET_GRIP = (("inner", ("tj1", "f0j0", "f0k")), ("outer", ("f1j0", "f2j0", "f2j1", "f3j1")))


def regrip_mallets(key, side):
    """Re-aim each mallet from its head (where the stroke put it) through the actual posed hand, so the
    shaft runs through the fingers instead of passing a fingertip; the butt end lies in the palm."""
    if MALLETS_PER_HAND.get(key, 2) == 1:       # a single mallet is placed with its fist (mallet_fist)
        return
    bn = body_name(key)
    for tag, joints in MALLET_GRIP:
        ob = bpy.data.objects.get(f"{key} Mallet {side} {tag}")
        js = [bpy.data.objects.get(f"{bn} {side} {j}") for j in joints]
        if ob is None or ob.hide_render or not all(js):
            continue
        grip = sum((j.matrix_world.translation for j in js), Vector()) / len(js)
        h = ob.matrix_world.translation.copy()
        if (grip - h).length > 1e-4:
            ob.matrix_world = Matrix.Translation(h) @ sk.look_rot(grip - h)


# ─────────────────────────────── auxiliary movable objects ───────────────────────────────
def build_mallets(key, shaft_mat, head_mats, length=0.40, head_r=0.021, shaft_r=0.0045):
    col = sk.coll(key if key in ("Marimba", "Marimba 2", "Vibraphone") else "Musicians")
    for side, hm in (("L", head_mats[0]), ("R", head_mats[1])):
        for tag in ("inner", "outer"):
            name = f"{key} Mallet {side} {tag}"
            old = bpy.data.objects.get(name)
            if old:
                bpy.data.objects.remove(old, do_unlink=True)
            B = sk.Builder()
            B.cyl((0, 0, 0), (0, 0, length), shaft_r, mi=0, seg=8)
            B.sphere((0, 0, 0), head_r, mi=1, scale=(1, 1, 0.92), seg=16, rings=10)
            B.build(name, [shaft_mat, hm], collection=col, smooth=True)


def build_bow(name, length, collection):
    """A bow in its own frame: frog at the origin, stick toward -Y (tip at -length), stick side +Z."""
    old = bpy.data.objects.get(name)
    if old:
        bpy.data.objects.remove(old, do_unlink=True)
    stick = bpy.data.materials["Pernambuco Bow Stick"]; hair = bpy.data.materials["Horsehair"]
    ebony = bpy.data.materials["Ebony"]; pearl = bpy.data.materials["Mother of Pearl"]
    frog = Vector((0, 0, 0)); a = Vector((0, 1, 0)); n = Vector((0, 0, 1)); s = Vector((1, 0, 0))
    tip = frog - a * length
    B = sk.Builder()
    B.box((frog + tip) / 2 + n * 0.0005, (0.009 if length < 0.73 else 0.012, length - 0.02, 0.0012), mi=1)
    B.cyl(frog + n * 0.018, tip + n * 0.012, 0.0043, mi=0, seg=10, r2=0.0028)
    B.box(frog + n * 0.010 - a * 0.005, (0.012, 0.045, 0.018), mi=2)
    B.cyl(frog + n * 0.010 - a * 0.005 + s * 0.0062, frog + n * 0.010 - a * 0.005 + s * 0.0066, 0.004, mi=3, seg=12)
    B.cyl(frog + n * 0.018 + a * 0.02, frog + n * 0.018 + a * 0.035, 0.0048, mi=3, seg=10)
    B.box(tip + n * 0.008 + a * 0.004, (0.008, 0.012, 0.018), mi=3)
    return B.build(name, [stick, hair, ebony, pearl], collection=collection, smooth=True)


def build_all(keys=None):
    """Convert players to body + puppet (and movable bows / mallets), posed at rest. Run once, over MCP."""
    load_layout()
    keys = keys or list(PLAYERS)
    for key in keys:
        for ob in [o for o in bpy.data.objects if o.name.startswith(body_name(key))]:
            bpy.data.objects.remove(ob, do_unlink=True)
        build_body(key)
        build_puppet(key)
    for name, key, length in (("Violin Bow", "Violin", 0.745), ("Viola Bow", "Viola", 0.74), ("Cello Bow", "Cello", 0.715),
                              ("Violin 2 Bow", "Violin 2", 0.745), ("Cello 2 Bow", "Cello 2", 0.715)):
        if key in keys:
            build_bow(name, length, sk.coll("Strings (bowed)"))
    if "Marimba" in keys:
        old = bpy.data.objects.get("Marimba Mallets (4)")
        if old:
            bpy.data.objects.remove(old, do_unlink=True)
        build_mallets("Marimba", bpy.data.materials["Birch Shaft"], [bpy.data.materials["Mallet Yarn Navy"], bpy.data.materials["Mallet Yarn Rust"]])
    if "Vibraphone" in keys:
        old = bpy.data.objects.get("Vibraphone Mallets (4)")
        if old:
            bpy.data.objects.remove(old, do_unlink=True)
        build_mallets("Vibraphone", bpy.data.materials["Rattan Shaft"], [bpy.data.materials["Mallet Cord Blue"], bpy.data.materials["Mallet Cord Purple"]],
                      length=0.38, head_r=0.019, shaft_r=0.004)
    bpy.context.view_layer.update()
    for key in keys:
        pose(key)
