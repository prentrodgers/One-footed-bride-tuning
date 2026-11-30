#!/usr/bin/env python3
"""
concert_audience.py - the audience made once, as a picture, and shown whenever a camera on the stage
looks out at the house.

The cameras that look at the house from the stage (concert_recital's Cam 72 and Cam 73) stand still and
only turn. A camera that only turns sees no parallax, so a picture of the house taken once from where the
camera stands, hung on a card behind the proscenium, is exactly what that camera would have seen - at any
angle of its pan. So the house and its audience need not be rendered for those shots at all, and the
picture can be better than the 661 faceless patrons: it goes through an image model once, offline
(restyle, below), which paints real, varied people where the patrons sit.

Three steps, the first two once per hall:

  1. plate: the house from the plate position, wide (PLATE_HFOV), the stage and proscenium left out:

       blender --background Alcorcon_Orchestra.blend --python concert_audience.py -- plate

     writes audience/plate_raw.png (PLATE_RES) and audience/plate_mask.png, white where the patrons and
     their seats are: the image model is told "an audience" there and "a theatre" everywhere else, so
     no faces grow on the ceiling.

  2. restyle: that picture through ComfyUI (SDXL img2img with the frame's own edges as a ControlNet, as
     comfy_restyle.py does for the stage), coarse to fine (PASSES). One worker is enough (some 35
     tiles, about a minute each on a B580):

       kubectl -n vllm scale deploy comfyui-w4 --replicas=1      # and back to 0 afterwards

       python concert_audience.py restyle --server http://<comfyui pod>:8188

     writes audience/plate.jpg (three quarters of PLATE_RES). Any picture of the same size and view will do in its place.

  2a. detail: the near rows of the finished picture again, enlarged, so the front rows have faces:

       python concert_audience.py detail --server http://<comfyui pod>:8188 [--which centre]

  2b. depth: how far away the first thing is along each line of the plate (audience/plate_depth.exr), so
     the picture, projected back onto the house (paint_house), lands only on what the plate camera saw:

       blender --background Alcorcon_Orchestra.blend --python concert_audience.py -- depth

  3. hang: the card (and its mirror image for the camera on the other side of the stage) into a stage:

       blender --background Alcorcon_Orchestra.blend --python concert_audience.py -- hang --out Alcorcon_Orchestra.blend

     concert_orchestra.py does this itself when audience/plate.jpg exists. The picture is packed into the
     .blend, so the render pods need nothing else.

At render time concert_recital.Recital calls show(camera, house level): for a plate camera the house's own
objects (floors, walls, seats, patrons) are hidden and that camera's card shown, its brightness following
the house lights; for every other camera the cards are hidden and the house is there as built.

The plate position is on the apron, stage right (the audience's left), where Cam 73 stands. The hall is
symmetrical, so the camera on the other side (Cam 72) gets the same picture mirrored.
"""
import argparse
import json
import math
import sys
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_DIR))
AUDIENCE_DIR = REPO_DIR / "audience"
RAW, PLATE = AUDIENCE_DIR / "plate_raw.png", AUDIENCE_DIR / "plate.jpg"
MASK = AUDIENCE_DIR / "plate_mask.png"   # white where the patrons and their seats are in the plate

PLATE_POS = (-5.3, -4.25, 2.2)           # where the plate camera stands (Cam 73; Cam 72 at its mirror image)
PLATE_YAW = -50.0                        # degrees from +x toward +y: the middle of the picture (0 = across the stage)
PLATE_PITCH = 4.0                        # degrees above level
PLATE_HFOV = 104.0                       # degrees: from just past the far proscenium edge round to the near wall
PLATE_RES = (6144, 3456)
PLATE_HOUSE = 2.4                        # house lights for the plate (concert_recital.HOUSE_PRESHOW: all up)
CARD_DIST = 40.0                         # metres from the camera to the card (any distance is right)
CARDS = {"Audience Plate L": ("Cam 73 Pan Pianist to House", 1.0), "Audience Plate R": ("Cam 72 House from Stage Left", -1.0)}
# card brightness = CARD_GAIN x (house level / PLATE_HOUSE) ^ CARD_GAMMA, at least CARD_FLOOR: during the
# music the house is at 0.9 and the audience is lit mostly by what the stage throws back
CARD_GAIN, CARD_GAMMA, CARD_FLOOR = 1.0, 1.0, 0.22
KEEP = ("Hall Proscenium", "Hall Curtain", "Hall Stage")     # hall objects that stay when the house is a picture


# The plates. "side" is the one the cards show (Cam 72 and 73 stand there and at its mirror image).
# "centre" looks straight out from the middle of the apron: it is the first of the pictures projected back
# onto the house (paint_house), since most stage cameras look out from nearer the middle than the corner,
# and it reaches the front rows on both sides, which the side plate and its mirror image see edge-on.
PLATES = {"side": dict(pos=PLATE_POS, yaw=PLATE_YAW, mirror=True),
          "centre": dict(pos=(0.0, -4.25, 2.6), yaw=-90.0, mirror=False)}
PAINT_ORDER = ("centre", "side")


