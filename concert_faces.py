"""
concert_faces.py - heads, faces and hair for the Concert Stage musicians.

A head is lofted from a profile (chin to crown) rather than a scaled sphere: a jaw and chin narrower
than the cranium, cheekbones, a brow ridge, the eyes set slightly under it. On that: eyeballs with iris
and pupil, upper and lower lids, eyebrows, a nose (bridge, tip, nostril wings), lips, ears. Hair is a
shell following the skull out to a hairline that differs per style; long styles hang from the head.

The mouth sits where concert_stagekit.head_mouth() says (0.055 m below and 0.105 m in front of the head
centre) so every wind mouthpiece still meets the lips.

build_head(B, hc, right, f, key, i) adds everything to a Builder; face_materials(i) gives the extra
materials in the order the MI indices below expect.
"""
import math

import bpy
from mathutils import Matrix, Vector

import concert_stagekit as sk

UP = Vector((0, 0, 1))
# material indices in the body mesh: see concert_poses.build_body
MI = dict(skin=0, hair=4, pupil=5, sclera=7, iris=8, lips=9, lens=10, frame=11, glass=12, wire=13, cap=14, logo=15)
GLASSES = {"Baritone Flying V"}      # dark glasses, white frames
PINCE_NEZ = {"Oboe"}                 # clip-on spectacles with a cord
CAPS = {"Trumpet"}                   # navy ball cap, interlocking NY

# head profile: (z above the head centre, half-width, front depth, back depth, forward offset of the ring)
PROFILE = [(-0.120, 0.012, 0.008, 0.008, 0.070), (-0.110, 0.034, 0.018, 0.030, 0.062), (-0.095, 0.052, 0.028, 0.058, 0.048),
           (-0.075, 0.062, 0.042, 0.076, 0.040), (-0.055, 0.067, 0.050, 0.086, 0.036), (-0.030, 0.071, 0.056, 0.090, 0.032),
           (-0.005, 0.075, 0.058, 0.094, 0.028), (0.022, 0.077, 0.052, 0.097, 0.024), (0.045, 0.078, 0.060, 0.099, 0.020),
           (0.075, 0.074, 0.064, 0.098, 0.014), (0.100, 0.063, 0.058, 0.088, 0.008), (0.118, 0.041, 0.040, 0.062, 0.004),
           (0.128, 0.010, 0.010, 0.016, 0.002)]
Z_TOP = PROFILE[-1][0]

# player -> (hair style, beard)
STYLES = {
    "Baritone Flying V": ("long", None), "Violin": ("short", None), "Finger Piano": ("bun", None),
    "Bass Finger Piano": ("short", "full"), "Flute": ("short", None), "Clarinet": ("bob", None),
    "Oboe": ("bald", None), "Marimba": ("ponytail", None), "Cello": ("long", None), "Trumpet": ("short", None),
    "Tuba": ("bun", None), "Bassoon": ("bob", None), "Viola": ("ponytail", None), "French Horn": ("short", "full"),
    "Trombone": ("short", None), "Vibraphone": ("long", None),
    "Marimba 2": ("short", None), "Finger Piano 2": ("bob", None),
    "Violin 2": ("bob", None), "Cello 2": ("short", "full"), "Flute 2": ("ponytail", None), "Trumpet 2": ("bald", None),
    "Oboe 2": ("bob", None), "Clarinet 2": ("short", None), "Bassoon 2": ("short", "full"),
    "Violin 3": ("ponytail", None), "Recorder": ("long", None), "Double Bass": ("short", "full"),
    "Harpsichord": ("bun", None),
    "Violin 4": ("short", None), "Violin 5": ("bob", None), "Viola 2": ("short", "full"), "Viola 3": ("bun", None),
    "Viola 4": ("short", None),
}
IRIS = [(0.16, 0.08, 0.03), (0.10, 0.22, 0.42), (0.12, 0.24, 0.10), (0.22, 0.14, 0.05), (0.06, 0.035, 0.02),
        (0.18, 0.20, 0.24)]


def _prof(z):
    z = max(PROFILE[0][0], min(Z_TOP, z))
    for p0, p1 in zip(PROFILE[:-1], PROFILE[1:]):
        if p0[0] <= z <= p1[0]:
            u = (z - p0[0]) / (p1[0] - p0[0])
            return [a + (b - a) * u for a, b in zip(p0[1:], p1[1:])]
    return list(PROFILE[-1][1:])


def head_point(hc, right, f, th, z, off=0.0):
    a, bf, bb, yc = _prof(z)
    s = math.sin(th)
    b = bf if s > 0 else bb
    lift = off * max(0.0, z / Z_TOP) ** 3                    # hair stands up off the crown a little
    return hc + right * ((a + off) * math.cos(th)) + f * (yc + (b + off) * s) + UP * (z + lift)


def front_y(x, z):
    a, bf, bb, yc = _prof(z)
    return yc + bf * math.sqrt(max(0.0, 1 - (x / a) ** 2))


def _interp(table, s):
    for (s0, h0), (s1, h1) in zip(table[:-1], table[1:]):
        if s0 <= s <= s1:
            return h0 + (h1 - h0) * (s - s0) / (s1 - s0)
    return table[0][1] if s < table[0][0] else table[-1][1]


