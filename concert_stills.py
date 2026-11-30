#!/usr/bin/env python3
"""
concert_stills.py - one moment of a piece from every camera, and what stands between each camera and
the players it is there to show.

    blender --background Alcorcon_Orchestra.blend --python concert_stills.py -- \
        --npy Uploads/<piece>.npy --tempo 80 --duration 187 --at 30 --out stills/

      --at 30,95.5        the moments, seconds of music (one directory of stills each)
      --cameras "3,44,76" only these (numbers, or names); default every camera of the cast and the hall's
                          own (Cam 53 to 74: stills only)
      --res 960x540       --samples 16
      --no-render         only the sight-line report

Writes <out>/t<seconds>/cam_<number>.png, a contact sheet <out>/t<seconds>/sheet_<n>.png (12 to a
sheet, each still labelled), and prints the sight lines: for each camera and each player it is for
(its own player, a group camera's players; everyone for the wide cameras), whether the head and the two
hands can be seen from the camera, and what is in the way when they cannot:

    [stills] Cam 76 Cello 2 Close        Cello 2: head ok, L BLOCKED by Human - Cello body (0.42 m in front), R ok

A point counts as blocked when something that is not the player's own (body, clothes, instrument, bow,
mallets, stool) is on the line to it, or when it is outside the picture.
"""
import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

import bpy
from mathutils import Vector

REPO_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_DIR))
import concert_stage as cs             # noqa: E402
import concert_poses as cp             # noqa: E402


def cam_number(name):
    p = name.split()
    return int(p[1]) if len(p) > 1 and p[1].isdigit() else 999


def subjects(ens):
    """camera -> the players it is for."""
    out = {}
    for k, cams in ens.get("player_cams", {}).items():
        for c in cams:
            out.setdefault(c, []).append(k)
    for c, spec in ens.get("group_cams", {}).items():
        out[c] = list(spec[0])
    for c in list(ens.get("wide_cams", [])) + list(ens.get("dolly_cams", [])):
        out.setdefault(c, list(ens["players"]))
    return out


def own(key):
    """Names of the objects that are the player's own."""
    names = set()
    rig = bpy.data.objects.get(key)
    if rig is not None:
        names |= {rig.name} | {o.name for o in rig.children_recursive}
    hum = bpy.data.objects.get(f"Human - {key}")
    if hum is not None:
        names |= {o.name for o in hum.children_recursive}
    pre = (cp.body_name(key), f"{key} Bow", f"{key} Mallet", f"Stool - {key}", f"Stool Footring - {key}", f"{key} Stand",
           f"{key} Live String")
    names |= {o.name for o in bpy.data.objects if o.name.startswith(pre)}
    return names


def points(key):
    """{"head": p, "L": p, "R": p}, world: the person's (or, without one, nothing but the head)."""
    import concert_stagekit as sk
    hum = bpy.data.objects.get(f"Human - {key}")
    if hum is None:
        return {"head": Vector(sk.head_mouth(key)) + Vector((0, 0, 0.06))}
    pb = hum.pose.bones
    M = hum.matrix_world
    return {"head": M @ ((pb["head"].head + pb["head"].tail) / 2),
            "L": M @ pb["wrist.L"].tail, "R": M @ pb["wrist.R"].tail}


def in_frame(scene, cam, p):
    from bpy_extras.object_utils import world_to_camera_view
    v = world_to_camera_view(scene, cam, p)
    return v.z > 0 and 0.02 <= v.x <= 0.98 and 0.02 <= v.y <= 0.98


def sight(scene, dg, cam, key, mine):
    res = {}
    o = cam.matrix_world.translation
    for tag, p in points(key).items():
        if not in_frame(scene, cam, p):
            res[tag] = "out of the picture"
            continue
        d = p - o
        dist = d.length
        d.normalize()
        start, blocked = o + d * 0.05, None
        for _ in range(12):                                   # through the player's own things, to the first that is not
            hit, loc, _n, _i, ob, _m = scene.ray_cast(dg, start, d, distance=max(0.0, dist - 0.06 - (start - o).length))
            if not hit:
                break
            if ob.name not in mine and not ob.hide_render:
                blocked = f"BLOCKED by {ob.name} ({dist - (loc - o).length:.2f} m in front)"
                break
            start = loc + d * 0.01
        res[tag] = blocked or "ok"
    return res


