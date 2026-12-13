#!/usr/bin/env python3
"""
concert_people.py - MakeHuman people for the whole orchestra, in place of the procedural puppets.

concert_human.py put one MakeHuman person at the piano, with a pianist's hands worked out bone by bone.
This does the same for every other player without a hand-made solver per instrument: the puppet stays on
the stage, unseen, and is posed exactly as before (concert_poses.pose: the bow, the mallets, the valves,
the fingering all come from it), and the person is then laid over the puppet's solution -

  * the body goes where the puppet's body goes (sway, a mallet player's steps), the mouth where the
    puppet's mouth is, so a reed or a mouthpiece still meets the lips and a chin the chinrest;
  * each arm reaches (two-bone IK, the puppet's elbow as the pole) so that the knuckles are where the
    puppet's are, the hand turned as the puppet's palm is;
  * each finger and thumb bends (concert_poses.finger_chain, with this hand's own bone lengths) to put its
    tip where the puppet's fingertip is: on the string, the key, the valve, the bow, the mallet;
  * the legs stand or sit (IK to feet planted on the floor; a mallet player's feet step with the puppet's);
  * the head turns and the eyes blink as the head planner says.

All of it plain forward kinematics (concert_human.FK), a pure function of the music time like the rest.

Three jobs:

  1. BUILD the people (MPFB and its asset packs, in their own Blender profile - see concert_human.py):

       BLENDER_USER_RESOURCES=~/.local/share/ofb-mpfb/userres \\
           blender --background --python concert_people.py -- build --out Orchestra_People.blend [--only "Violin,Oboe"]

     LOOKS below is the cast: sex, age, build, skin, hair, clothes. Everyone is in concert black
     (the packs' suits recoloured, white shirts kept). Textures are packed, at most TEX_MAX pixels a side.

  2. SEAT them on a stage that has the puppets (concert_orchestra.py does this when Orchestra_People.blend
     exists):

       blender --background Alcorcon_Orchestra.blend --python concert_people.py -- \\
           seat --people Orchestra_People.blend --out Alcorcon_Orchestra.blend

  3. POSE at render time: concert_poses.pose() finds "Human - <player>" and calls HumanPlayer.pose with the
     puppet's solution.

A contact sheet of the built people, to choose looks by:

       blender --background Orchestra_People.blend --python concert_people.py -- sheet --out people_sheet.png
"""
import math
import sys
import time
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion, Vector

REPO_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_DIR))
import concert_human as ch            # noqa: E402  (FK, two_bone, frame3)

UP = Vector((0, 0, 1))
PEOPLE = REPO_DIR / "Orchestra_People.blend"
TEX_MAX = 1024                       # the packs' textures are 2-4k; from the house nobody is that close
COLLECTION = "People"

# The cast. age: 0.5 is 25, 0.75 about 50, 1.0 is 90 (MakeHuman's scale). hair_colour: None keeps the
# hairstyle's own painted colour. Women in the packs' women's suits, men in suits and bow ties (the packs'
# dinner jacket is a white one, which concert black leaves white: not used).
_M = dict(sex="male", muscle=0.5, weight=0.5, height=0.5, proportions=0.5, eyebrows="eyebrow001", brown_eyes=True,
          shoes="shoes01")
_F = dict(sex="female", muscle=0.4, weight=0.45, height=0.66, proportions=0.6, eyebrows="eyebrow006", brown_eyes=True,
          shoes="shoes02")
LOOKS = {
    "Violin": dict(_F, age=0.56, race="asian", skin="young_asian_female", hair="braid01", hair_colour="black",
                   clothes="toigo_female_suit"),
    "Violin 2": dict(_M, age=0.70, race="caucasian", skin="middleage_caucasian_male", hair="short02",
                     hair_colour="grey", clothes="toigo_suit_with_jacket_and_bowtie", brown_eyes=False),
    "Viola": dict(_F, age=0.66, race="african", skin="middleage_african_female", hair="afro01", hair_colour=None,
                  clothes="toigo_female_suit_2"),
    "Cello": dict(_F, age=0.60, race="caucasian", skin="young_caucasian_female", hair="long01", hair_colour="brown",
                  clothes="toigo_female_double-breasted_suit", brown_eyes=False),
    "Cello 2": dict(_M, age=0.80, race="caucasian", skin="old_caucasian_male", hair="short01", hair_colour="grey",
                    clothes="toigo_male_suit_3", weight=0.6),
    "Flute": dict(_M, age=0.55, race="asian", skin="young_asian_male", hair="short03", hair_colour="black",
                  clothes="toigo_male_suit_tie_and_jacket"),
    "Flute 2": dict(_F, age=0.62, race="caucasian", skin="middleage_caucasian_female", hair="ponytail01",
                    hair_colour=None, clothes="toigo_female_suit_2", brown_eyes=False),
    "Oboe": dict(_M, age=0.84, race="caucasian", skin="old_caucasian_male", hair="short04", hair_colour="grey",
                 clothes="toigo_suit_with_jacket_and_bowtie", brown_eyes=False),
    "Oboe 2": dict(_F, age=0.60, race="african", skin="young_african_female", hair="bob02", hair_colour="black",
                   clothes="toigo_female_double-breasted_suit"),
    "Clarinet 2": dict(_M, age=0.72, race="asian", skin="middleage_asian_male", hair="short04", hair_colour="grey",
                       clothes="toigo_male_suit_tie_and_jacket"),
    "Bassoon 2": dict(_M, age=0.62, race="caucasian", skin="young_caucasian_male", hair="short02",
                      hair_colour="auburn", clothes="toigo_male_suit_3", brown_eyes=False, height=0.58),
    "Clarinet": dict(_F, age=0.58, race="caucasian", skin="young_caucasian_female2", hair="bob02", hair_colour="auburn",
                     clothes="toigo_female_suit"),
    "Bassoon": dict(_F, age=0.78, race="caucasian", skin="old_caucasian_female", hair="short04", hair_colour="grey",
                    clothes="toigo_female_double-breasted_suit", brown_eyes=False),
    "Trumpet": dict(_M, age=0.60, race="african", skin="young_african_male", hair="short01", hair_colour="black",
                    clothes="toigo_suit_with_jacket_and_bowtie"),
    "Trumpet 2": dict(_M, age=0.74, race="caucasian", skin="middleage_caucasian_male", hair="short03",
                      hair_colour="brown", clothes="toigo_male_double-breasted_suit", weight=0.62),
    "French Horn": dict(_M, age=0.66, race="asian", skin="middleage_asian_male", hair="short02", hair_colour="black",
                        clothes="toigo_male_double-breasted_suit"),
    "Trombone": dict(_M, age=0.58, race="caucasian", skin="young_caucasian_male", hair="short04", hair_colour="brown",
                     clothes="toigo_male_suit_3", height=0.6),
    "Tuba": dict(_F, age=0.68, race="african", skin="middleage_african_female", hair="braid01", hair_colour=None,
                 clothes="toigo_female_suit_2", weight=0.6),
    "Marimba": dict(_F, age=0.55, race="asian", skin="young_asian_female", hair="ponytail01", hair_colour="black",
                    clothes="toigo_female_suit_2"),
    "Marimba 2": dict(_M, age=0.57, race="african", skin="young_african_male", hair="afro01", hair_colour=None,
                      clothes="toigo_male_suit_tie_and_jacket"),
    "Vibraphone": dict(_F, age=0.64, race="caucasian", skin="middleage_caucasian_female", hair="long01",
                       hair_colour="black", clothes="toigo_female_double-breasted_suit"),
    "Finger Piano": dict(_F, age=0.74, race="asian", skin="middleage_asian_female", hair="bob02", hair_colour="black",
                         clothes="toigo_female_suit_2", knees=0.0),      # trousers, and her knees together
    "Finger Piano 2": dict(_M, age=0.64, race="caucasian", skin="middleage_caucasian_male", hair="short01",
                           hair_colour="brown", clothes="toigo_male_suit_3", brown_eyes=False),
    "Bass Finger Piano": dict(_M, age=0.82, race="african", skin="old_african_male", hair="short02",
                              hair_colour="white", clothes="toigo_male_suit_3"),
    "Baritone Flying V": dict(_F, age=0.54, race="caucasian", skin="young_caucasian_female", hair="long01",
                              hair_colour="blond", clothes="toigo_female_suit_2", brown_eyes=False,
                              glasses=dict(frame=(0.62, 0.012, 0.012), lens=(0.006, 0.006, 0.008))),   # dark glasses, red frames
    # the Brandenburg stage's own players (concert_brandenburg.py; built into Brandenburg_People.blend)
    "Violin 3": dict(_F, age=0.60, race="african", skin="young_african_female", hair="ponytail01", hair_colour=None,
                     clothes="toigo_female_suit"),
    "Recorder": dict(_F, age=0.56, race="caucasian", skin="young_caucasian_female2", hair="long01",
                     hair_colour="blond", clothes="toigo_female_suit_2", brown_eyes=False),
    "Double Bass": dict(_M, age=0.72, race="caucasian", skin="middleage_caucasian_male", hair="short02",
                        hair_colour="grey", clothes="toigo_male_double-breasted_suit", weight=0.6),
    "Violin 4": dict(_M, age=0.58, race="asian", skin="young_asian_male", hair="short04", hair_colour="black",
                     clothes="toigo_male_suit_3"),
    "Violin 5": dict(_F, age=0.68, race="caucasian", skin="middleage_caucasian_female", hair="bob02",
                     hair_colour="brown", clothes="toigo_female_double-breasted_suit", brown_eyes=False),
    "Viola 2": dict(_M, age=0.64, race="caucasian", skin="young_caucasian_male", hair="short03", hair_colour="auburn",
                    clothes="toigo_male_suit_tie_and_jacket", brown_eyes=False),
    "Viola 3": dict(_F, age=0.57, race="asian", skin="young_asian_female", hair="ponytail01", hair_colour="black",
                    clothes="toigo_female_suit_2"),
    "Viola 4": dict(_M, age=0.76, race="african", skin="middleage_african_male", hair="short01", hair_colour="grey",
                    clothes="toigo_suit_with_jacket_and_bowtie"),
}
# MakeHuman's arm-length measure, 0..1, for everyone ("arms" in a look overrides it). The default person's
# arm, shoulder to wrist, is 0.49 m and at 1.0 it is 0.63 m; the puppets whose hands these people's hands are laid on have 0.58 m
# (concert_poses.UA + FA), and a violinist at the tip of the bow was 12 cm out of reach.
ARMS = 0.85
# hair colours: what the strands' pattern (mean brightness 1) is multiplied by
HAIR = {"black": (0.030, 0.026, 0.024), "brown": (0.085, 0.048, 0.027), "auburn": (0.15, 0.058, 0.028),
        "blond": (0.50, 0.35, 0.16), "grey": (0.34, 0.34, 0.36), "white": (0.70, 0.70, 0.72)}
