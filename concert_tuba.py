#!/usr/bin/env python3
"""
concert_tuba.py - the tuba's tubing, as one bore from the mouthpiece to the bell.

The tuba the stage was first given had a bell branch, a bottom bow and a second branch that stopped,
open, in mid-air, with the valve slides as rings hanging near it. rebuild() replaces the body, the
leadpipe and the slides (the valves, their braces, the mouthpiece and the bell's rim stay, and so do the
places the hands go: the valve buttons and the bell branch at x -0.10):

  * the main bore is conical all the way: from the valves up the inner branch, over the top bow, down
    the outer branch, round the bottom bow and up the bell branch, wider at every step, into the flare;
  * the leadpipe runs from the mouthpiece along the outer branch and into the first valve;
  * each valve has its own loop of tubing, of its own length, leaving and re-entering its casing.

All in the instrument's own coordinates (the "Tuba" empty's): z up the bell, the player at -y.

    import concert_tuba; concert_tuba.rebuild()        # on an open stage; concert_orchestra.build does it
"""
import math

import bmesh
import bpy
from mathutils import Matrix, Vector

BELL_X = -0.100             # the bell branch's axis (concert_poses.hands_tuba wraps the left hand round it)
OUTER_X = 0.115             # the outer branch
INNER_X = 0.020             # the inner branch, down to the valves
BOW_Z, TOP_Z, BELL_Z0, BELL_Z1 = 0.02, 0.50, 0.60, 0.910
VALVE_X = (0.06, 0.02, -0.02, -0.06)                    # first valve (the leadpipe's) to fourth
VALVE_Y, VALVE_R = -0.100, 0.016
LOOP_Y, LOOP_R, LOOP_HALF = -0.070, 0.0075, 0.011
LOOP_PORT_Z = 0.205
LOOP_BOTTOM = (0.095, 0.135, 0.060, 0.030)              # how far down each valve's loop hangs (its length)
REPLACED = ("Leadpipe", "1st Valve Slide", "3rd Valve Slide", "4th Valve Slide", "Main Tuning Slide")


def _smooth(ctrl, steps=8):
    """Catmull-Rom through the control points [(point, radius)]."""
    P = [Vector(p) for p, _r in ctrl]
    R = [r for _p, r in ctrl]
    out = []
    for i in range(len(P) - 1):
        p0, p1, p2, p3 = P[max(i - 1, 0)], P[i], P[i + 1], P[min(i + 2, len(P) - 1)]
        for k in range(steps):
            t = k / steps
            q = 0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                       + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3)
            out.append((q, R[i] + (R[i + 1] - R[i]) * t))
    out.append((P[-1], R[-1]))
    return out


def _sweep(bm, path, seg=24, cap0=False, cap1=False):
    """A tube along [(point, radius)], parallel-transport frames (as concert_stagekit.tube_mesh)."""
    pts = [Vector(p) for p, _r in path]
    n = len(pts)
    tan = [(pts[min(i + 1, n - 1)] - pts[max(i - 1, 0)]).normalized() for i in range(n)]
    ref = Vector((0, 0, 1)) if abs(tan[0].z) < 0.9 else Vector((1, 0, 0))
    nrm = tan[0].cross(ref).normalized()
    rings = []
    for i in range(n):
        if i > 0:
            axis = tan[i - 1].cross(tan[i])
            if axis.length > 1e-8:
                nrm = Matrix.Rotation(tan[i - 1].angle(tan[i]), 3, axis.normalized()) @ nrm
        bi = tan[i].cross(nrm).normalized()
        r = path[i][1]
        rings.append([bm.verts.new(pts[i] + r * (math.cos(2 * math.pi * k / seg) * nrm + math.sin(2 * math.pi * k / seg) * bi))
                      for k in range(seg)])
    for i in range(n - 1):
        for k in range(seg):
            bm.faces.new((rings[i][k], rings[i][(k + 1) % seg], rings[i + 1][(k + 1) % seg], rings[i + 1][k]))
    if cap0:
        bm.faces.new(list(reversed(rings[0])))
    if cap1:
        bm.faces.new(rings[-1])