# ─────────────────────────────── materials ───────────────────────────────
def skin_upgrade(m):
    """Subsurface scattering, so light glows through the skin instead of bouncing off plastic."""
    b = m.node_tree.nodes.get("Principled BSDF")
    if b is None or m.get("skin_v2"):
        return
    b.inputs["Subsurface Weight"].default_value = 0.25
    b.inputs["Subsurface Radius"].default_value = (1.0, 0.35, 0.20)
    b.inputs["Subsurface Scale"].default_value = 0.006
    b.inputs["Roughness"].default_value = 0.52
    b.inputs["Specular IOR Level"].default_value = 0.35
    m["skin_v2"] = 1


def _mix_rgb(N, L, fac_socket, a, b, fac_scale=1.0):
    """A colour mix node: a -> b by fac_socket * fac_scale. a and b are sockets or RGBA tuples."""
    mx = N.new("ShaderNodeMix"); mx.data_type = 'RGBA'
    ins = [s for s in mx.inputs if s.type == 'RGBA']
    fac = next(s for s in mx.inputs if s.name == "Factor" and s.type == 'VALUE')
    if fac_scale != 1.0:
        mul = N.new("ShaderNodeMath"); mul.operation = 'MULTIPLY'; mul.inputs[1].default_value = fac_scale
        L.new(fac_socket, mul.inputs[0]); L.new(mul.outputs[0], fac)
    else:
        L.new(fac_socket, fac)
    for sock, v in zip(ins, (a, b)):
        if isinstance(v, tuple):
            sock.default_value = v
        else:
            L.new(v, sock)
    return next(s for s in mx.outputs if s.type == 'RGBA')


# Face map, in the head's frame (x to the player's right, y forward, z up, metres from the head centre):
# (centre, radius, weight). "blush": flushed or thin skin; "shade": hollows.
def _face_spots():
    P = lambda x, y, z: Vector((x, y, z))
    blush = [(P(s * 0.043, front_y(s * 0.043, -0.020) - 0.003, -0.020), 0.017, 0.70) for s in (-1, 1)] + \
            [(P(0, 0.096, -0.015), 0.012, 0.75), (P(0, front_y(0, -0.100), -0.100), 0.016, 0.30),
             (P(0, front_y(0, 0.060), 0.060), 0.020, 0.15)] + \
            [(P(s * 0.078, -0.006, 0.008), 0.022, 0.60) for s in (-1, 1)]
    shade = [(P(s * 0.031, front_y(s * 0.031, 0.006) - 0.002, 0.006), 0.008, 0.70) for s in (-1, 1)] + \
            [(P(s * 0.017, front_y(s * 0.017, 0.028) - 0.004, 0.028), 0.007, 0.45) for s in (-1, 1)] + \
            [(P(s * 0.024, front_y(s * 0.024, -0.040), -0.040), 0.008, 0.35) for s in (-1, 1)]
    return blush, shade


def _face_map(N, L, pos, mask, hc, right, f, spots):
    """max over spots of weight * gaussian(distance from the spot), times the body mask, as a socket."""
    d = N.new("ShaderNodeVectorMath"); d.operation = 'SUBTRACT'
    L.new(pos, d.inputs[0]); d.inputs[1].default_value = tuple(hc)
    comb = N.new("ShaderNodeCombineXYZ")
    for i, axis in enumerate((right, f, UP)):
        dp = N.new("ShaderNodeVectorMath"); dp.operation = 'DOT_PRODUCT'
        L.new(d.outputs["Vector"], dp.inputs[0]); dp.inputs[1].default_value = tuple(axis)
        L.new(dp.outputs["Value"], comb.inputs[i])
    acc = None
    for c, s, w in spots:
        dist = N.new("ShaderNodeVectorMath"); dist.operation = 'DISTANCE'
        L.new(comb.outputs["Vector"], dist.inputs[0]); dist.inputs[1].default_value = tuple(c)
        sq = N.new("ShaderNodeMath"); sq.operation = 'MULTIPLY'
        L.new(dist.outputs["Value"], sq.inputs[0]); L.new(dist.outputs["Value"], sq.inputs[1])
        k = N.new("ShaderNodeMath"); k.operation = 'MULTIPLY'; k.inputs[1].default_value = -1.0 / (2 * s * s)
        L.new(sq.outputs[0], k.inputs[0])
        ex = N.new("ShaderNodeMath"); ex.operation = 'EXPONENT'; L.new(k.outputs[0], ex.inputs[0])
        wt = N.new("ShaderNodeMath"); wt.operation = 'MULTIPLY'; wt.inputs[1].default_value = w
        L.new(ex.outputs[0], wt.inputs[0])
        if acc is None:
            acc = wt.outputs[0]
        else:
            mx = N.new("ShaderNodeMath"); mx.operation = 'MAXIMUM'
            L.new(acc, mx.inputs[0]); L.new(wt.outputs[0], mx.inputs[1]); acc = mx.outputs[0]
    out = N.new("ShaderNodeMath"); out.operation = 'MULTIPLY'
    L.new(acc, out.inputs[0]); L.new(mask, out.inputs[1])
    return out.outputs[0]