BLACK = dict(cloth=0.060, shirt=0.90, rough=0.74, sheen=0.07)       # concert black: wool is not 0 (see concert_human.SUIT)
KEEP_KEYS = ("eyeBlinkLeft", "eyeBlinkRight", "jawOpen", "mouthPucker", "mouthClose", "browDownLeft", "browDownRight",
             "mouthSmileLeft", "mouthSmileRight", "cheekSquintLeft", "cheekSquintRight")
ARKIT = ("brow", "cheek", "eye", "jaw", "mouth", "nose", "tongueOut")


def rig_name(key):
    return f"Human - {key}"


# ═══════════════════════════════ 1. build ═══════════════════════════════
def build(out, only=None):
    import addon_utils
    mod = "bl_ext.user_default.mpfb"
    if not addon_utils.check(mod)[1]:
        bpy.ops.preferences.addon_enable(module=mod)
    from bl_ext.user_default.mpfb.services.faceservice import FaceService
    from bl_ext.user_default.mpfb.services.humanservice import HumanService
    from bl_ext.user_default.mpfb.services.locationservice import LocationService
    from bl_ext.user_default.mpfb.services.objectservice import ObjectService
    data = Path(LocationService.get_user_data())

    def asset(kind, name):
        hit = sorted((data / kind / name).glob("*.mhclo")) if name else []
        if name and not hit:
            raise SystemExit(f"[people] no {kind} asset {name!r} under {data / kind}")
        return str(hit[0].relative_to(data / kind)) if hit else ""

    keys = [k for k in LOOKS if not only or k in only]
    if only and Path(out).is_file():                         # some of them again: into the file that has the rest
        bpy.ops.wm.open_mainfile(filepath=str(out))
        for key in keys:
            _remove(key)
    else:
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o, do_unlink=True)
    for n, key in enumerate(keys):
        look, t0 = LOOKS[key], time.time()
        info = HumanService._create_default_human_info_dict()
        ph = info["phenotype"]
        ph.update(gender=1.0 if look["sex"] == "male" else 0.0, age=look["age"], muscle=look["muscle"],
                  weight=look["weight"], height=look["height"], proportions=look["proportions"])
        ph["race"] = {r: (1.0 if r == look["race"] else 0.0) for r in ("asian", "caucasian", "african")}
        info.update(
            name=rig_name(key), rig="default",
            eyes="high-poly/high-poly.mhclo", eyebrows=asset("eyebrows", look["eyebrows"]),
            eyelashes=asset("eyelashes", "eyelashes01"), teeth=asset("teeth", "teeth_base"),
            tongue=asset("tongue", "tongue01"), hair=asset("hair", look["hair"]),
            clothes=[asset("clothes", look["clothes"]), asset("clothes", look["shoes"])],
            skin_mhmat=f"{look['skin']}/{look['skin']}.mhmat", skin_material_type="ENHANCED_SSS",
            eyes_material_type="PROCEDURAL_EYES",
            targets=[{"target": "mindfront_hand_fingers_correction", "value": 1.0},
                     {"target": "jujube_knobby_knuckles", "value": 0.5},
                     {"target": "measure-upperarm-length-incr", "value": look.get("arms", ARMS)},
                     {"target": "measure-lowerarm-length-incr", "value": look.get("arms", ARMS)}])
        settings = HumanService.get_default_deserialization_settings()
        settings["subdiv_levels"] = 0
        before = set(bpy.data.objects)
        body = HumanService.deserialize_from_dict(info, settings)
        rig = ObjectService.find_object_of_type_amongst_nearest_relatives(body, "Skeleton")
        FaceService.load_targets(body, load_microsoft_visemes=False, load_meta_visemes=False, load_arkit_faceunits=True)
        FaceService.interpolate_targets(body)
        mine = [o for o in bpy.data.objects if o not in before]
        rig.name = rig_name(key)
        rig["ofb_human"] = key
        for o in mine:
            if o.type == "MESH":
                o.name = f"{rig_name(key)} {o.name.split('.', 1)[-1]}"
                o["ofb_part"] = o.name.split(" ")[-1]
                _slim_keys(o)
                _no_subdivision(o)
        if look.get("glasses"):
            mine.append(_glasses(rig, key, look["glasses"], next((o for o in mine if o.get("ofb_part") == "body"), None)))
        _colour(mine, look)
        _eyes(mine, look, data)
        _concert_black(mine, look)
        ch.SKIN and _skin(mine)
        print(f"[people] {n + 1}/{len(keys)} {key}: {look['sex']}, {look['skin']}, {look['hair']}, {look['clothes']} "
              f"({time.time() - t0:.0f} s)", flush=True)
    _textures()
    bpy.ops.wm.save_as_mainfile(filepath=str(out), compress=True)
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    print(f"[people] {len(keys)} people, {len(meshes)} meshes, {sum(len(o.data.polygons) for o in meshes)} faces, "
          f"{len(bpy.data.images)} images -> {out} ({Path(out).stat().st_size / 1e6:.0f} MB)")