def main_bore():
    """[(point, radius)] from the fourth valve to the bell's rim: wider at every step."""
    cx_top, r_top = (OUTER_X + INNER_X) / 2, (OUTER_X - INNER_X) / 2
    cx_bow, r_bow = (OUTER_X + BELL_X) / 2, (OUTER_X - BELL_X) / 2
    line = []                                                 # the centre line, in order
    tail = _smooth([(Vector((VALVE_X[3], VALVE_Y + VALVE_R - 0.004, 0.225)), 0), (Vector((-0.035, -0.058, 0.232)), 0),
                    (Vector((0.004, -0.022, 0.262)), 0), (Vector((INNER_X, 0.0, 0.315)), 0),
                    (Vector((INNER_X, 0.0, 0.37)), 0)], steps=8)
    line += [p for p, _ in tail]
    line += [Vector((INNER_X, 0, 0.37 + (TOP_Z - 0.37) * k / 6)) for k in range(1, 7)]
    line += [Vector((cx_top - r_top * math.cos(a), 0, TOP_Z + r_top * math.sin(a)))
             for a in (math.pi * k / 16 for k in range(1, 17))]
    line += [Vector((OUTER_X, 0, TOP_Z + (BOW_Z - TOP_Z) * k / 12)) for k in range(1, 13)]
    line += [Vector((cx_bow + r_bow * math.cos(a), 0, BOW_Z - r_bow * math.sin(a)))
             for a in (math.pi * k / 24 for k in range(1, 25))]
    n_branch = len(line)
    line += [Vector((BELL_X, 0, BOW_Z + (BELL_Z0 - BOW_Z) * k / 14)) for k in range(1, 15)]
    line += [Vector((BELL_X, 0, BELL_Z0 + (BELL_Z1 - BELL_Z0) * k / 20)) for k in range(1, 21)]
    # radius by the length of bore behind each point: 16 mm at the valve to 60 mm where the bell branch
    # starts, then what the hands expect on the branch (76 mm at z 0.44), then the flare
    s = [0.0]
    for a, b in zip(line, line[1:]):
        s.append(s[-1] + (b - a).length)
    s_branch = s[n_branch - 1]
    path = []
    for p, d in zip(line, s):
        if d <= s_branch:
            r = 0.016 + (0.060 - 0.016) * (d / s_branch) ** 1.15
        elif p.z <= BELL_Z0:
            r = 0.060 + 0.036 * (p.z - BOW_Z) / (BELL_Z0 - BOW_Z) * (BELL_Z0 - BOW_Z) / 1.0 + 0.0
            r = 0.060 + (0.0816 - 0.060) * (p.z - BOW_Z) / (BELL_Z0 - BOW_Z)
        else:
            u = (p.z - BELL_Z0) / (BELL_Z1 - BELL_Z0)
            r = 0.0816 + 0.012 * u + 0.1214 * u ** 3.4
        path.append((p, r))
    return path


def leadpipe():
    """From the mouthpiece's shank, back along the front of the outer branch and into the first valve."""
    y = -0.052                                                # lying on the outer branch
    return _smooth([(Vector((0.140, -0.150, 0.447)), 0.0062), (Vector((0.140, -0.100, 0.447)), 0.0066),
                    (Vector((0.136, y - 0.004, 0.436)), 0.0072), (Vector((0.128, y, 0.395)), 0.0078),
                    (Vector((0.118, y - 0.006, 0.345)), 0.0084), (Vector((0.098, -0.082, 0.305)), 0.0088),
                    (Vector((VALVE_X[0] + VALVE_R - 0.003, VALVE_Y, 0.300)), 0.0090)], steps=8)


def valve_loop(i):
    x, zb = VALVE_X[i], LOOP_BOTTOM[i]
    back = VALVE_Y + VALVE_R - 0.004
    down = [(Vector((x - LOOP_HALF, back, LOOP_PORT_Z)), LOOP_R), (Vector((x - LOOP_HALF, LOOP_Y - 0.004, LOOP_PORT_Z)), LOOP_R),
            (Vector((x - LOOP_HALF, LOOP_Y, LOOP_PORT_Z - 0.012)), LOOP_R), (Vector((x - LOOP_HALF, LOOP_Y, zb + LOOP_HALF)), LOOP_R)]
    bow = [(Vector((x - LOOP_HALF * math.cos(a), LOOP_Y, zb + LOOP_HALF - LOOP_HALF * math.sin(a))), LOOP_R)
           for a in (math.pi * k / 6 for k in range(1, 6))]
    up = [(Vector((2 * x - p.x, p.y, p.z)), r) for p, r in reversed(down)]
    return _smooth(down + bow + up, steps=5)


def rebuild(key="Tuba"):
    rig = bpy.data.objects.get(key)
    body = bpy.data.objects.get(f"{key} Body")
    if rig is None or body is None:
        return False
    for part in REPLACED:
        ob = bpy.data.objects.get(f"{key} {part}")
        if ob is not None:
            bpy.data.objects.remove(ob, do_unlink=True)
    bm = bmesh.new()
    _sweep(bm, main_bore(), seg=32)
    _sweep(bm, leadpipe(), seg=14)
    for i in range(4):
        _sweep(bm, valve_loop(i), seg=12)
    for z in (0.12, 0.40):                                    # stays between the branches
        for a, b in ((BELL_X + 0.06, INNER_X if z > 0.3 else OUTER_X - 0.04),):
            _sweep(bm, [(Vector((a, 0, z)), 0.005), (Vector((b, 0, z)), 0.005)], seg=8, cap0=True, cap1=True)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    for f in bm.faces:
        f.smooth = True
    inv = (rig.matrix_world.inverted() @ body.matrix_world).inverted()      # rig coordinates -> the body's own
    bmesh.ops.transform(bm, matrix=inv, verts=bm.verts[:])
    mats = list(body.data.materials)
    me = bpy.data.meshes.new(f"{key} Body")
    bm.to_mesh(me)
    bm.free()
    for m in mats[:1]:
        me.materials.append(m)
    old = body.data
    body.data = me
    if old.users == 0:
        bpy.data.meshes.remove(old)
    print(f"[tuba] {key}: one bore from the valves to the bell, a leadpipe and four valve loops ({len(me.vertices)} vertices)")
    return True