def files(which="side"):
    """{"raw", "mask", "plate", "depth", "tiles"} paths of a plate."""
    t = "" if which == "side" else f"_{which}"
    return dict(raw=AUDIENCE_DIR / f"plate{t}_raw.png", mask=AUDIENCE_DIR / f"plate{t}_mask.png",
                plate=AUDIENCE_DIR / f"plate{t}.jpg", depth=AUDIENCE_DIR / f"plate{t}_depth.exr",
                tiles=AUDIENCE_DIR / f"tiles{t}")


def _axes(which="side"):
    """The plate camera's (forward, right, up), world."""
    from mathutils import Vector
    y, p = math.radians(PLATES[which]["yaw"]), math.radians(PLATE_PITCH)
    f = Vector((math.cos(y) * math.cos(p), math.sin(y) * math.cos(p), math.sin(p)))
    r = f.cross(Vector((0, 0, 1))).normalized()
    return f, r, r.cross(f).normalized()


def house_objects():
    """The house: every hall object but the proscenium, and the patrons."""
    import bpy
    obs = [o for o in bpy.data.collections["Hall"].all_objects if not o.name.startswith(KEEP)]
    return obs + [o for o in bpy.data.objects if o.name.startswith("Patron ")]


# ─────────────────────────────── 1. the plate ───────────────────────────────
def plate(out=RAW, res=PLATE_RES, engine="eevee", samples=64, which="side"):
    import bpy
    from mathutils import Matrix, Vector
    sc = bpy.context.scene
    house = set(house_objects())
    lights = {o for o in bpy.data.objects if o.type == 'LIGHT' and o.name.startswith("House ")}
    for o in bpy.data.objects:                                # only the house, lit by the house lights
        if o.type in ('MESH', 'CURVE', 'FONT', 'LIGHT'):
            o.hide_render = not (o in house or o in lights)
    bpy.data.objects["Stage Controls"]["house"] = PLATE_HOUSE
    for m in bpy.data.materials:                             # a house already painted with an earlier picture:
        for n in (m.node_tree.nodes if m.use_nodes and m.node_tree else []):     # the plate is of the house itself
            if n.bl_idname == "ShaderNodeMixShader" and any(l.from_node.name == "House Plate" for l in n.inputs[0].links):
                n.mute = True
    cam = bpy.data.objects.new("Audience Plate Camera", bpy.data.cameras.new("Audience Plate Camera"))
    sc.collection.objects.link(cam)
    f, r, u = _axes(which)
    cam.matrix_world = Matrix.Translation(Vector(PLATES[which]["pos"])) @ Matrix((r, u, -f)).transposed().to_4x4()
    cam.data.sensor_width = 36.0
    cam.data.lens = 18.0 / math.tan(math.radians(PLATE_HFOV / 2))
    cam.data.clip_start, cam.data.clip_end = 0.1, 100.0
    sc.camera = cam
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.render.resolution_percentage = 100
    if engine == "cycles":
        sc.render.engine = 'CYCLES'
        sc.cycles.samples = samples
        sc.cycles.use_denoising = True
    else:
        sc.render.engine = 'BLENDER_EEVEE'
        sc.eevee.taa_render_samples = samples
    sc.render.image_settings.file_format = 'PNG'
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    sc.render.filepath = str(out)
    bpy.context.view_layer.update()
    bpy.ops.render.render(write_still=True)
    print(f"[audience] {out}: {res[0]}x{res[1]}, {len(house)} house objects, {len(lights)} lights")
    # the mask: the same view, the patrons and seats alone; everything else in the house holds them out
    mask = Path(out).with_name(Path(out).name.replace("_raw", "_mask")) if "_raw" in Path(out).name else MASK
    seated = [o for o in house if o.name.startswith(("Patron ", "Hall Seats"))]
    for o in house:
        o.is_holdout = o not in seated
    sc.render.film_transparent = True
    sc.render.image_settings.color_mode = 'RGBA'
    sc.eevee.taa_render_samples = 8
    sc.render.resolution_percentage = 50
    sc.render.filepath = str(mask)
    bpy.ops.render.render(write_still=True)
    print(f"[audience] {mask}: {len(seated)} patrons and seat blocks")