def _remove(key):
    rig = bpy.data.objects.get(rig_name(key))
    if rig is not None:
        for o in list(rig.children_recursive) + [rig]:
            bpy.data.objects.remove(o, do_unlink=True)


def _no_subdivision(ob):
    """No Subdivision Surface on anyone. With it (render level 1) one EEVEE frame of the 22 took 10 GB and
    30 s, and each further frame of an animation another 0.8 GB until the machine was out of memory
    (29 Nov 2026: fs1 froze at frame 12 or so); without it 2.2 GB and 10 s, and no growth. The base mesh,
    smooth shaded, is enough for any shot the stage cameras have."""
    for m in list(ob.modifiers):
        if m.type == "SUBSURF":
            ob.modifiers.remove(m)


def _slim_keys(ob):
    """Of the 52 face units only the few that are used: each is a copy of the mesh."""
    sk = ob.data.shape_keys
    if not sk:
        return
    for kb in list(sk.key_blocks):
        if kb.name.startswith(ARKIT) and kb.name not in KEEP_KEYS:
            ob.shape_key_remove(kb)


def _colour(objs, look):
    for o in objs:
        if o.type != "MESH":
            continue
        for sl in o.material_slots:
            nt = sl.material.node_tree if sl.material else None
            if not nt:
                continue
            for n in nt.nodes:
                if n.bl_idname == "ShaderNodeGroup" and "IrisMajorColor" in n.inputs and look.get("brown_eyes"):
                    n.inputs["IrisMajorColor"].default_value = (0.20, 0.09, 0.03, 1)
                    n.inputs["IrisMinorColor"].default_value = (0.07, 0.03, 0.012, 1)
            mix, bsdf = nt.nodes.get("diffuseIntensity"), nt.nodes.get("Principled BSDF")
            if mix and bsdf and look["hair"] in o.name and look.get("hair_colour"):
                # the hairstyle's texture, as a pattern of strands only: its colour taken out and its
                # brightness brought to 1 on average, then the colour (a black-painted style tinted grey
                # stayed black: of five grey heads one looked grey)
                tint = HAIR[look["hair_colour"]]
                tex = nt.nodes.get("diffuseTexture")
                hs = nt.nodes.new("ShaderNodeHueSaturation")
                hs.inputs["Saturation"].default_value = 0.0
                hs.inputs["Value"].default_value = 1.0 / max(_mean_light(tex.image if tex else None), 0.02)
                mul = nt.nodes.new("ShaderNodeMixRGB"); mul.blend_type = "MULTIPLY"
                mul.inputs[0].default_value = 1.0; mul.inputs[2].default_value = (*tint, 1)
                nt.links.new(mix.outputs[0], hs.inputs["Color"]); nt.links.new(hs.outputs[0], mul.inputs[1])
                nt.links.new(mul.outputs[0], bsdf.inputs["Base Color"])


def _eyes(objs, look, data):
    """Painted eyes (the packs' eye textures) in place of MPFB's procedural ones, which EEVEE draws as a
    blank grey shell: the iris is under a glass layer it does not see through. "eyes" in a look names the
    colour (data/eyes/materials/<colour>_eye.png); otherwise brown, or blue for brown_eyes=False."""
    colour = look.get("eyes") or ("brown" if look.get("brown_eyes") else "blue")
    path = data / "eyes" / "materials" / f"{colour}_eye.png"
    name = f"Eyes {colour}"
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        nt = mat.node_tree
        bsdf = nt.nodes["Principled BSDF"]
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(str(path), check_existing=True)
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
        bsdf.inputs["Roughness"].default_value = 0.12
        bsdf.inputs["Specular IOR Level"].default_value = 0.6
    for o in objs:
        if o.type == "MESH" and o.name.endswith("high-poly"):
            for sl in o.material_slots:
                sl.material = mat


GLASSES = dict(half_w=0.0245, half_h=0.0190, rim=0.0040, deep=0.0040, clear=0.0020, back=0.090, squareness=3.0)