def skin_texture(m, head=None):
    """Skin that reads as skin up close: blotchy mottling, a face map (flushed cheeks, nose tip, ears and
    chin; shadow under the eyes, at the inner corners and beside the nostrils), pores as a fine bump, and
    shine that varies instead of one even sheen. head = (centre, right, forward) of this player's head in
    the body mesh's space; each player has their own Skin material, so the map is computed per pixel in
    the shader (the head mesh is too coarse to carry it). Only meshes with the "skin_body" attribute
    (the body, not the arm and hand pieces) get the map."""
    if m.get("skin_v3"):
        return
    skin_upgrade(m)
    nt = m.node_tree; N, L = nt.nodes, nt.links
    b = N["Principled BSDF"]
    base = tuple(m.get("skin_base") or tuple(b.inputs["Base Color"].default_value)[:3])
    m["skin_base"] = base
    if head is not None:
        m["skin_head"] = [tuple(v) for v in head]
    tc = N.new("ShaderNodeTexCoord")
    # mottling: a broad, soft noise nudging the tone a few percent lighter/redder or darker
    nz = N.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 35.0; nz.inputs["Detail"].default_value = 6.0
    nz.inputs["Roughness"].default_value = 0.6
    L.new(tc.outputs["Object"], nz.inputs["Vector"])
    rp = N.new("ShaderNodeValToRGB")
    rp.color_ramp.elements[0].position = 0.35; rp.color_ramp.elements[0].color = tuple(c * 0.88 for c in base) + (1,)
    rp.color_ramp.elements[1].position = 0.65
    rp.color_ramp.elements[1].color = (min(1, base[0] * 1.06), base[1] * 0.96, base[2] * 0.92, 1)
    L.new(nz.outputs["Fac"], rp.inputs["Fac"])
    col = rp.outputs["Color"]
    if m.get("skin_head"):
        hc, right, f = (Vector(v) for v in m["skin_head"])
        mask = N.new("ShaderNodeAttribute"); mask.attribute_type = 'GEOMETRY'; mask.attribute_name = "skin_body"
        blush_spots, shade_spots = _face_spots()
        blush = _face_map(N, L, tc.outputs["Object"], mask.outputs["Fac"], hc, right, f, blush_spots)
        shade = _face_map(N, L, tc.outputs["Object"], mask.outputs["Fac"], hc, right, f, shade_spots)
        # strong colours: subsurface scattering and warm stage light wash out anything subtle
        col = _mix_rgb(N, L, blush, col, (min(1, base[0] * 1.02), base[1] * 0.52, base[2] * 0.50, 1), 1.0)
        col = _mix_rgb(N, L, shade, col, (base[0] * 0.58, base[1] * 0.46, base[2] * 0.50, 1), 0.9)
    L.new(col, b.inputs["Base Color"])
    # pores: a fine cellular dimpling plus a finer grain, as a bump
    vo = N.new("ShaderNodeTexVoronoi"); vo.feature = 'F1'; vo.inputs["Scale"].default_value = 900.0
    L.new(tc.outputs["Object"], vo.inputs["Vector"])
    gr = N.new("ShaderNodeTexNoise"); gr.inputs["Scale"].default_value = 300.0; gr.inputs["Detail"].default_value = 2.0
    L.new(tc.outputs["Object"], gr.inputs["Vector"])
    add = N.new("ShaderNodeMath"); add.operation = 'ADD'
    L.new(vo.outputs["Distance"], add.inputs[0]); L.new(gr.outputs["Fac"], add.inputs[1])
    bump = N.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.18; bump.inputs["Distance"].default_value = 0.0004
    L.new(add.outputs[0], bump.inputs["Height"]); L.new(bump.outputs["Normal"], b.inputs["Normal"])
    # shine: 0.38 (oily) .. 0.60 (matte), from a medium noise
    rn = N.new("ShaderNodeTexNoise"); rn.inputs["Scale"].default_value = 60.0
    L.new(tc.outputs["Object"], rn.inputs["Vector"])
    mr = N.new("ShaderNodeMapRange")
    mr.inputs["To Min"].default_value = 0.38; mr.inputs["To Max"].default_value = 0.60
    L.new(rn.outputs["Fac"], mr.inputs["Value"]); L.new(mr.outputs["Result"], b.inputs["Roughness"])
    m["skin_v3"] = 1


def reset_skin(m):
    """Back to the plain skin (base colour, no texture nodes), so skin_texture can rebuild it - after
    the player has moved, the face map must be centred on the head's new position."""
    if not m.get("skin_v3"):
        return
    N = m.node_tree.nodes
    for n in [n for n in N if n.name not in ("Principled BSDF", "Material Output")]:
        N.remove(n)
    b = N["Principled BSDF"]
    b.inputs["Base Color"].default_value = tuple(m["skin_base"]) + (1,)
    b.inputs["Roughness"].default_value = 0.52
    for k in ("skin_v3", "skin_head"):
        if k in m:
            del m[k]


def mark_skin_body(ob):
    """Flag a body mesh (value 1 on every vertex) so its Skin material draws the face map; the arm and
    hand pieces share the material but have no flag, so they never pick up a stray blush."""
    me = ob.data
    for name in ("skin_body", "blush", "shade"):
        if name in me.attributes:
            me.attributes.remove(me.attributes[name])
    a = me.attributes.new("skin_body", 'FLOAT', 'POINT')
    a.data.foreach_set("value", [1.0] * len(me.vertices))