# ─────────────────────────────── 3. the cards ───────────────────────────────
def _material(image):
    import bpy
    m = bpy.data.materials.get("Audience Plate") or bpy.data.materials.new("Audience Plate")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    tex = nt.nodes.new("ShaderNodeTexImage"); tex.image = image; tex.extension = 'EXTEND'
    em = nt.nodes.new("ShaderNodeEmission"); em.name = "Plate Level"
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(tex.outputs["Color"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return m


def hang(path=PLATE):
    """The two cards, hidden; the picture packed into the .blend."""
    import bpy
    from mathutils import Matrix, Vector
    img = bpy.data.images.get("Audience Plate")
    if img is not None:
        bpy.data.images.remove(img)
    img = bpy.data.images.load(str(path)); img.name = "Audience Plate"
    img.pack()
    mat = _material(img)
    f, r, u = _axes()
    w = CARD_DIST * math.tan(math.radians(PLATE_HFOV / 2))
    h = w * img.size[1] / img.size[0]
    c = Vector(PLATE_POS) + f * CARD_DIST
    col = bpy.data.collections.get("Recital") or bpy.data.collections["Hall"]
    for name, (_cam, sx) in CARDS.items():
        old = bpy.data.objects.get(name)
        if old:
            bpy.data.objects.remove(old, do_unlink=True)
        me = bpy.data.meshes.new(name)
        me.from_pydata([c - r * w - u * h, c + r * w - u * h, c + r * w + u * h, c - r * w + u * h], [], [(0, 1, 2, 3)])
        uv = me.uv_layers.new(name="UVMap")
        for loop, co in zip(uv.data, ((0, 0), (1, 0), (1, 1), (0, 1))):
            loop.uv = co
        me.materials.append(mat)
        ob = bpy.data.objects.new(name, me)
        col.objects.link(ob)
        ob.matrix_world = Matrix.Scale(sx, 4, (1, 0, 0))      # the mirror image, for the camera on the other side
        ob.hide_render = ob.hide_viewport = True
        ob.visible_shadow = False
        for a in ("visible_diffuse", "visible_glossy", "visible_transmission", "visible_volume_scatter"):
            setattr(ob, a, False)                             # a picture: it lights nothing and is in no reflection
    n = paint_house(img)
    print(f"[audience] the picture projected onto the house: {n} materials")
    print(f"[audience] cards hung: {path} ({img.size[0]}x{img.size[1]}), {2 * w:.0f} x {2 * h:.0f} m at {CARD_DIST:g} m")


# ─────────────────────────────── the picture on the house itself ───────────────────────────────
PAINT_FACING = (0.05, 0.30)     # a surface takes the picture when it faces the plate position by more than this
PAINT_GAIN = 1.0
PAINT_ALIGN = 10.0              # how strongly the projector nearest the camera's line of sight wins


DEPTH = AUDIENCE_DIR / "plate_depth.exr"   # how far the first thing in the house is, along each line of the plate
DEPTH_RES = (1280, 720)
DEPTH_TOL = 0.45                 # metres behind that first thing a point may be and still take the picture


def depth(out=DEPTH, res=DEPTH_RES, which="side"):
    """The plate's depth: for each pixel, metres (along the camera's axis) to the first house object.
    The projector needs it to know what the plate camera could not see - the aisle carpet behind a row of
    patrons got those patrons' picture smeared along it. By ray casting (two minutes), once per hall:

        blender --background Alcorcon_Orchestra.blend --python concert_audience.py -- depth
    """
    import bpy
    import numpy as np
    from mathutils import Vector
    sc = bpy.context.scene
    house = set(house_objects())
    was = {o: o.hide_viewport for o in bpy.data.objects}
    for o in bpy.data.objects:                               # ray_cast sees what the viewport would
        if o.type in ('MESH', 'CURVE', 'FONT'):
            o.hide_viewport = o not in house
            o.hide_set(o not in house) if o.name in bpy.context.view_layer.objects else None
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    f, r, u = _axes(which)
    th = math.tan(math.radians(PLATE_HFOV / 2))
    tv = th * PLATE_RES[1] / PLATE_RES[0]
    W, H = res
    px = np.full((H, W, 4), 1000.0, np.float32)
    o = Vector(PLATES[which]["pos"])
    for j in range(H):
        y = ((j + 0.5) / H * 2 - 1) * tv
        for i in range(W):
            x = ((i + 0.5) / W * 2 - 1) * th
            d = (f + r * x + u * y)
            n = d.length
            hit, loc, *_ = sc.ray_cast(dg, o, d / n, distance=120.0)
            if hit:
                px[j, i, :3] = (loc - o).dot(f)
    px[..., 3] = 1.0
    img = bpy.data.images.new("Audience Plate Depth", W, H, alpha=False, float_buffer=True, is_data=True)
    img.pixels.foreach_set(px.ravel())
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    img.filepath_raw = str(out); img.file_format = 'OPEN_EXR'
    img.save()
    for ob, h in was.items():
        ob.hide_viewport = h
    print(f"[audience] {out}: {W}x{H}, {float(px[..., 0].min()):.1f} .. {float(px[..., 0][px[..., 0] < 999].max()):.1f} m")


def _plate_group(image):
    """Node group "House Plate" -> (Color, Fac): the picture as seen from the plate position, thrown back
    onto whatever is shaded (a slide projector standing where the plate camera stood), and how much of it
    this point takes: all of it where the point is in the picture, faces the projector and is the first
    thing on the projector's line (the plate's depth, DEPTH); none otherwise. What the first projector does
    not reach - the far side of every patron, the block of seats turned away from it - a second one at the
    mirror image of the place, with the picture mirrored, does: the hall is symmetrical."""
    import bpy
    from mathutils import Matrix, Vector
    col_ = bpy.data.collections.get("Recital") or bpy.data.collections["Hall"]
    for o_ in [o_ for o_ in bpy.data.objects if o_.name.startswith("Audience Plate Origin")]:
        bpy.data.objects.remove(o_, do_unlink=True)
    projectors = []                                          # (origin, mirror sign, position, picture, depth)
    for which in PAINT_ORDER:
        fl = files(which)
        if which == "side":
            pic = image
        elif fl["plate"].is_file():
            pic = bpy.data.images.load(str(fl["plate"]), check_existing=False); pic.name = f"Audience Plate {which}"
            pic.pack()
        else:
            print(f"[audience] no {fl['plate']}: the {which} plate is not projected")
            continue
        dimg = None
        if fl["depth"].is_file():
            dimg = bpy.data.images.load(str(fl["depth"]), check_existing=False); dimg.name = f"Audience Plate Depth {which}"
            dimg.colorspace_settings.name = "Non-Color"
            dimg.pack()
        else:
            print(f"[audience] no {fl['depth']}: that picture goes on hidden surfaces too (concert_audience.py -- depth)")
        f, r, u = _axes(which)
        pos = PLATES[which]["pos"]
        M = Matrix.Translation(Vector(pos)) @ Matrix((r, u, -f)).transposed().to_4x4()
        for sx in ((1.0, -1.0) if PLATES[which]["mirror"] else (1.0,)):
            org = bpy.data.objects.new(f"Audience Plate Origin {which}{' Mirror' if sx < 0 else ''}", None)
            col_.objects.link(org)
            org.matrix_world = Matrix.Scale(sx, 4, (1, 0, 0)) @ M
            org.hide_render = org.hide_viewport = True
            projectors.append((org, sx, pos, pic, dimg))
    old = bpy.data.node_groups.get("House Plate")
    g = old or bpy.data.node_groups.new("House Plate", "ShaderNodeTree")
    g.nodes.clear()
    if not old:
        g.interface.new_socket("Color", in_out='OUTPUT', socket_type='NodeSocketColor')
        g.interface.new_socket("Fac", in_out='OUTPUT', socket_type='NodeSocketFloat')
    N, L = g.nodes.new, g.links.new

    def math_(op, a, b=None, clamp=False):
        n = N("ShaderNodeMath"); n.operation = op; n.use_clamp = clamp
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                L(v, n.inputs[i])
        return n.outputs[0]

    geo = N("ShaderNodeNewGeometry")
    th = math.tan(math.radians(PLATE_HFOV / 2))
    tv = th * image.size[1] / image.size[0]

    def projector(org, sx, pos, image, dimg):
        tc = N("ShaderNodeTexCoord"); tc.object = org
        xyz = N("ShaderNodeSeparateXYZ"); L(tc.outputs["Object"], xyz.inputs[0])
        d = math_('MULTIPLY', xyz.outputs["Z"], -1.0)                   # metres in front of the projector
        dd = math_('MAXIMUM', d, 0.01)
        uu = math_('ADD', math_('DIVIDE', math_('DIVIDE', xyz.outputs["X"], dd), 2 * th), 0.5)
        vv = math_('ADD', math_('DIVIDE', math_('DIVIDE', xyz.outputs["Y"], dd), 2 * tv), 0.5)
        uv = N("ShaderNodeCombineXYZ"); L(uu, uv.inputs[0]); L(vv, uv.inputs[1])
        tex = N("ShaderNodeTexImage"); tex.image = image; tex.extension = 'EXTEND'
        L(uv.outputs[0], tex.inputs["Vector"])
        fac = math_('GREATER_THAN', d, 0.5)
        for c in (uu, vv):                                              # 1 inside the picture, fading out over its last 2 %
            fac = math_('MULTIPLY', fac, math_('MULTIPLY', math_('MINIMUM', c, math_('SUBTRACT', 1.0, c)), 50.0, clamp=True))
        to = N("ShaderNodeVectorMath"); to.operation = 'SUBTRACT'
        to.inputs[0].default_value = (pos[0] * sx, pos[1], pos[2]); L(geo.outputs["Position"], to.inputs[1])
        nrm = N("ShaderNodeVectorMath"); nrm.operation = 'NORMALIZE'; L(to.outputs[0], nrm.inputs[0])
        dot = N("ShaderNodeVectorMath"); dot.operation = 'DOT_PRODUCT'
        L(nrm.outputs[0], dot.inputs[0]); L(geo.outputs["Normal"], dot.inputs[1])
        a_, b_ = PAINT_FACING
        fac = math_('MULTIPLY', fac, math_('DIVIDE', math_('SUBTRACT', dot.outputs["Value"], a_), b_ - a_, clamp=True))
        if dimg is not None:                                            # nothing nearer the projector on this line
            dt = N("ShaderNodeTexImage"); dt.image = dimg; dt.extension = 'EXTEND'; dt.interpolation = 'Closest'
            L(uv.outputs[0], dt.inputs["Vector"])
            seen = math_('MULTIPLY', math_('SUBTRACT', math_('ADD', dt.outputs["Color"], DEPTH_TOL), d), 8.0, clamp=True)
            fac = math_('MULTIPLY', fac, seen)
        # how nearly the camera looks at this point from where the projector stands: 1 from its own place
        al = N("ShaderNodeVectorMath"); al.operation = 'DOT_PRODUCT'
        L(nrm.outputs[0], al.inputs[0]); L(geo.outputs["Incoming"], al.inputs[1])
        align = math_('POWER', math_('MAXIMUM', al.outputs["Value"], 0.05), PAINT_ALIGN)
        return tex.outputs["Color"], fac, align

    # Of the projectors that reach a point, mostly the one the camera's own line of sight is nearest to: a
    # picture thrown from the middle of the stage, seen from its corner, is a face stretched round the side
    # of a head with a pale edge where it runs out (Cam 72, 29 Nov 2026) - from the corner it is the
    # corner's picture that is right.
    cols, ws, total = [], [], None
    for pr in projectors:
        c, fk_, al_ = projector(*pr)
        cols.append(c); ws.append(math_('MULTIPLY', fk_, al_))
        total = fk_ if total is None else math_('ADD', total, fk_, clamp=True)
    colour, wsum = cols[0], ws[0]
    for c, w in zip(cols[1:], ws[1:]):
        mixn = N("ShaderNodeMixRGB")
        nw = math_('ADD', wsum, w)
        L(math_('DIVIDE', w, math_('MAXIMUM', nw, 1e-6)), mixn.inputs[0])
        L(colour, mixn.inputs[1]); L(c, mixn.inputs[2])
        colour, wsum = mixn.outputs[0], nw
    lvl = N("ShaderNodeValue"); lvl.name = "House Level"; lvl.outputs[0].default_value = 1.0
    col = N("ShaderNodeVectorMath"); col.operation = 'SCALE'
    L(colour, col.inputs[0]); L(lvl.outputs[0], col.inputs["Scale"])
    # and only for a camera on the stage side of the point: from the house, looking at the stage over the
    # patrons' heads, the side of a head that faces the projector showed as a sliver of somebody's face
    inc = N("ShaderNodeSeparateXYZ"); L(geo.outputs["Incoming"], inc.inputs[0])
    stage_side = math_('MULTIPLY', inc.outputs["Y"], 5.0, clamp=True)
    out = N("NodeGroupOutput")
    L(col.outputs[0], out.inputs["Color"])
    L(math_('MULTIPLY', total, stage_side), out.inputs["Fac"])
    # the picture is as bright as the house lights are (as the cards are, in show())
    val = lvl.outputs[0]
    val.driver_remove("default_value")
    drv = val.driver_add("default_value").driver
    drv.type = 'SCRIPTED'
    v = drv.variables.new(); v.name = "house"; v.type = 'SINGLE_PROP'
    v.targets[0].id = bpy.data.objects["Stage Controls"]; v.targets[0].data_path = '["house"]'
    drv.expression = f"{PAINT_GAIN} * max({CARD_FLOOR}, {CARD_GAIN} * (max(house, 0) / {PLATE_HOUSE}) ** {CARD_GAMMA})"
    return g


def paint_house(image):
    """Every material of the house gets the picture mixed over it (House Plate): the walls, the seats and
    the patrons are then painted with the room and the people of the picture, for every camera that sees
    them from the stage side - not only the two that stand where it was taken. From behind (the cameras
    in the house, looking at the stage) nothing changes: a surface that faces away keeps its own material."""
    import bpy
    g = _plate_group(image)
    done = 0
    # The patrons and their seats only. Not the floors: an aisle is seen from a plate position at a grazing
    # angle, between the heads, and what lands on it is patches of the people beside it. Not the walls,
    # balcony fronts and ceiling: the image model repaints them a little differently in each plate (wood
    # panelling in one, red plaster in the other), and the hall's own are right.
    seated = [o for o in house_objects() if o.name.startswith(("Patron ", "Hall Seats"))]
    mats = {sl.material for o in seated for sl in o.material_slots if sl.material}
    mats -= {sl.material for o in house_objects() if o not in seated for sl in o.material_slots}
    for m in mats:
        if not m.use_nodes:
            m.use_nodes = True
        nt = m.node_tree
        if nt.nodes.get("House Plate"):
            done += 1
            continue
        out = next((n for n in nt.nodes if n.bl_idname == "ShaderNodeOutputMaterial" and n.is_active_output), None)
        if out is None or not out.inputs["Surface"].links:
            continue
        src = out.inputs["Surface"].links[0].from_socket
        grp = nt.nodes.new("ShaderNodeGroup"); grp.node_tree = g; grp.name = "House Plate"
        em = nt.nodes.new("ShaderNodeEmission")
        mix = nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(grp.outputs["Color"], em.inputs["Color"])
        nt.links.new(grp.outputs["Fac"], mix.inputs[0])
        nt.links.new(src, mix.inputs[1]); nt.links.new(em.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs["Surface"])
        done += 1
    return done


# ─────────────────────────────── render time ───────────────────────────────
_state = {}


def has_cards():
    import bpy
    return all(bpy.data.objects.get(n) for n in CARDS)


def show(camera, house=1.0):
    """Per frame (concert_recital.Recital.apply): the card for `camera` if it is a plate camera, with the
    house's own objects hidden; otherwise the house as built. Returns the card shown, or None."""
    import bpy
    if not has_cards():
        return None
    if "house" not in _state:
        _state["house"] = [(o, o.hide_render) for o in house_objects()]
    card = next((n for n, (cam, _sx) in CARDS.items() if cam == camera), None)
    if _state.get("card", 0) != card:
        _state["card"] = card
        for o, was in _state["house"]:
            o.hide_render = True if card else was
        for n in CARDS:
            ob = bpy.data.objects[n]
            ob.hide_render = ob.hide_viewport = n != card
    if card:
        lvl = max(CARD_FLOOR, CARD_GAIN * (max(house, 0.0) / PLATE_HOUSE) ** CARD_GAMMA)
        bpy.data.materials["Audience Plate"].node_tree.nodes["Plate Level"].inputs["Strength"].default_value = lvl
    return card


# ─────────────────────────────── 2. the image model ───────────────────────────────
PROMPT = ("a theatre audience seen from the stage, real people of all ages seated in rows of upholstered "
          "seats watching a concert, men and women, varied faces, grey and brown and black and blond hair, some "
          "with glasses, jackets, sweaters, scarves, dresses, detailed faces, natural skin")
HALL_PROMPT = ("photograph of the interior of a theatre auditorium seen from the stage, red brick walls with "
               "round arches, wood panelling, white acoustic panels hanging under a dark ceiling, plain white "
               "balcony fronts, warm dim house lights, sharp focus, 35mm photo")
NEGATIVE = ("cartoon, 3d render, cgi, mannequin, doll, faceless, blurry, deformed face, extra limbs, text, "
            "watermark, standing people, stage, musicians, instruments, chandelier, painting, oil painting, "
            "illustration, drawing, picture frame, poster, collage, split image, border")
TILE = (1344, 768)                       # SDXL's own size, 16:9
TILE_OVERLAP = 256
# Coarse to fine. The first pass paints the whole picture at once, small, at a strength that turns the
# patrons into people: one image, so one crowd, with no seams. Each later pass enlarges the result and goes
# over it in tiles at a strength that sharpens faces and cloth but leaves everyone who they are, so two
# tiles agree where they overlap and the feathered seams do not show. (Painting each full-size tile from
# the patrons directly gave a different crowd in every tile; starting a tile from its finished neighbours
# gave framed portraits - the model took the edge between done and not done for a picture frame.)
# (share of PLATE_RES, strength where the audience is, strength where there is only the room)
# 29 Nov 2026: the later passes were 0.50 and 0.36; two tiles then disagreed about a face where they
# overlapped and the feathered seam showed both, as a ghost. Gentler, and the seam narrower (SEAM_POWER).
PASSES = ((0.25, 0.86, 0.45), (0.5, 0.42, 0.30), (0.75, 0.24, 0.20))
SEAM_POWER = 3.0                         # the feather across an overlap, raised to this: 1 is a straight cross-fade
MIN_COVER = 0.02                         # a tile with less of the mask than this is only the room


def tiles(size, tile=TILE, overlap=TILE_OVERLAP):
    """Boxes (x0, y0, x1, y1) covering size in overlapping tiles, evenly spread, row by row."""
    out, spans = [], []
    for full, t in zip(size, tile):
        n = max(1, math.ceil((full - overlap) / (t - overlap)))
        step = 0 if n == 1 else (full - t) / (n - 1)
        spans.append([int(round(i * step)) for i in range(n)])
    for y in spans[1]:
        for x in spans[0]:
            out.append((x, y, x + tile[0], y + tile[1]))
    return out


def restyle(server, raw=RAW, out=PLATE, steps=24, seed=347, work=None, controlnet="auto", cn_strength=0.5,
            cn_end=0.45, checkpoint=None, mask=MASK, redo=False, passes=PASSES):
    import numpy as np
    from PIL import Image, ImageFilter
    import comfy_restyle as cr
    cr.SERVER = server.rstrip("/")
    if checkpoint:
        cr.CKPT = checkpoint
    work = Path(work or AUDIENCE_DIR / "tiles")
    work.mkdir(parents=True, exist_ok=True)
    img = Image.open(raw).convert("RGB")
    full = img.size
    m = Image.open(mask)
    m = (m.getchannel("A") if "A" in m.getbands() else m.convert("L")).resize(full, Image.BILINEAR)
    m = m.filter(ImageFilter.MaxFilter(31)).filter(ImageFilter.GaussianBlur(12))     # out past the hair and shoulders
    cn = cr.pick_controlnet(controlnet)
    for n, (share, d_aud, d_hall) in enumerate(passes):
        W, H = (int(full[0] * share) // 64 * 64, int(full[1] * share) // 64 * 64)
        src = img.resize((W, H), Image.LANCZOS)
        mk = m.resize((W, H), Image.BILINEAR)
        whole = n == 0
        size = (W, H) if whole else TILE
        boxes = [(0, 0, W, H)] if whole else tiles((W, H))
        # the first pass is held loosely by the patrons' edges; later ones by the edges of the people it made
        control = cn and {"name": cn, "union": "union" in cn.lower(), "type": cr.UNION_TYPE,
                          "strength": cn_strength if whole else 0.6, "start": 0.0, "end": cn_end if whole else 0.6,
                          "low": 0.1, "high": 0.3}
        acc = np.zeros((H, W, 3)); wsum = np.zeros((H, W, 1))
        print(f"[audience] pass {n + 1}/{len(passes)}: {W}x{H}, {len(boxes)} tile{'s' * (len(boxes) > 1)}, "
              f"strength {d_aud} / {d_hall}", flush=True)
        for k, box in enumerate(boxes):
            tag = f"p{n}_{k:02d}"
            tp, mp, op = work / f"{tag}.png", work / f"{tag}_mask.png", work / f"{tag}_out.png"
            mt = mk.crop(box)
            cover = float(np.asarray(mt, np.float64).mean()) / 255.0
            if redo or not op.exists():
                src.crop(box).save(tp)
                regions = []
                if cover >= MIN_COVER:
                    mt.convert("RGB").save(mp)
                    regions = [{"text": PROMPT, "mask": cr.upload(mp), "strength": 1.0}]
                wf = cr.workflow(cr.upload(tp), d_aud if regions else d_hall, seed + 100 * n + k, HALL_PROMPT,
                                 NEGATIVE, regions=regions, steps=steps, control=control, prefix=f"audience_{tag}")
                op.write_bytes(cr.run(wf))
                redo = True                                  # everything after this starts from a new picture
                print(f"[audience]   {k + 1}/{len(boxes)} audience {cover:.0%}", flush=True)
            t = np.asarray(Image.open(op).convert("RGB").resize(size, Image.LANCZOS), np.float64)
            ov = TILE_OVERLAP
            wy = (np.minimum(np.arange(size[1]) + 1, size[1] - np.arange(size[1])).clip(max=ov) / ov) if not whole else np.ones(size[1])
            wx = (np.minimum(np.arange(size[0]) + 1, size[0] - np.arange(size[0])).clip(max=ov) / ov) if not whole else np.ones(size[0])
            w = ((wy[:, None] * wx[None, :]) ** SEAM_POWER)[..., None] + 1e-6
            acc[box[1]:box[3], box[0]:box[2]] += t * w
            wsum[box[1]:box[3], box[0]:box[2]] += w
        img = Image.fromarray((acc / np.maximum(wsum, 1e-9)).round().clip(0, 255).astype(np.uint8))
        img.save(work / f"pass_{n}.jpg", quality=92)
    img.save(out, quality=93)
    print(f"[audience] {out}: {img.size[0]}x{img.size[1]}")


# The near rows again, enlarged. In the plate a face in the front rows is some 100 pixels high, and the
# image model, working on a 1344-pixel tile of it, leaves a face that size a smear with a white edge: no
# eyes, no mouth. So the bottom of the picture (DETAIL_FROM of its height down) is gone over once more in
# small crops shown to the model at DETAIL_ZOOM times their size - a face is then 200 pixels and gets
# features - and the results set back at their own size.
DETAIL_FROM, DETAIL_ZOOM, DETAIL_STRENGTH = 0.56, 2, 0.46
DETAIL_OVERLAP = 96
DETAIL_PROMPT = ("close view of a theatre audience, people seated in upholstered seats, sharp detailed faces, eyes, "
                 "noses, mouths, natural skin, men and women of all ages, grey and brown and black and blond hair, "
                 "glasses, jackets, sweaters, scarves, looking toward the camera, photograph, sharp focus")


def detail(server, plate=PLATE, mask=MASK, work=None, steps=24, seed=911, controlnet="auto", redo=False):
    import numpy as np
    from PIL import Image, ImageFilter
    import comfy_restyle as cr
    cr.SERVER = server.rstrip("/")
    plate = Path(plate)
    before = plate.with_name(plate.stem + "_before_detail.jpg")
    if not before.exists():
        before.write_bytes(plate.read_bytes())
    work = Path(work or AUDIENCE_DIR / "tiles") / "detail"
    work.mkdir(parents=True, exist_ok=True)
    img = Image.open(before).convert("RGB")
    W, H = img.size
    m = Image.open(mask)
    m = (m.getchannel("A") if "A" in m.getbands() else m.convert("L")).resize((W, H), Image.BILINEAR)
    m = m.filter(ImageFilter.MaxFilter(31)).filter(ImageFilter.GaussianBlur(12))
    y0 = int(H * DETAIL_FROM) // 8 * 8
    tw, th_ = TILE[0] // DETAIL_ZOOM, TILE[1] // DETAIL_ZOOM
    boxes = [(x, y + y0, x1, y1 + y0) for x, y, x1, y1 in tiles((W, H - y0), (tw, th_), DETAIL_OVERLAP)]
    cn = cr.pick_controlnet(controlnet)
    control = cn and {"name": cn, "union": "union" in cn.lower(), "type": cr.UNION_TYPE, "strength": 0.45,
                      "start": 0.0, "end": 0.5, "low": 0.1, "high": 0.3}
    acc = np.zeros((H, W, 3)); wsum = np.zeros((H, W, 1))
    print(f"[audience] detail: the bottom {1 - DETAIL_FROM:.0%} of {plate.name}, {len(boxes)} crops of {tw}x{th_} "
          f"at x{DETAIL_ZOOM}, strength {DETAIL_STRENGTH}", flush=True)
    for k, box in enumerate(boxes):
        tp, mp, op = work / f"d_{k:02d}.png", work / f"d_{k:02d}_mask.png", work / f"d_{k:02d}_out.png"
        mt = m.crop(box)
        cover = float(np.asarray(mt, np.float64).mean()) / 255.0
        if cover < 0.10:
            continue                                         # carpet and wall: as they are
        if redo or not op.exists():
            img.crop(box).save(tp)
            mt.convert("RGB").resize(TILE, Image.BILINEAR).save(mp)
            regions = [{"text": DETAIL_PROMPT, "mask": cr.upload(mp), "strength": 1.0}]
            wf = cr.workflow(cr.upload(tp), DETAIL_STRENGTH, seed + k, HALL_PROMPT, NEGATIVE, regions=regions,
                             steps=steps, scale=TILE, orig=(tw, th_), control=control, prefix=f"audience_d{k:02d}")
            op.write_bytes(cr.run(wf))
            print(f"[audience]   {k + 1}/{len(boxes)} audience {cover:.0%}", flush=True)
        t = np.asarray(Image.open(op).convert("RGB").resize((tw, th_), Image.LANCZOS), np.float64)
        ov = DETAIL_OVERLAP
        wy = np.minimum(np.arange(th_) + 1, th_ - np.arange(th_)).clip(max=ov) / ov
        wx = np.minimum(np.arange(tw) + 1, tw - np.arange(tw)).clip(max=ov) / ov
        if box[1] == y0:                                     # the top edge of the band fades into the picture above
            wy[:ov] = (np.arange(ov) + 1) / ov
        w = ((wy[:, None] * wx[None, :]) ** SEAM_POWER)[..., None] + 1e-6
        acc[box[1]:box[3], box[0]:box[2]] += t * w
        wsum[box[1]:box[3], box[0]:box[2]] += w
    base = np.asarray(img, np.float64)
    # where the crops are, theirs; fading to the picture as it was at the band's top edge and where there are none
    a = np.clip(wsum * 4.0, 0.0, 1.0)
    out = base * (1 - a) + (acc / np.maximum(wsum, 1e-9)) * a
    Image.fromarray(out.round().clip(0, 255).astype(np.uint8)).save(plate, quality=93)
    print(f"[audience] {plate} (as it was: {before.name})")


def main():
    in_blender = "bpy" in sys.modules or any(a.endswith("blender") for a in sys.argv[:1])
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    p = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    p.add_argument("step", choices=("plate", "depth", "restyle", "detail", "hang"))
    p.add_argument("--out", default=None, help="plate: the picture; hang: the .blend to save")
    p.add_argument("--engine", choices=("eevee", "cycles"), default="eevee")
    p.add_argument("--samples", type=int, default=64)
    p.add_argument("--res", default=None, help="plate: WxH (default %dx%d)" % PLATE_RES)
    p.add_argument("--server", default=None, help="restyle: the ComfyUI server")
    p.add_argument("--steps", type=int, default=24)
    p.add_argument("--seed", type=int, default=347)
    p.add_argument("--redo", action="store_true", help="restyle: every tile again (default: keep the ones done)")
    p.add_argument("--plate", default=str(PLATE), help="hang, restyle: the finished picture")
    p.add_argument("--raw", default=str(RAW))
    p.add_argument("--mask", default=str(MASK))
    p.add_argument("--cn-strength", type=float, default=0.5)
    p.add_argument("--cn-end", type=float, default=0.45)
    p.add_argument("--checkpoint", default=None)
    p.add_argument("--which", choices=sorted(PLATES), default="side", help="the plate (plate, depth, restyle)")
    a = p.parse_args(argv)
    fl = files(a.which)
    if a.which != "side":
        a.raw, a.mask, a.plate = str(fl["raw"]), str(fl["mask"]), str(fl["plate"])
    if a.step == "plate":
        plate(a.out or fl["raw"], tuple(int(v) for v in a.res.split("x")) if a.res else PLATE_RES, a.engine, a.samples,
              a.which)
    elif a.step == "depth":
        depth(fl["depth"], which=a.which)
    elif a.step == "hang":
        import bpy
        hang(a.plate)
        if a.out:
            out = a.out if Path(a.out).is_absolute() else str((REPO_DIR / a.out).resolve())
            bpy.ops.wm.save_as_mainfile(filepath=out, copy=True)
            print(f"[audience] saved {out}")
    elif a.step == "detail":
        if not a.server:
            sys.exit("detail needs --server")
        detail(a.server, a.plate, a.mask, work=fl["tiles"], steps=a.steps, redo=a.redo)
    else:
        if not a.server:
            sys.exit("restyle needs --server (a ComfyUI server, e.g. http://192.168.68.10:30034)")
        restyle(a.server, a.raw, a.plate, a.steps, a.seed + (0 if a.which == "side" else 5000), work=fl["tiles"],
                cn_strength=a.cn_strength, cn_end=a.cn_end, checkpoint=a.checkpoint, mask=a.mask, redo=a.redo)

if __name__ == "__main__":
    main()