def _glasses(rig, key, spec, body=None):
    """Glasses, made here (the packs have none): two lenses and their rims in front of the eyes, a bridge,
    and temples back to the ears; one mesh, moving with the head bone. spec: frame and lens colours.
    They are fitted to the face (body: its mesh, at rest): the frame stands just clear of the brow, each rim
    is cut back where the nose is in its way, and the temples run outside the head."""
    import bmesh
    from mathutils.bvhtree import BVHTree
    G = GLASSES
    R = rig.data.bones
    eyes = [R[f"eye.{s}"].head_local.copy() for s in "LR"]
    fwd = sum((R[f"eye.{s}"].matrix_local.to_3x3().col[1] for s in "LR"), Vector())      # the way the eyes look,
    fwd = Vector((0.0, fwd.y, 0.0)).normalized()                                           # level and straight ahead
    side = (eyes[0] - eyes[1]).normalized()
    side = (side - side.dot(fwd) * fwd).normalized()
    up = fwd.cross(side).normalized()
    if up.z < 0:
        up = -up
    mid = (eyes[0] + eyes[1]) / 2
    bvh = None
    if body is not None:
        bpy.context.view_layer.update()
        bvh = BVHTree.FromObject(body, bpy.context.evaluated_depsgraph_get())

    def skin(p, d):
        """How far the face reaches along d (from mid), on the line through p; None where there is none."""
        if bvh is None:
            return None
        hit = bvh.ray_cast(p + d * 0.3, -d)[0]
        return None if hit is None else (hit - mid).dot(d)

    bm = bmesh.new()
    n = 28
    e = 2.0 / G["squareness"]                                 # a superellipse: a rounded rectangle
    unit = [(math.copysign(abs(math.cos(a)) ** e, math.cos(a)), math.copysign(abs(math.sin(a)) ** e, math.sin(a)))
            for a in (2 * math.pi * i / n for i in range(n))]

    def bar(a, b, w, h, mat):
        d = (b - a).normalized()
        x = d.cross(up).normalized() * (w / 2)
        y = d.cross(x).normalized() * (h / 2)
        vs = [bm.verts.new(p + sx * x + sy * y) for p in (a, b) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        for q in ((0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)):
            bm.faces.new([vs[i] for i in q]).material_index = mat

    flat = [ey - up * 0.002 for ey in eyes]                   # the lens centres, before they stand out from the face
    hw, hh = G["half_w"] + G["rim"], G["half_h"] + G["rim"]
    # out: the back of the frame clear of the brow, the temple and the cheek (not of the nose: the rims give way to it)
    reach = [0.024]
    for c, sg in zip(flat, (1.0, -1.0)):
        for cx, sy in unit:
            if cx * sg < -0.25 and sy < 0.35:                 # toward the nose, and not above the eye
                continue
            d = skin(c + side * hw * cx + up * hh * sy, fwd)
            if d is not None:
                reach.append(d + G["clear"] + G["deep"] / 2)
    out = min(max(reach), 0.045)
    centres = [c + fwd * out for c in flat]
    for c, c0 in zip(centres, flat):
        cut = []                                              # each spoke of the rim, drawn in until it is off the nose
        for cx, sy in unit:
            f = 1.0
            while f > 0.5:
                d = skin(c0 + side * hw * cx * f + up * hh * sy * f, fwd)
                if d is None or d < out - G["deep"] / 2 - 0.0005:
                    break
                f -= 0.04
            cut.append(f)
        cut = [min(cut[i - 1], cut[i], cut[(i + 1) % n]) * 0.5 + cut[i] * 0.5 for i in range(n)]
        inner = [c + (side * G["half_w"] * cx + up * G["half_h"] * sy) * f for (cx, sy), f in zip(unit, cut)]
        outer = [c + (side * hw * cx + up * hh * sy) * f for (cx, sy), f in zip(unit, cut)]
        lens = bm.faces.new([bm.verts.new(p) for p in inner]); lens.material_index = 1
        for dz in (G["deep"] / 2, -G["deep"] / 2):            # the rim: front and back rings, and the walls between
            ring = [(bm.verts.new(p + fwd * dz), bm.verts.new(q + fwd * dz)) for p, q in zip(inner, outer)]
            for i in range(n):
                (a0, b0), (a1, b1) = ring[i], ring[(i + 1) % n]
                bm.faces.new((a0, a1, b1, b0)).material_index = 0
        for ps in (inner, outer):
            for i in range(n):
                p0, p1 = ps[i], ps[(i + 1) % n]
                h = fwd * (G["deep"] / 2)
                bm.faces.new([bm.verts.new(v) for v in (p0 - h, p1 - h, p1 + h, p0 + h)]).material_index = 0
    cl, cr = centres
    inx = G["half_w"] + G["rim"] * 0.6
    bar(cl - side * inx * 0.8 + up * 0.008, cr + side * inx * 0.8 + up * 0.008, G["deep"], 0.005, 0)   # the bridge
    for c, sg in ((cl, 1.0), (cr, -1.0)):                     # the temples: out past the head, then back along it
        pts = [c + side * sg * (hw - G["rim"] * 0.5) + up * 0.008]
        steps = 7
        for i in range(steps + 1):
            t = i / steps
            p = mid + fwd * (out - 0.004) * (1 - t) - fwd * G["back"] * t + up * (0.006 - 0.004 * t)
            w = skin(p, side * sg)
            lat = max((pts[0] - mid).dot(side * sg) if i == 0 else 0.0, (w if w is not None else 0.062) + 0.003)
            pts.append(p + side * sg * lat)
        for a, b in zip(pts, pts[1:]):
            if (b - a).length > 1e-4:
                bar(a, b, 0.003, 0.006, 0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    me = bpy.data.meshes.new(f"{rig_name(key)} glasses")
    bm.to_mesh(me); bm.free()
    frame = bpy.data.materials.new(f"{rig_name(key)} glasses frame"); frame.use_nodes = True
    b = frame.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*spec["frame"], 1); b.inputs["Roughness"].default_value = 0.25
    lens = bpy.data.materials.new(f"{rig_name(key)} glasses lens"); lens.use_nodes = True
    b = lens.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*spec["lens"], 1); b.inputs["Roughness"].default_value = 0.04
    b.inputs["Specular IOR Level"].default_value = 0.8
    me.materials.append(frame); me.materials.append(lens)
    ob = bpy.data.objects.new(f"{rig_name(key)} glasses", me)
    rig.users_collection[0].objects.link(ob)
    ob.parent = rig
    vg = ob.vertex_groups.new(name="head")
    vg.add(range(len(me.vertices)), 1.0, 'REPLACE')
    ob.modifiers.new("Armature", "ARMATURE").object = rig
    print(f"[people] {key}: glasses {out * 1000:.0f} mm in front of the eyes", flush=True)
    return ob


def _mean_light(img):
    """Mean linear luminance of a texture where it is not transparent."""
    import numpy as np
    if img is None or img.size[0] == 0:
        return 0.2
    px = np.empty(img.size[0] * img.size[1] * 4, np.float32)
    img.pixels.foreach_get(px)
    px = px.reshape(-1, 4)
    lum = (px[:, :3] @ np.array([0.2126, 0.7152, 0.0722], np.float32)) ** 2.2
    w = px[:, 3]
    return float((lum * w).sum() / max(float(w.sum()), 1e-6))


def _skin(objs):
    for o in objs:
        for sl in o.material_slots:
            nt = sl.material.node_tree if sl.material else None
            for n in (nt.nodes if nt else []):
                if n.bl_idname == "ShaderNodeGroup":
                    for k, v in ch.SKIN.items():
                        if k in n.inputs:
                            n.inputs[k].default_value = v


def _concert_black(objs, look):
    """The suit's own texture, recoloured: whatever is light (a shirt, a blouse) stays white, everything
    else - cloth of any colour, stripes, a tie - goes to black wool, keeping a little of its light and dark."""
    import numpy as np
    for o in objs:
        shoes = look["shoes"] in o.name
        if o.type != "MESH" or not (look["clothes"] in o.name or shoes):
            continue
        for sl in o.material_slots:
            mat = sl.material
            nt = mat.node_tree if mat else None
            tex = nt.nodes.get("diffuseTexture") if nt else None
            if tex is None or tex.image is None:
                continue
            src = tex.image
            name = src.name.rsplit(".", 1)[0] + (" black leather" if shoes else " concert black")
            img = bpy.data.images.get(name)
            if img is None:
                W, H = src.size
                px = np.empty(W * H * 4, np.float32)
                src.pixels.foreach_get(px)
                px = px.reshape(H, W, 4)
                rgb = px[..., :3]
                lum = rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32)
                sat = rgb.max(-1) - rgb.min(-1)
                shirt = (lum > 0.55) & (sat < 0.25) & (not shoes)
                k = 9
                c = np.cumsum(np.pad(lum, ((0, 0), (k + 1, k))), 1); soft = (c[:, 2 * k + 1:] - c[:, :-(2 * k + 1)]) / (2 * k + 1)
                c = np.cumsum(np.pad(soft, ((k + 1, k), (0, 0))), 0); soft = (c[2 * k + 1:] - c[:-(2 * k + 1)]) / (2 * k + 1)
                cloth = ~shirt
                var = np.clip((soft / max(float(np.median(soft[cloth])) if cloth.any() else 1.0, 1e-4)) ** 0.5, 0.8, 1.2)
                outp = np.empty_like(px)
                outp[..., 3] = px[..., 3]
                outp[..., :3] = (BLACK["cloth"] * var)[..., None]
                sv = np.clip(lum / max(float(np.median(lum[shirt])) if shirt.any() else 1.0, 1e-4), 0.8, 1.06)[..., None]
                outp[..., :3] = np.where(shirt[..., None], BLACK["shirt"] * sv, outp[..., :3])
                img = bpy.data.images.new(name, W, H, alpha=True)
                img.pixels.foreach_set(outp.ravel())
                img.file_format = "PNG"
                img.pack()
            tex.image = img
            bsdf = nt.nodes.get("Principled BSDF")
            if bsdf:
                for inp in ("Roughness", "Normal"):
                    for l in list(bsdf.inputs[inp].links):
                        nt.links.remove(l)
                bsdf.inputs["Roughness"].default_value = 0.35 if shoes else BLACK["rough"]
                bsdf.inputs["Sheen Weight"].default_value = 0.0 if shoes else BLACK["sheen"]
                bsdf.inputs["Specular IOR Level"].default_value = 0.35