def hair_upgrade(m):
    """Strand streaks: a noise stretched along the hair's fall, darkening and lightening the colour."""
    nt = m.node_tree
    if m.get("hair_v2"):
        return
    N, L = nt.nodes, nt.links
    b = N["Principled BSDF"]
    base = tuple(b.inputs["Base Color"].default_value)
    tc = N.new("ShaderNodeTexCoord"); mp = N.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (90.0, 90.0, 4.0)
    nz = N.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 1.0; nz.inputs["Detail"].default_value = 4.0
    rp = N.new("ShaderNodeValToRGB")
    rp.color_ramp.elements[0].position = 0.3; rp.color_ramp.elements[0].color = tuple(c * 0.55 for c in base[:3]) + (1,)
    rp.color_ramp.elements[1].position = 0.75; rp.color_ramp.elements[1].color = tuple(min(1, c * 1.35 + 0.02) for c in base[:3]) + (1,)
    L.new(tc.outputs["Object"], mp.inputs["Vector"]); L.new(mp.outputs["Vector"], nz.inputs["Vector"])
    L.new(nz.outputs["Fac"], rp.inputs["Fac"]); L.new(rp.outputs["Color"], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.58
    b.inputs["Coat Weight"].default_value = 0.0
    b.inputs["Specular IOR Level"].default_value = 0.3
    m["hair_v2"] = 1


def hair_texture(m):
    """Stronger strands: highlights that show even on near-black hair, and a bump from the same streaks
    so the surface catches light like hair rather than a painted shell."""
    if m.get("hair_v3"):
        return
    hair_upgrade(m)
    nt = m.node_tree; N, L = nt.nodes, nt.links
    b = N["Principled BSDF"]
    rp = next(n for n in N if n.type == 'VALTORGB')
    nz = next(n for n in N if n.type == 'TEX_NOISE')
    mp = next(n for n in N if n.type == 'MAPPING')
    mp.inputs["Scale"].default_value = (160.0, 160.0, 6.0)
    base = m.get("hair_base") or tuple(rp.color_ramp.elements[1].color)[:3]
    base = tuple(base)
    m["hair_base"] = base
    rp.color_ramp.elements[0].position = 0.25
    rp.color_ramp.elements[0].color = tuple(c * 0.35 for c in base) + (1,)
    rp.color_ramp.elements[1].position = 0.80
    rp.color_ramp.elements[1].color = tuple(min(1.0, c * 1.7 + 0.03) for c in base) + (1,)
    bump = N.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.6
    bump.inputs["Distance"].default_value = 0.002
    L.new(nz.outputs["Fac"], bump.inputs["Height"])
    L.new(bump.outputs["Normal"], b.inputs["Normal"])
    b.inputs["Roughness"].default_value = 0.50
    b.inputs["Specular IOR Level"].default_value = 0.45
    m["hair_v3"] = 1


CLOTH_V = 3


def cloth_texture(m):
    """Concert black that reads as cloth rather than plastic, and stays black: a fine twill (a diagonal
    rib, seen in close-ups), soft drape-scale undulation in the bump, a slight unevenness in the dye and
    the shine, and a faint sheen at grazing angles. Object coordinates, so it stays put on a moving leg.
    (v1 had full white sheen and a strong fleck: it read as grey felt.)"""
    if m.get("cloth_v") == CLOTH_V:
        return
    nt = m.node_tree; N, L = nt.nodes, nt.links
    for n in [n for n in N if n.type not in ('BSDF_PRINCIPLED', 'OUTPUT_MATERIAL')]:
        N.remove(n)
    b = N["Principled BSDF"]
    base = tuple(m.get("cloth_base") or (0.03, 0.03, 0.035))
    m["cloth_base"] = base
    tc = N.new("ShaderNodeTexCoord")
    twill = N.new("ShaderNodeTexWave")                      # ~2.5 mm diagonal ribs
    twill.wave_type = 'BANDS'; twill.bands_direction = 'DIAGONAL'
    twill.inputs["Scale"].default_value = 250.0
    twill.inputs["Distortion"].default_value = 0.6
    twill.inputs["Detail"].default_value = 1.0
    drape = N.new("ShaderNodeTexNoise")                     # 10-15 cm undulation: cloth is never flat
    drape.inputs["Scale"].default_value = 7.0
    drape.inputs["Detail"].default_value = 3.0
    fleck = N.new("ShaderNodeTexNoise")                     # uneven dye and wear
    fleck.inputs["Scale"].default_value = 40.0
    fleck.inputs["Detail"].default_value = 4.0
    for n in (twill, drape, fleck):
        L.new(tc.outputs["Object"], n.inputs["Vector"])
    ramp = N.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.35
    ramp.color_ramp.elements[0].color = tuple(c * 0.85 for c in base) + (1,)
    ramp.color_ramp.elements[1].position = 0.70
    ramp.color_ramp.elements[1].color = tuple(c * 1.15 for c in base) + (1,)
    L.new(fleck.outputs["Fac"], ramp.inputs["Fac"])
    L.new(ramp.outputs["Color"], b.inputs["Base Color"])
    rough = N.new("ShaderNodeMapRange")
    rough.inputs["To Min"].default_value = 0.78; rough.inputs["To Max"].default_value = 0.90
    L.new(fleck.outputs["Fac"], rough.inputs["Value"])
    L.new(rough.outputs["Result"], b.inputs["Roughness"])
    b1 = N.new("ShaderNodeBump")
    b1.inputs["Strength"].default_value = 0.55; b1.inputs["Distance"].default_value = 0.025
    L.new(drape.outputs["Fac"], b1.inputs["Height"])
    b2 = N.new("ShaderNodeBump")
    b2.inputs["Strength"].default_value = 0.20; b2.inputs["Distance"].default_value = 0.0005
    L.new(twill.outputs["Fac"], b2.inputs["Height"])
    L.new(b1.outputs["Normal"], b2.inputs["Normal"])
    L.new(b2.outputs["Normal"], b.inputs["Normal"])
    if "Sheen Weight" in b.inputs:
        b.inputs["Sheen Weight"].default_value = 0.12
        b.inputs["Sheen Roughness"].default_value = 0.35
        b.inputs["Sheen Tint"].default_value = (0.35, 0.35, 0.38, 1.0)
    m["cloth_v"] = CLOTH_V


def face_materials(i, skin_color):
    sclera = sk.mat("Eye Sclera", (0.82, 0.80, 0.76), rough=0.12)
    iris = sk.mat(f"Iris {i}", IRIS[i % len(IRIS)], rough=0.10, coat=1.0)
    lips = sk.mat(f"Lips {i}", tuple(c * k for c, k in zip(skin_color, (0.80, 0.52, 0.52))), rough=0.35)
    lens = sk.mat("Sunglass Lens", (0.012, 0.012, 0.016), metal=0.3, rough=0.04, coat=1.0)
    frame = sk.mat("Sunglass Frame White", (0.85, 0.85, 0.83), rough=0.2, coat=0.6)
    glass = sk.mat("Spectacle Glass", (0.85, 0.9, 0.9), rough=0.02, alpha=0.18, coat=1.0)
    wire = sk.mat("Spectacle Gold Wire", (0.83, 0.65, 0.32), metal=1.0, rough=0.25)
    cap = sk.mat("Ball Cap Navy", (0.012, 0.018, 0.045), rough=0.8)
    logo = sk.mat("Ball Cap Logo White", (0.9, 0.9, 0.88), rough=0.7)
    return [sclera, iris, lips, lens, frame, glass, wire, cap, logo]


# ─────────────────────────────── the head ───────────────────────────────
def build_head(B, hc, right, f, key, i, seg=32):
    style, beard = STYLES.get(key, ("short", None))
    Rb = Matrix((right, f, UP)).transposed().to_4x4()
    P = lambda x, y, z: hc + right * x + f * y + UP * z
    # skull and face
    bm = B.bm
    rings = []
    for z, *_ in PROFILE:
        rings.append([bm.verts.new(head_point(hc, right, f, 2 * math.pi * k / seg, z)) for k in range(seg)])
    for r0, r1 in zip(rings[:-1], rings[1:]):
        for k in range(seg):
            bm.faces.new((r0[k], r0[(k + 1) % seg], r1[(k + 1) % seg], r1[k])).material_index = MI["skin"]
    for ring, up_ in ((rings[0], False), (rings[-1], True)):
        c = bm.verts.new(sum((v.co for v in ring), Vector()) / seg)
        for k in range(seg):
            vs = (ring[k], ring[(k + 1) % seg], c) if up_ else (ring[(k + 1) % seg], ring[k], c)
            bm.faces.new(vs).material_index = MI["skin"]
    # eyes: eyeball, iris, pupil, lids
    for s in (-1, 1):
        ex = s * 0.032
        ec = P(ex, front_y(ex, 0.022) - 0.0065, 0.022)
        B.sphere(ec, 0.0125, mi=MI["sclera"], seg=16, rings=10)
        B.disc(ec + f * 0.0121, 0.0058, normal=f, mi=MI["iris"], seg=18, thick=0.0010)
        B.disc(ec + f * 0.0127, 0.0026, normal=f, mi=MI["pupil"], seg=12, thick=0.0006)
        B.sphere(ec + UP * 0.0070 + f * 0.0010, 1.0, mi=MI["skin"], scale=(0.0140, 0.0131, 0.0066), rot=Rb, seg=18, rings=8)
        B.sphere(ec - UP * 0.0092 + f * 0.0004, 1.0, mi=MI["skin"], scale=(0.0134, 0.0124, 0.0036), rot=Rb, seg=18, rings=8)
        # eyebrow: one smooth arc, thicker toward the nose, flattened against the brow
        xs = [0.013 + 0.0055 * j for j in range(8)]
        pts = [P(s * x, front_y(s * x, 0.043) + 0.0018, 0.041 + 0.0055 * math.sin(math.pi * (x - 0.013) / 0.045)) for x in xs]
        _tube(B, pts, [0.0030 - 0.0014 * j / 7 for j in range(8)], MI["hair"], seg=8, flat=0.45, flat_axis=f)
        # ear
        B.sphere(P(s * 0.078, -0.006, 0.008), 1.0, mi=MI["skin"], scale=(0.009, 0.021, 0.030),
                 rot=Rb @ Matrix.Rotation(math.radians(-12 * s), 4, 'Z'), seg=14, rings=10)
        # nostril wing, tucked against the tip
        B.sphere(P(s * 0.0092, 0.0905, -0.0195), 1.0, mi=MI["skin"], scale=(0.0062, 0.0078, 0.0056), rot=Rb, seg=14, rings=8)
    # nose: a narrow bridge flattened side to side, widening into the tip
    root, tip = P(0, front_y(0, 0.030) - 0.001, 0.030), P(0, 0.097, -0.012)
    _tube(B, [root.lerp(tip, u) for u in (0.0, 0.3, 0.6, 0.85, 1.0)], [0.0060, 0.0068, 0.0082, 0.0098, 0.0090],
          MI["skin"], seg=12, flat=0.75, flat_axis=right)
    B.sphere(P(0, 0.0975, -0.0165), 1.0, mi=MI["skin"], scale=(0.0110, 0.0100, 0.0090), rot=Rb, seg=16, rings=10)
    # lips: tapered - full at the centre, thin at the corners; upper lip with a slight cupid's bow
    yl = front_y(0.0, -0.052)
    xs = [-0.024 + 0.006 * j for j in range(9)]
    up_pts = [P(x, yl + 0.0038 - 45 * x * x, -0.0478 - 1.6 * x * x + 0.0009 * math.cos(math.pi * x / 0.008) * (abs(x) < 0.008)) for x in xs]
    lo_pts = [P(x, yl + 0.0042 - 45 * x * x, -0.0582 + 4.0 * x * x) for x in xs]
    taper = lambda r: [r * (0.35 + 0.65 * math.cos(math.pi * x / 0.052)) for x in xs]
    _tube(B, up_pts, taper(0.0040), MI["lips"], seg=10, flat=0.8, flat_axis=f)
    _tube(B, lo_pts, taper(0.0052), MI["lips"], seg=10, flat=0.8, flat_axis=f)
    mouth = [P(x, yl + 0.0005 - 45 * x * x, -0.0530 + 1.0 * x * x) for x in xs[1:-1]]
    _tube(B, mouth, [0.0009] * len(mouth), MI["pupil"], seg=6)
    if key in PINCE_NEZ:
        _pince_nez(B, P, Rb, right, f)
    if key in GLASSES:                  # 60s surf-band shades: dark lenses, white frame, temples to the ears
        for s in (-1, 1):
            lc = P(s * 0.032, front_y(s * 0.032, 0.022) + 0.011, 0.021)
            B.sphere(lc, 1.0, mi=MI["lens"], scale=(0.022, 0.004, 0.017), rot=Rb, seg=20, rings=8)
            ring = [lc + right * (0.023 * math.cos(2 * math.pi * k / 20)) + UP * (0.018 * math.sin(2 * math.pi * k / 20)) for k in range(21)]
            _tube(B, ring, [0.0022] * len(ring), MI["frame"], seg=6)
            hinge = lc + right * (s * 0.024) + UP * 0.006
            ear = P(s * 0.080, -0.012, 0.018)
            _tube(B, [hinge, hinge.lerp(ear, 0.5) + right * (s * 0.004), ear], [0.0020] * 3, MI["frame"], seg=6)
        _tube(B, [P(-0.010, front_y(0, 0.030) + 0.010, 0.028), P(0, front_y(0, 0.030) + 0.012, 0.030),
                  P(0.010, front_y(0, 0.030) + 0.010, 0.028)], [0.0022] * 3, MI["frame"], seg=6)
    # hair and beard
    _hair(B, hc, right, f, style)
    if style == "bun":
        B.sphere(P(0, -0.095, 0.080), 0.036, mi=MI["hair"], scale=(1.0, 0.85, 0.9), seg=18, rings=12)
    if style == "ponytail":
        tie = P(0, -0.094, 0.055)
        tail = [tie + f * 0.004, tie - f * 0.006, P(0, -0.108, 0.020), P(0, -0.110, -0.030), P(0, -0.102, -0.085), P(0, -0.094, -0.125)]
        _tube(B, tail, [0.016, 0.017, 0.016, 0.014, 0.011, 0.004], MI["hair"], seg=12, flat=0.7, flat_axis=f)
        B.cyl(tie - f * 0.006, tie + f * 0.006, 0.019, mi=MI["pupil"], seg=14)
    if beard:
        _beard(B, hc, right, f)
    if key in CAPS:
        _cap(B, hc, right, f)


def _pince_nez(B, P, Rb, right, f):
    """Two small oval lenses pinched onto the nose by an arched spring, no temples; a fine cord from
    the outer rim falls past the cheek to the collar."""
    for s in (-1, 1):
        lc = P(s * 0.029, front_y(s * 0.029, 0.018) + 0.013, 0.018)
        B.sphere(lc, 1.0, mi=MI["glass"], scale=(0.0165, 0.0015, 0.0130), rot=Rb, seg=18, rings=6)
        ring = [lc + right * (0.0170 * math.cos(2 * math.pi * k / 20)) + UP * (0.0135 * math.sin(2 * math.pi * k / 20)) for k in range(21)]
        _tube(B, ring, [0.0010] * len(ring), MI["wire"], seg=5)
        pad = P(s * 0.0085, front_y(s * 0.0085, 0.020) + 0.002, 0.020)       # nose pad gripping the bridge
        B.sphere(pad, 0.0024, mi=MI["wire"], seg=8, rings=5)
    yb = front_y(0, 0.028)
    _tube(B, [P(-0.0125, yb + 0.010, 0.024), P(-0.006, yb + 0.006, 0.031), P(0.0, yb + 0.005, 0.033),
              P(0.006, yb + 0.006, 0.031), P(0.0125, yb + 0.010, 0.024)], [0.0011] * 5, MI["wire"], seg=5)
    # cord: from the player's left lens rim, sagging past the cheek and jaw to the collar
    y0 = front_y(-0.046, 0.018)
    cord = [P(-0.046, y0 + 0.012, 0.016), P(-0.058, y0 + 0.004, -0.010), P(-0.066, 0.040, -0.055),
            P(-0.066, 0.040, -0.100), P(-0.060, 0.050, -0.140), P(-0.050, 0.062, -0.175)]
    _tube(B, cord, [0.0008] * len(cord), MI["pupil"], seg=4)


def _cap(B, hc, right, f):
    """A baseball cap over the (short) hair: a six-panel crown with a button, a curved bill tilted a
    little down, and an interlocking NY on the front panel."""
    off, seg, rows = 0.016, 48, 10                     # 16 mm off the skull (was 21: a size too big, 2026-10-09)
    band = lambda s: 0.041 + 0.010 * s                                    # sits a little higher at the front
    def point(c, r):
        th = 2 * math.pi * c / seg
        z0 = band(math.sin(th))
        return head_point(hc, right, f, th, z0 + (Z_TOP - z0) * (r / (rows - 1)) ** 0.9, off)
    grid = _grid(B, seg, rows, point, True, MI["cap"])
    top = [grid[c][rows - 1] for c in range(seg)]
    cen = B.bm.verts.new(sum((v.co for v in top), Vector()) / seg + UP * 0.003)
    for c in range(seg):
        B.bm.faces.new((top[c], top[(c + 1) % seg], cen)).material_index = MI["cap"]
    B.sphere(cen.co + UP * 0.002, 1.0, mi=MI["cap"], scale=(0.007, 0.007, 0.004), seg=10, rings=5)
    _tube(B, [grid[c][0].co for c in range(seg)] + [grid[0][0].co], [0.0022] * (seg + 1), MI["cap"], seg=6)
    for k in range(6):                                                    # panel seams, stitched ridges
        c = (seg // 12 + k * seg // 6) % seg
        _tube(B, [grid[c][r].co for r in range(rows)] + [cen.co], [0.0010] * (rows + 1), MI["cap"], seg=5)
    # bill: from the band across the front 120 degrees, out ~7 cm, down 12 degrees, sides curled down
    cols, brows, span = 25, 6, math.radians(62)
    def bill(c, r, dz):
        ph = -span + 2 * span * c / (cols - 1)
        th = math.pi / 2 + ph
        inner = head_point(hc, right, f, th, band(math.sin(th)), off)
        out = (right * math.cos(th) * 0.55 + f * math.sin(th)).normalized()
        L = 0.074 * max(0.0, math.cos(ph / span * math.pi / 2)) ** 0.55 * r / (brows - 1)
        return inner + out * L - UP * (L * 0.21 + 0.016 * (ph / span) ** 2 * r / (brows - 1) + dz)
    _grid(B, cols, brows, lambda c, r: bill(c, r, 0.0), False, MI["cap"])
    _grid(B, cols, brows, lambda c, r: bill(c, r, 0.0035), False, MI["cap"])      # underside
    _tube(B, [bill(c, brows - 1, 0.0018) for c in range(cols)], [0.0019] * cols, MI["cap"], seg=6)
    _logo(B, hc, right, f, off + 0.0020, band(1.0) + 0.034)                    # over the front seam


def _logo(B, hc, right, f, off, zc, h=0.036):
    """Interlocking N and Y (a serif face, the Y overlapping the N's right half and set lower),
    wrapped onto the front of the cap crown."""
    import bmesh
    font = None
    for path in (r"C:\Windows\Fonts\georgiab.ttf", r"C:\Windows\Fonts\timesbd.ttf"):
        try:
            font = bpy.data.fonts.load(path, check_existing=True); break
        except Exception:
            pass
    tmp = []
    bm2 = bmesh.new()
    for ch, dx, dy in (("N", -0.20, 0.10), ("Y", 0.02, -0.24)):
        cu = bpy.data.curves.new(f"_logo_{ch}", 'FONT'); cu.body = ch; cu.size = 1.0
        cu.align_x = 'CENTER'; cu.align_y = 'CENTER'
        if font: cu.font = font
        ob = bpy.data.objects.new(f"_logo_{ch}", cu); bpy.context.scene.collection.objects.link(ob)
        tmp.append((ob, cu))
        me = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
        m2 = me.copy(); ob.to_mesh_clear()
        m2.transform(Matrix.Translation((dx, dy, 0)))
        bm2.from_mesh(m2); bpy.data.meshes.remove(m2)
    for ob, cu in tmp:
        bpy.data.objects.remove(ob); bpy.data.curves.remove(cu)
    bmesh.ops.triangulate(bm2, faces=bm2.faces[:])
    xs = [v.co.x for v in bm2.verts]; ys = [v.co.y for v in bm2.verts]
    sc = h / (max(ys) - min(ys)); cx = (max(xs) + min(xs)) / 2; cy = (max(ys) + min(ys)) / 2
    R = 0.085                                                            # wrap radius across the crown front
    vmap = {}
    for v in bm2.verts:
        u, w = (v.co.x - cx) * sc, (v.co.y - cy) * sc
        th = math.pi / 2 + u / R                                         # viewer's right = the player's left
        vmap[v] = B.bm.verts.new(head_point(hc, right, f, th, zc + w, off))
    for fc in bm2.faces:
        try:
            B.bm.faces.new([vmap[v] for v in fc.verts]).material_index = MI["logo"]
        except ValueError:
            pass
    bm2.free()


def _tube(B, pts, radii, mi, seg=10, flat=1.0, flat_axis=None):
    """A smooth tapered tube through pts (closed ends). flat < 1 squashes it along flat_axis."""
    bm = B.bm
    pts = [Vector(p) for p in pts]
    rings = []
    for i, p in enumerate(pts):
        t = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        a = flat_axis if flat_axis is not None else t.orthogonal()
        a = (a - a.dot(t) * t).normalized()
        b = t.cross(a).normalized()
        rings.append([bm.verts.new(p + radii[i] * (math.cos(2 * math.pi * k / seg) * a * flat + math.sin(2 * math.pi * k / seg) * b))
                      for k in range(seg)])
    for r0, r1 in zip(rings[:-1], rings[1:]):
        for k in range(seg):
            bm.faces.new((r0[k], r0[(k + 1) % seg], r1[(k + 1) % seg], r1[k])).material_index = mi
    for ring, rev in ((rings[0], True), (rings[-1], False)):
        c = bm.verts.new(sum((v.co for v in ring), Vector()) / seg)
        for k in range(seg):
            vs = (ring[(k + 1) % seg], ring[k], c) if rev else (ring[k], ring[(k + 1) % seg], c)
            bm.faces.new(vs).material_index = mi


def _grid(B, cols, rows, point, closed, mi):
    bm = B.bm
    grid = [[bm.verts.new(point(c, r)) for r in range(rows)] for c in range(cols)]
    n = cols if closed else cols - 1
    for c in range(n):
        c1 = (c + 1) % cols
        for r in range(rows - 1):
            bm.faces.new((grid[c][r], grid[c1][r], grid[c1][r + 1], grid[c][r + 1])).material_index = mi
    return grid


def _hair(B, hc, right, f, style):
    """A shell over the skull from the hairline up. Long styles continue below the head as a curtain
    that falls behind the ears and onto the shoulders."""
    hang_end = {"long": -0.235, "bob": -0.095}.get(style)
    if style == "bald":                                # a fringe round the back and sides
        th0, th1, cols = math.radians(188), math.radians(352), 40          # round the back, ear to ear
        H = lambda s: -0.032
        top = lambda s: 0.030 + 0.010 * max(0.0, -s)
        thick = lambda s, z: 0.0055
    else:
        th0, th1, cols = 0.0, 2 * math.pi, 64
        if hang_end is None:                           # short / bun / ponytail: ears showing, nape at the neck
            table = [(-1.0, -0.040), (-0.30, -0.034), (-0.10, 0.036), (0.25, 0.042), (0.55, 0.064), (1.0, 0.070)]
        else:                                          # long / bob: frames the face, covers the ears
            table = [(-1.0, hang_end), (-0.02, hang_end), (0.22, 0.030), (0.50, 0.062), (1.0, 0.068)]
        H = lambda s: _interp(table, s)
        top = lambda s: Z_TOP
        thick = lambda s, z: (0.009 if hang_end else 0.0065) + 0.008 * max(0.0, z) / Z_TOP
    rows = 26

    def point(c, r):
        th = th0 + (th1 - th0) * c / (cols if th1 - th0 >= 2 * math.pi - 1e-6 else cols - 1)
        s = math.sin(th)
        z0, z1 = H(s), top(s)
        v = r / (rows - 1)
        z = z0 + (z1 - z0) * v ** 0.8
        t = thick(s, z)
        if z > -0.005 or not hang_end:     # thin to nothing at the hairline, so hair grows out of the scalp
            t *= min(1.0, 0.15 + v * 5.0)
        if style == "bald":                # a fringe thins out at its top edge and at both ends too
            t *= min(1.0, 0.15 + (1 - v) * 4.0) * min(1.0, 0.2 + 5.0 * min(c, cols - 1 - c) / cols)
        if z >= -0.005:
            return head_point(hc, right, f, th, z, t)
        # below the head's widest ring the hair hangs, flaring slightly and falling back from the neck
        base = head_point(hc, right, f, th, -0.005, t)
        drop = -0.005 - z
        out = (right * math.cos(th) + f * (0.6 * s)).normalized() if abs(s) < 0.99 else f * s
        return base + out * (0.12 * drop) - f * (0.25 * drop) + UP * (z + 0.005)
    closed = th1 - th0 >= 2 * math.pi - 1e-6
    grid = _grid(B, cols, rows, point, closed, MI["hair"])
    if closed:                                         # close the crown (it was a ring - a hole in the top)
        top_ring = [grid[c][rows - 1] for c in range(cols)]
        cen = B.bm.verts.new(sum((v.co for v in top_ring), Vector()) / cols + UP * 0.004)
        for c in range(cols):
            B.bm.faces.new((top_ring[c], top_ring[(c + 1) % cols], cen)).material_index = MI["hair"]


def _beard(B, hc, right, f):
    """Jaw, chin and sideburns, stopping below the lower lip; a moustache over the upper lip."""
    th0, th1, cols, rows = math.radians(-12), math.radians(192), 40, 12
    table = [(-0.25, 0.022), (0.30, 0.000), (0.62, -0.046), (0.86, -0.066), (1.0, -0.066)]

    def point(c, r):
        th = th0 + (th1 - th0) * c / (cols - 1)
        s = math.sin(th)
        z1 = _interp(table, s)
        z = -0.121 + (z1 + 0.121) * r / (rows - 1)
        return head_point(hc, right, f, th, z, 0.0055)
    _grid(B, cols, rows, point, False, MI["hair"])
    P = lambda x, y, z: hc + right * x + f * y + UP * z
    xs = [-0.027 + 0.0054 * j for j in range(11)]
    pts = [P(x, front_y(x, -0.041) + 0.0040 - 20 * x * x, -0.0405 - 9.0 * x * x) for x in xs]
    _tube(B, pts, [0.0048 * (0.45 + 0.55 * math.cos(math.pi * x / 0.058)) for x in xs], MI["hair"], seg=8, flat=0.6, flat_axis=f)