def label(path, text):
    """The camera's name along the bottom of a still (ffmpeg drawtext)."""
    tmp = path.with_suffix(".l.png")
    safe = text.replace(":", " ").replace("'", "").replace(",", " ")
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(path), "-vf",
                        f"drawtext=text='{safe}':x=8:y=h-th-8:fontsize=h/18:fontcolor=white:box=1:boxcolor=black@0.6",
                        str(tmp)])
    if r.returncode == 0:
        tmp.replace(path)


def sheets(files, out_dir, per=12, cols=4, width=640):
    made = []
    for n in range(0, len(files), per):
        part = files[n:n + per]
        ins = sum((["-i", str(f)] for f in part), [])
        scale = "".join(f"[{i}]scale={width}:{int(width * 9 / 16)}[s{i}];" for i in range(len(part)))
        lay = "|".join(f"{(i % cols) * width}_{(i // cols) * int(width * 9 / 16)}" for i in range(len(part)))
        out = out_dir / f"sheet_{n // per + 1}.png"
        fc = scale + "".join(f"[s{i}]" for i in range(len(part))) + f"xstack=inputs={len(part)}:layout={lay}:fill=black"
        if len(part) == 1:
            fc = f"[0]scale={width}:-1"
        if subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *ins, "-filter_complex", fc, str(out)]).returncode == 0:
            made.append(out)
    return made


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser(prog="concert_stills.py")
    p.add_argument("--npy", required=True)
    p.add_argument("--tempo", type=float, required=True)
    p.add_argument("--duration", type=float, required=True)
    p.add_argument("--at", default="30")
    p.add_argument("--out", required=True)
    p.add_argument("--cameras", default=None)
    p.add_argument("--res", default="960x540")
    p.add_argument("--samples", type=int, default=16)
    p.add_argument("--no-render", action="store_true")
    p.add_argument("--count-in", type=float, default=0.0, help="as concert_stage.py: --at is then video time")
    a = p.parse_args(argv)
    scene = bpy.data.scenes["Concert Stage"]
    ens = json.loads(bpy.data.objects["Stage Controls"]["ensemble_json"])
    subj = subjects(ens)
    # the cast's cameras, and the hall's and the recital's own (no players to check: the still only)
    cams = sorted((o.name for o in bpy.data.objects if o.type == 'CAMERA' and (o.name in subj or 53 <= cam_number(o.name) <= 74)),
                  key=cam_number)
    for c in cams:
        subj.setdefault(c, [])
    if a.cameras:
        want = [w.strip() for w in a.cameras.split(",")]
        cams = [c for c in cams if c in want or str(cam_number(c)) in want]
    perf = cs.Performance(a.npy, a.tempo, a.duration, None, 7, cams[0], "none", a.count_in)
    scene.render.engine = 'BLENDER_EEVEE'
    scene.eevee.taa_render_samples = a.samples
    scene.render.resolution_x, scene.render.resolution_y = (int(v) for v in a.res.split("x"))
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    mine = {k: own(k) for k in ens["players"]}
    bad = 0
    for at in (float(v) for v in a.at.split(",")):
        fi = int(round(at * cs.FPS))
        scene.frame_set(fi)
        perf.apply(scene, fi / cs.FPS, set_camera=False)
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        out = Path(a.out) / f"t{at:g}"
        out.mkdir(parents=True, exist_ok=True)
        files = []
        for c in cams:
            cam = bpy.data.objects[c]
            scene.camera = cam
            import concert_audience as ca                     # the audience's picture, for the cameras that stand where
            ca.show(c, bpy.data.objects["Stage Controls"].get("house", 1.0))    # it was taken
            bpy.context.view_layer.update()
            for k in subj[c]:
                if k not in mine:
                    continue
                r = sight(scene, dg, cam, k, mine[k])
                wide = len(subj[c]) > 6
                if wide and all(v == "ok" for v in r.values()):
                    continue
                bad += sum(v != "ok" for v in r.values())
                print(f"[stills] t={at:g} {c[:44]:44s} {k}: " + ", ".join(f"{t} {v}" for t, v in r.items()), flush=True)
            if not a.no_render:
                f = out / f"cam_{cam_number(c):02d}.png"
                scene.render.filepath = str(f)
                bpy.ops.render.render(write_still=True, scene=scene.name)
                label(f, c)
                files.append(f)
        for s in sheets(files, out):
            print(f"[stills] {s}")
    perf.restore()
    print(f"[stills] {len(cams)} cameras, {bad} sight lines not clear")


if __name__ == "__main__":
    main()