def _textures():
    """Every file texture no bigger than TEX_MAX, and packed; the ones nothing uses any more, gone."""
    for im in list(bpy.data.images):
        if im.users == 0:
            bpy.data.images.remove(im)
            continue
        if im.source == "FILE" and im.size[0] > 0:
            w, h = im.size
            if max(w, h) > TEX_MAX:
                f = TEX_MAX / max(w, h)
                im.scale(max(1, int(w * f)), max(1, int(h * f)))
            if not im.packed_file:
                im.pack()


# ═══════════════════════════════ 2. seat ═══════════════════════════════
HIP_SEATED = 0.57          # a seated player's hip joints above the floor (a 0.48 m stool and 9 cm)
SCALE_LIMITS = (0.86, 1.14)
FOOT_APART = 0.11          # a standing player's ankles, each side of the middle
SEAT_KNEE = 0.035          # a seated player's knees, each this far outside the hip (plus the puppet's knee spread)


def _mouth(fk):
    return (fk.pose("oris05").translation + fk.tail("oris01")) / 2


def _lips(fk):
    """The middle of the line where the lips meet, on the surface."""
    return (fk.tail("oris05") + fk.tail("oris01")) / 2


# How each wind instrument meets the face (place()).
#   brass: the rim of the mouthpiece, found on the instrument itself, is centred on the line of the lips
#     and pressed RIM_PRESS into them. (Placed by the puppet's mouth point, a trumpet's rim was 2 cm inside
#     the head, and every rim sat high, toward the nose.) A rim wider than RIM_MAX times the person's
#     scale - the tuba's, on a small player, reached from chin to nose - is made that size, about the
#     mouthpiece's other end.
#   flute: blown across, not into: the head joint lies in the hollow under the lower lip and the lips are
#     above the embouchure hole - the tube's axis FLUTE_DOWN below the mouth point and FLUTE_OUT in front.
#   reeds (clarinet, oboe, bassoon): the puppet's mouth point, as before - the reed goes between the lips.
RIM_PRESS, RIM_MAX = 0.003, 0.0185
FLUTE_DOWN, FLUTE_OUT = 0.019, 0.004


def _rim(key, f):
    """(the mouthpiece object, rim centre, rim radius, the centre of its other end), world; None without one."""
    rig = bpy.data.objects.get(key)
    mp = next((o for o in (rig.children_recursive if rig else []) if o.type == "MESH" and "Mouthpiece" in o.name), None)
    if mp is None:
        return None
    import concert_stagekit as sk
    m = Vector(sk.head_mouth(key))
    vs = [mp.matrix_world @ v.co for v in mp.data.vertices]
    vs = [v for v in vs if (v - m).length < 0.16]            # a trombone's is one mesh with its slide
    lo = min(v.dot(f) for v in vs)
    near = [v for v in vs if v.dot(f) < lo + 0.004]
    c = sum(near, Vector()) / len(near)
    r = max(((v - c) - (v - c).dot(f) * f).length for v in near)
    hi = max(v.dot(f) for v in vs)
    far = [v for v in vs if v.dot(f) > hi - 0.004]
    return mp, c, r, sum(far, Vector()) / len(far)


REED_IN = 0.024            # an oboe's reed, this far past the lips


def mouth_target(key, f, scale=1.0):
    """-> (where the person's mouth goes, world; "lips" or "mouth": which point of the face that is)."""
    import concert_poses as cp
    import concert_stagekit as sk
    kind = cp.kind(key)
    m = Vector(sk.head_mouth(key))
    if kind == "Flute":
        rig = bpy.data.objects[key]
        o = rig.matrix_world.translation
        ax = (rig.matrix_world.to_3x3() @ Vector((1, 0, 0))).normalized()
        axis = o + ax * (m - o).dot(ax)                       # the tube's axis, level with the mouth
        return axis + UP * FLUTE_DOWN - f * FLUTE_OUT, "mouth"
    if kind == "Oboe":                                       # the double reed goes INTO the mouth: REED_IN of it
        rig = bpy.data.objects.get(key)                       # between the lips (the puppet's mouth point lay
        reed = next((o for o in (rig.children_recursive if rig else [])        # 3 cm above the reed's line)
                     if o.type == "MESH" and "Reed" in o.name), None)
        if reed is not None:
            vs = [reed.matrix_world @ v.co for v in reed.data.vertices]
            top, low = max(v.z for v in vs), min(v.z for v in vs)
            tip = [v for v in vs if v.z > top - 0.003]
            foot = [v for v in vs if v.z < low + 0.003]
            tip, foot = sum(tip, Vector()) / len(tip), sum(foot, Vector()) / len(foot)
            return tip - (tip - foot).normalized() * REED_IN, "mouth"
    rim = _rim(key, f) if kind in ("Trumpet", "Trombone", "Tuba", "French Horn") else None
    if rim is None:
        return m, "mouth"
    mp, c, r, far = rim
    if r > RIM_MAX * scale and "Slide" not in mp.name:
        k = RIM_MAX * scale / r
        from mathutils import Matrix
        mp.matrix_world = Matrix.Translation(far) @ Matrix.Scale(k, 4) @ Matrix.Translation(-far) @ mp.matrix_world
        bpy.context.view_layer.update()
        print(f"[people] {key}: mouthpiece rim {r * 2000:.0f} mm across made {RIM_MAX * scale * 2000:.0f}")
        mp, c, r, far = _rim(key, f)
    return c + f * RIM_PRESS, "lips"


def _lean(fk, lean):
    a = math.atan2(lean, 0.5)
    for n in ("spine05", "spine04", "spine03", "spine02"):
        fk.turn(n, (1, 0, 0), a / 4)


def place(key, rig):
    """The rig's place on the stage: facing as the player faces, the mouth where the puppet's mouth is,
    scaled so the hips are a standing person's leg length (or a stool's height) above the floor."""
    import concert_poses as cp
    import concert_stagekit as sk
    fk = ch.FK(rig)
    _lean(fk, cp.PLAYERS[key][1])
    hip = (fk.rest_head("upperleg01.L") + fk.rest_head("upperleg01.R")) / 2
    p, f, l, up = cp.frame(key)
    seated = sk.LAYOUT[key]["seated"]
    mw, ref = mouth_target(key, f)
    mouth = _lips(fk) if ref == "lips" else _mouth(fk)
    if ref == "lips":                                        # twice: a mouthpiece is fitted to the person's size
        s0 = (mw.z - p.z - HIP_SEATED) / (mouth.z - hip.z) if seated else 1.0
        mw, ref = mouth_target(key, f, max(SCALE_LIMITS[0], min(SCALE_LIMITS[1], s0)))
    if seated:
        s = (mw.z - p.z - HIP_SEATED) / (mouth.z - hip.z)
    else:
        leg = fk.dist("upperleg01.L", "lowerleg01.L") + fk.dist("lowerleg01.L", "foot.L") + fk.rest_head("foot.L").z
        s = (mw.z - p.z) / (mouth.z - hip.z + 0.985 * leg)
    s = max(SCALE_LIMITS[0], min(SCALE_LIMITS[1], s))
    Rz = Matrix.Rotation(math.atan2(f.y, f.x) + math.pi / 2, 4, "Z")      # MPFB faces -Y
    rig.matrix_world = Matrix.Translation(mw) @ Rz @ Matrix.Scale(s, 4) @ Matrix.Translation(-mouth)
    rig["ofb_base"] = [v for row in rig.matrix_world for v in row]
    rig["ofb_scale"] = s
    return s


def seat(people_blend=PEOPLE, keys=None, keep=False):
    """Append the people to the open stage, each over their puppet; the puppets stay, unseen.
    keep: add to the people already seated (a second file of people) instead of replacing them."""
    import concert_poses as cp
    cp.load_layout()
    scene = bpy.context.scene
    old = bpy.data.collections.get(COLLECTION)
    if old and not keep:
        for o in list(old.objects):
            bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.collections.remove(old)
        old = None
    col = old or bpy.data.collections.new(COLLECTION)
    if old is None:
        (bpy.data.collections.get("Concert Stage Set") or scene.collection).children.link(col)
    with bpy.data.libraries.load(str(people_blend), link=False) as (src, dst):
        want = [n for n in src.objects if n.startswith("Human - ")]
        dst.objects = want
    objs = [o for o in dst.objects if o is not None]
    rigs = {o["ofb_human"]: o for o in objs if o.type == "ARMATURE" and "ofb_human" in o}
    seated = []
    own = {key: [rig] + [o for o in objs if o.parent == rig] for key, rig in rigs.items()}   # before any is removed
    for key, rig in rigs.items():
        mine = own[key]
        if (keys and key not in keys) or key not in sk_layout() or bpy.data.objects.get(cp.body_name(key)) is None:
            for o in mine:
                bpy.data.objects.remove(o, do_unlink=True)
            continue
        for o in mine:
            col.objects.link(o)
            _no_subdivision(o)                               # a people file built before 29 Nov 2026 has it
        rig.name = rig_name(key)
        s = place(key, rig)
        for o in bpy.data.objects:                           # the puppet stays, posed and unseen
            if o.name == cp.body_name(key) or o.name.startswith(cp.body_name(key) + " "):
                o.hide_render = True; o.hide_viewport = True
        seated.append(f"{key} x{s:.2f}")
    bpy.context.view_layer.update()
    for key in rigs:
        if bpy.data.objects.get(rig_name(key)) is not None:
            cp.pose(key)
    for key in rigs:
        if bpy.data.objects.get(rig_name(key)) is not None and cp.kind(key) in CHIN_KINDS:
            under_chin(key)
    print(f"[people] seated {len(seated)}: {', '.join(seated)}")
    return seated


def under_chin(key, rounds=3):
    """Bring a violin or viola to its player's chin: the instrument is moved (its hands and bow go with
    it, being placed from it) until CHIN_REST is under the chin of the posed person."""
    import concert_poses as cp
    inst, hum = bpy.data.objects.get(key), bpy.data.objects.get(rig_name(key))
    if inst is None or hum is None or "jaw" not in hum.pose.bones:
        return
    if "ofb_chin_base" in inst:                              # seated again: from scratch
        del inst["ofb_chin_base"]
    moved = Vector()
    for _ in range(rounds):
        bpy.context.view_layer.update()
        chin = hum.matrix_world @ hum.pose.bones["jaw"].tail - UP * CHIN_SKIN
        d = chin - inst.matrix_world @ Vector(CHIN_REST)
        if d.length < 0.002:
            break
        inst.matrix_world = Matrix.Translation(d) @ inst.matrix_world
        moved += d
        bpy.context.view_layer.update()
        cp.pose(key)
    # from here on concert_poses.pose moves it with the chin, frame by frame, from this place
    inst["ofb_chin_base"] = [v for row in inst.matrix_world for v in row]
    print(f"[people] {key}: brought {moved.length * 100:.0f} cm to the chin")


def sk_layout():
    import concert_stagekit as sk
    return sk.LAYOUT


# ═══════════════════════════════ 3. pose ═══════════════════════════════
HEAD_SHARE = (("neck01", 0.2), ("neck02", 0.2), ("neck03", 0.2), ("head", 0.4))
DIGIT_BONE = {0: 2, 1: 3, 2: 4, 3: 5}       # the puppet's finger (index..little) -> MPFB's finger number
PAD = 0.004                # a fingertip target is the pad of the finger, this far under the bone's tip
FACE = {"browDownLeft": 0.15, "browDownRight": 0.15}
WRIST_MAX = math.radians(float(__import__("os").environ.get("OFB_WRIST_MAX", 35.0)))   # hand to forearm, any direction
WRIST_ROUNDS = 6
# A finger leaves its knuckle within these angles of the way the hand points: sideways (a violinist's
# little finger was laid out along the string, 50 degrees from its neighbours), and back over the hand.
FINGER_SIDE = (math.radians(24.0), math.radians(24.0), math.radians(24.0), math.radians(30.0))
FINGER_BACK = math.radians(10.0)
SMILE = {"mouthSmileLeft": 0.75, "mouthSmileRight": 0.75, "cheekSquintLeft": 0.35, "cheekSquintRight": 0.35}
# A violin or viola is held under the chin: the head turned and tipped onto it, the chin on the chinrest
# (CHIN_REST: where the chin goes, in the instrument's own coordinates - beside the tailpiece, on top of
# the rest). seat() brings each instrument to its player's chin; the head then moves little (CHIN_LOOK).
CHIN_KINDS = ("Violin", "Viola")
CHIN_HEAD = (math.radians(24.0), math.radians(7.0), math.radians(9.0))     # turned left, down, tipped left
CHIN_REST = (-0.305, 0.045, 0.050)
CHIN_SKIN = 0.008          # the underside of the chin, below the jaw bone's tip
CHIN_LOOK = 0.2            # how much of a look around these players' heads make
TAP_TOE = math.radians(16.0)       # a tapping foot: the toe this far up, the heel down
REACH_LEAN = math.radians(32.0)   # the most the trunk leans to bring the shoulders to the puppet's (_shoulders)


class HumanPlayer:
    def __init__(self, key, rig):
        import concert_poses as cp
        import concert_stagekit as sk
        self.cp, self.key, self.rig = cp, key, rig
        self.fk = fk = ch.FK(rig)
        b = list(rig["ofb_base"])
        self.base = Matrix([b[0:4], b[4:8], b[8:12], b[12:16]])
        self.scale = float(rig.get("ofb_scale", 1.0))
        self.meshes = [o for o in rig.children_recursive if o.type == "MESH" and o.data.shape_keys]
        self.seated = sk.LAYOUT[key]["seated"]
        self.spread = LOOKS.get(key, {}).get("knees", cp.PLAYERS[key][2])
        self.wind = key in cp.LOWER or key in cp.BREATHERS
        p, f, l, up = cp.frame(key)
        self.p, self.f, self.l = p, f, l
        self.La = {s: fk.dist(f"upperarm01.{s}", f"lowerarm01.{s}") for s in "LR"}
        self.Lf = {s: fk.dist(f"lowerarm01.{s}", f"wrist.{s}") for s in "LR"}
        self.hand0 = {}
        for s, sx in (("L", 1.0), ("R", -1.0)):              # the rest hand: wrist, knuckles, which side is the palm
            w0 = fk.rest_head(f"wrist.{s}")
            mcp = [fk.rest_head(f"finger{n}-1.{s}") for n in (2, 3, 4, 5)]
            mcp0 = sum(mcp, Vector()) / 4
            F0 = ch.frame3(mcp0 - w0, mcp[3] - mcp[0])
            curl = fk.rest_head(f"finger3-3.{s}") + (fk.rest[f"finger3-3.{s}"].to_3x3() @ Vector((0, fk.len[f"finger3-3.{s}"], 0)))
            # the fingers hang slightly curled: the tip of the middle finger lies on the palm's side of the hand's line
            off = (curl - mcp[1]) - (curl - mcp[1]).dot(F0.col[0]) * F0.col[0]
            palm_sign = 1.0 if off.dot(F0.col[2]) > 0 else -1.0
            self.hand0[s] = (w0, mcp0, F0, palm_sign)
        fk.basis, fk.cache = {}, {}
        _lean(fk, cp.PLAYERS[key][1])
        for n in ("eye.L", "eye.R"):
            if n in fk.rest:
                fk.turn(n, (1, 0, 0), math.radians(6.0))
        self.chin = cp.kind(key) in CHIN_KINDS
        if self.chin:
            yaw, pitch, roll = CHIN_HEAD
            for nme, share in HEAD_SHARE:
                fk.turn(nme, (0, 0, 1), yaw * share)
                fk.turn(nme, (1, 0, 0), pitch * share)
                fk.turn(nme, (0, 1, 0), roll * share)
        self.static = dict(fk.basis)
        self.Lt = fk.dist("upperleg01.L", "lowerleg01.L"); self.Ls = fk.dist("lowerleg01.L", "foot.L")
        self.ankle = fk.rest_head("foot.L").z
        self.mirrored = 0
        self._face = None

    # ── legs: feet planted on the floor (world), wherever the body is ──
    def _legs(self, Mi, feet, legs=None):
        """legs: {"L"/"R": (forward, outward, tap)} - a foot moved this far (m) from where it stands, and
        its toe lifted (0..1) for a tap (concert_stage.BodyLife)."""
        fk = self.fk
        legs = legs or {}
        R = Mi.to_3x3()
        fwd, left, up = (R @ self.f).normalized(), (R @ self.l).normalized(), (R @ UP).normalized()
        for s, sg in (("L", 1.0), ("R", -1.0)):
            hip = fk.head(f"upperleg01.{s}")
            if feet and s in feet:                           # a stepping player's ankle, from the puppet
                An = Mi @ Vector(feet[s])
                An = An + up * (self.ankle - 0.09 / self.scale)
                pole = fwd
            elif self.seated:
                reach = self.Lt * 0.97
                hipw = self.rig.matrix_world @ hip
                drop = max(-self.Lt * 0.4, min(self.Lt * 0.5, (hipw.z - self.p.z) / self.scale - self.ankle - self.Ls * 0.98))
                fw = math.sqrt(max(reach * reach - drop * drop, 0.01))
                K = hip + fwd * fw - up * drop + left * sg * (SEAT_KNEE + self.spread)
                An = K - up * self.Ls * 0.98 + fwd * 0.05 + left * sg * 0.02
                floor = (Mi @ Vector((0, 0, self.p.z))).dot(up) - (Mi @ Vector((0, 0, 0))).dot(up)
                pole = fwd + up * 0.8
            else:
                fw_ = self.p + self.l * sg * FOOT_APART + self.f * 0.02
                An = Mi @ Vector((fw_.x, fw_.y, self.p.z)) + up * self.ankle
                pole = fwd
            fo, ou, tap = legs.get(s, (0.0, 0.0, 0.0)) if not (feet and s in feet) else (0.0, 0.0, 0.0)
            An = An + (fwd * fo + left * sg * ou) / self.scale + up * (0.008 * tap)
            K, An = ch.two_bone(hip, An, pole, self.Lt, self.Ls)
            fk.aim(f"upperleg01.{s}", K, tip=fk.head(f"lowerleg01.{s}"))
            fk.aim(f"lowerleg01.{s}", An, tip=fk.head(f"foot.{s}"))
            flat = fk.rest[f"foot.{s}"].to_3x3()                         # flat, pointing the way the body faces
            if tap > 0.0:                                             # the toe up, about the ankle
                flat = Matrix.Rotation(-TAP_TOE * tap, 3, left) @ flat
            fk.set_rot(f"foot.{s}", flat)

    # ── one arm and hand, laid on the puppet's ──
    def _arm(self, s, Mi, r):
        cp, fk = self.cp, self.fk
        R = Mi.to_3x3()
        kc = Mi @ r["kc"]; W = Mi @ r["W"]; E = Mi @ r["E"]
        tips = [Mi @ t for t in r["tips"]]; th = Mi @ r["thumb"]
        pd = (kc - W).normalized()
        ac = (R @ r["ac"]).normalized(); n = (R @ r["n"]).normalized()
        w0, mcp0, F0, palm_sign = self.hand0[s]
        order = [0, 1, 2, 3]
        if (pd.cross(ac)).dot(n) * palm_sign < 0:            # the puppet's hand is the mirror image of a hand on
            ac = -ac; order = [3, 2, 1, 0]                   # this side: index and little finger change places
            self.mirrored += 1
        S = fk.head(f"upperarm01.{s}")
        # The puppet's wrist is a ball: its hand sits at any angle to its forearm (a violinist's bow hand
        # at 130 degrees, a finger piano player's at 70). A person's does not, so the hand is turned about
        # its knuckles - which stay where they are, as do the fingertips - until it is within WRIST_MAX of
        # the line of the forearm; the forearm moves as the wrist does, hence the few rounds.
        for _ in range(WRIST_ROUNDS):
            F1 = ch.frame3(pd, ac)
            Rh = F1 @ F0.inverted()
            Wt = kc - Rh @ (mcp0 - w0)
            pole = E - (S + Wt) / 2
            Ej, Wj = ch.two_bone(S, Wt, pole, self.La[s], self.Lf[s])
            fore = (Wj - Ej).normalized()
            over = fore.angle(pd) - WRIST_MAX
            axis = pd.cross(fore)
            if over <= 0.0 or axis.length < 1e-6:
                break
            q = Quaternion(axis.normalized(), over + math.radians(2.0))
            pd, ac, n = q @ pd, q @ ac, q @ n
        fk.aim(f"upperarm01.{s}", Ej, tip=fk.head(f"lowerarm01.{s}"))
        fk.aim(f"lowerarm01.{s}", Wj, tip=fk.head(f"wrist.{s}"))
        want = Rh @ fk.rest[f"wrist.{s}"].to_3x3()
        m0 = fk.m0(f"wrist.{s}").to_3x3()
        q = (m0.inverted() @ want).to_quaternion()
        ax = (fk.head(f"wrist.{s}") - fk.head(f"lowerarm01.{s}")).normalized()
        twist = 2.0 * math.atan2(Vector((q.x, q.y, q.z)).dot(m0.inverted() @ ax), q.w)
        twist = (twist + math.pi) % (2 * math.pi) - math.pi
        fk.turn(f"lowerarm02.{s}", ax, twist * 0.75)
        fk.set_rot(f"wrist.{s}", want)
        pdh = (sum((fk.head(f"finger{k}-1.{s}") for k in (2, 3, 4, 5)), Vector()) / 4 - fk.head(f"wrist.{s}")).normalized()
        bend = n - pdh
        for i in range(4):
            b1, b2, b3 = (f"finger{DIGIT_BONE[i]}-{j}.{s}" for j in (1, 2, 3))
            T = _finger_reach(fk.head(b1), tips[order[i]] - n * PAD, pdh, n, FINGER_SIDE[i])
            lens = [fk.dist(b2, b1), fk.dist(b3, b2), fk.len[b3]]
            pts = cp.finger_chain(fk.head(b1), T, bend, lens, pdh)
            fk.aim(b1, pts[1], tip=fk.head(b2)); fk.aim(b2, pts[2], tip=fk.head(b3)); fk.aim(b3, pts[3])
        b1, b2, b3 = (f"finger1-{j}.{s}" for j in (1, 2, 3))
        lens = [fk.dist(b2, b1), fk.dist(b3, b2), fk.len[b3]]
        pts = cp.finger_chain(fk.head(b1), th, bend, lens, pdh, coupling=(0.45, 0.55))
        fk.aim(b1, pts[1], tip=fk.head(b2)); fk.aim(b2, pts[2], tip=fk.head(b3)); fk.aim(b3, pts[3])

    def _shoulders(self, Mi, recs):
        """The trunk leans, from the hips, until the middle of the shoulders is where the middle of the
        puppet's is, and the neck takes the lean back out so the head stays level. The person is placed by
        the mouth, and the puppet's shoulders are well forward of a person's under the same head (a
        cellist's by 18 cm, a mallet player's by 12): without this a bow hand was up to 19 cm out of
        reach. Not for the winds: their mouths stay on the reed, and their shoulders are within 3 cm."""
        if self.wind or not (recs.get("L") and recs.get("R")):
            return
        fk = self.fk
        P = fk.head("spine05")
        C = (fk.head("upperarm01.L") + fk.head("upperarm01.R")) / 2 - P
        T = Mi @ ((recs["L"]["S"] + recs["R"]["S"]) / 2) - P
        if C.length < 1e-6 or T.length < 1e-6:
            return
        q = C.rotation_difference(T)
        if q.angle > REACH_LEAN:
            q = Quaternion(q.axis, REACH_LEAN)
        fk.set_rot("spine05", q.to_matrix() @ fk.pose("spine05").to_3x3())
        fk.set_rot("neck01", q.inverted().to_matrix() @ fk.pose("neck01").to_3x3())

    def chin_point(self):
        """Where the chinrest goes: the underside of the chin as last posed, world."""
        return self.rig.matrix_world @ self.fk.tail("jaw") - UP * CHIN_SKIN

    def pose(self, state, recs, body_world, feet=None):
        """recs: {"L"/"R": concert_poses.pose_arm's solution, world}; body_world: the puppet body's matrix
        (identity at rest); feet: a stepping player's ankles, world."""
        st = state or {}
        fk = self.fk
        self.rig.matrix_world = body_world @ self.base
        Mi = self.rig.matrix_world.inverted()
        fk.basis, fk.cache = dict(self.static), {}
        yaw, pitch = st.get("head") or (0.0, 0.0)
        if self.chin:
            yaw, pitch = yaw * CHIN_LOOK, pitch * CHIN_LOOK
        for nme, share in HEAD_SHARE:
            fk.turn(nme, (1, 0, 0), pitch * share)
            fk.turn(nme, (0, 0, 1), yaw * share)
        self._shoulders(Mi, recs)
        for s in "LR":
            if recs.get(s):
                self._arm(s, Mi, recs[s])
        self._legs(Mi, feet, st.get("legs"))
        fk.apply()
        blink = st.get("blink", 0.0)
        face = dict(FACE, eyeBlinkLeft=max(0.08, blink), eyeBlinkRight=max(0.08, blink))
        smile = round(st.get("smile", 0.0), 3)
        for k, v in SMILE.items():
            face[k] = v * smile
        if smile > 0.0:                                       # a smile narrows the eyes a little
            face["eyeBlinkLeft"] = max(face["eyeBlinkLeft"], 0.08 + 0.14 * smile)
            face["eyeBlinkRight"] = max(face["eyeBlinkRight"], 0.08 + 0.14 * smile)
        if face != self._face:
            self._face = face
            for ob in self.meshes:
                kb = ob.data.shape_keys.key_blocks
                for k, v in face.items():
                    if k in kb:
                        kb[k].value = v


def _finger_reach(K, T, fwd, palm, side_max):
    """T, brought within what the finger at knuckle K can point at: no further to either side of the
    hand's line than side_max, and no further back over the hand than FINGER_BACK."""
    d = T - K
    dist = d.length
    if dist < 1e-6:
        return T
    palm = (palm - palm.dot(fwd) * fwd)
    if palm.length < 1e-6:
        return T
    palm.normalize()
    lat = fwd.cross(palm).normalized()
    x, y, z = d.dot(fwd), d.dot(lat), d.dot(palm)
    if x <= 0.0 and z > 0.0:                                  # curled into the palm: as it is
        return T
    x0 = max(x, 1e-4)
    y1 = max(-math.tan(side_max) * x0, min(math.tan(side_max) * x0, y))
    z1 = max(-math.tan(FINGER_BACK) * x0, z)
    if y1 == y and z1 == z and x > 0.0:
        return T
    v = fwd * x0 + lat * y1 + palm * z1
    return K + v.normalized() * dist


_HUMANS = {}


def human_for(key):
    rig = bpy.data.objects.get(rig_name(key))
    if rig is None or "ofb_base" not in rig:
        return None
    h = _HUMANS.get(key)
    if h is None or h.rig != rig:
        h = _HUMANS[key] = HumanPlayer(key, rig)
    return h


# ═══════════════════════════════ contact sheet ═══════════════════════════════
def sheet(out, res=(2400, 1500)):
    """Everyone in the people file in a row or two, front on, for choosing looks."""
    rigs = sorted((o for o in bpy.data.objects if o.type == "ARMATURE" and "ofb_human" in o), key=lambda o: o.name)
    per = math.ceil(len(rigs) / 2) if len(rigs) > 8 else max(1, len(rigs))
    for i, r in enumerate(rigs):
        r.location = ((i % per - (per - 1) / 2) * 0.95, 0.0, -(i // per) * 2.0)
    sc = bpy.context.scene
    rows = math.ceil(len(rigs) / per)
    cam = bpy.data.objects.new("Sheet Camera", bpy.data.cameras.new("Sheet Camera"))
    sc.collection.objects.link(cam)
    cam.data.type = 'ORTHO'
    cam.data.ortho_scale = max(per * 0.95 + 0.3, rows * 2.0 * res[0] / res[1])
    cam.location = (0.0, -10.0, 0.9 - (rows - 1) * 1.0)
    cam.rotation_euler = (math.pi / 2, 0.0, 0.0)
    sc.camera = cam
    for nme, loc, e in (("Key", (-3, -6, 4), 900), ("Fill", (4, -5, 1), 400)):
        L = bpy.data.objects.new(nme, bpy.data.lights.new(nme, 'AREA'))
        L.data.energy, L.data.size = e, 4.0
        L.location = loc
        L.rotation_euler = (Vector((0, 0, 0.9)) - Vector(loc)).to_track_quat('-Z', 'Y').to_euler()
        sc.collection.objects.link(L)
    sc.world = sc.world or bpy.data.worlds.new("World")
    sc.render.engine = 'BLENDER_EEVEE'
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.render.filepath = str(out)
    bpy.ops.render.render(write_still=True)
    print(f"[people] {out}: {', '.join(r['ofb_human'] for r in rigs)}")


def main():
    import argparse
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser(prog="concert_people.py")
    p.add_argument("job", choices=("build", "seat", "sheet"))
    p.add_argument("--out", required=True)
    p.add_argument("--only", default=None, help="build, seat: these players (comma-separated)")
    p.add_argument("--people", default=str(PEOPLE))
    a = p.parse_args(argv)
    only = [k.strip() for k in a.only.split(",")] if a.only else None
    t = time.time()
    out = Path(a.out).resolve()
    if a.job == "build":
        build(out, only)
    elif a.job == "sheet":
        sheet(out)
    else:
        seat(Path(a.people).resolve(), only)
        bpy.context.preferences.filepaths.save_version = 0
        bpy.ops.wm.save_as_mainfile(filepath=str(out))
    print(f"[people] {a.job} done in {time.time() - t:.0f} s")


if __name__ == "__main__":
    main()
