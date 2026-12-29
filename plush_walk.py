#!/usr/bin/env python3
"""
plush_walk.py - a story video for a quartet piece: two plush friends walk a path that comes back to
their home, and sixteen plush zoo animals, one for each player, turn up beside it to play.

Same contract as concert_stage.py: the animation is procedural (frame N is at t = N/FPS whoever
renders it), frames land in --out as frame_%06d.png, and the mp3 is muxed afterwards (concert_mux.sh).
The scene is built from nothing each run; no .blend is needed.

    blender --background --python plush_walk.py -- --npy Uploads/b336w_....npy \
        --tempo-map "0 100 458 100 477 50" --duration 294 --out frames_plush_b336w \
        [--res-x 640 --res-y 360] [--frame-start 0 --frame-end 299] [--frames 0,900,4000] [--check]

--tempo-map is the t statement of the piece (WreckingCrew_quartet.py prints it as "ritard: ..."; it is
the line starting "t " in new_output.csd).  --tempo N alone means that tempo throughout.

The story against the music (times from the piece's own notes, not written in here):
  each player is one animal; a player's notes in a row are a spell (a silence of SPELL_GAP beats ends
  it).  Before a spell the animal comes out of the trees to a place a little ahead of the friends; it
  plays there, and when the friends have gone by it falls in behind them until the spell is over, then
  goes back into the trees.  A short wait before its next spell and it runs ahead along the path.
  The friends stop at the bridge (--stop "m:ss m:ss"), where the oboe martele player stands in a troll
  costume; the costume comes off at the end of the stop and he joins the others.
  The wood about the bridge is bare, and as the friends come to it the day goes dark and mist lies on
  the water; when the troll is found out the sun comes back and the bare trees come into leaf and
  blossom (Scenery).

The animals find their own way (Walk.simulate): each picks a way round the others before it moves,
and one that still runs into somebody steps back and tries another way.  --check prints how that
came out (bumps, overlaps, late arrivals) without building the scenery or rendering.

Blender 5.x, EEVEE.  On fs1 run it under a memory cap:
    systemd-run --user --scope -q -p MemoryMax=14G -p MemorySwapMax=0 blender --background --python plush_walk.py -- ...

On the cluster (render_farm.sh), with the walk worked out once and kept, so that every process
renders the same one (make the file first with --check --tracks FILE, and copy it, this program and
the .npy and .mp3 to the PVC):
    SHARE=1 SCRIPT=plush_walk.py ./render_farm.sh --npy Uploads/b336w_....npy --tempo 100 --duration 294 \
        --out frames_plush_b336w_v3 --res-x 1920 --res-y 1080 --tempo-map 0:100,458:100,477:50 --tracks plush_b336w.tracks.npz
"""
import argparse
import math
import os
import sys
import time
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

FPS = 30
SPELL_GAP = 6.0            # beats of silence that end a player's spell
SPEED = 1.0                # the friends' walk, units a second (an animal is about 1.5 units tall)
DASH = 12.0                # a wait shorter than this (seconds) and the animal runs ahead along the path
OFFSTAGE = 17.0            # how far into the trees (to the inside of the loop) an animal waits
ENTER, EXIT = (5.0, 1.0), (1.5, 5.5)    # seconds before a spell it comes out; seconds after, it goes back
VMAX, DETOUR_SPEED = 10.0, 5.0          # an animal's top speed, and its speed going round somebody
BACK_SPEED, BACK_TIME = 2.0, 0.3        # the step back after a bump
CLEAR, REPLAN = 0.30, 3                 # the room an animal leaves going round another; frames between looks at the way ahead
IN_THE_TREES = 10.0                     # further than this from the path the animals do not mind each other: they are in the trees
FRINGE = 16.0                           # but from here in they look where they are going, so as to come out of the trees clear of each other
RAIL_JUMP, RAIL_TIME = 1.8, 0.42        # the hop over the bridge rail: height, and seconds each side of the rail
ROOM = {'marimba': 0.35, 'harp': 0.30, 'double bass': 0.20, 'tuba': 0.10, 'bass finger piano': 0.15, 'finger piano': 0.08}   # added to an animal's radius

# pan (column 7 of the notes) -> the player, its animal, how it plays, its place beside the friends
# (to the left of the path, + is the inside of the loop; behind the friends) and how far ahead it waits.
PLAYERS = {
    13: ('harp',              'Kangaroo',   'pluck',  (2.6, 1.5)),
    2:  ('finger piano',      'Meerkat',    'pluck',  (-1.9, 0.5)),
    11: ('marimba',           'Zebra',      'strike', (3.7, 4.6)),
    8:  ('violin pizzicato',  'Lemur',      'pluck',  (-2.0, 3.0)),
    6:  ('flute',             'Aardvark',   'wind',   (2.0, 0.0)),
    12: ('french horn',       'Rhinoceros', 'wind',   (4.6, 2.5)),
    10: ('oboe',              'Otter',      'wind',   (2.0, 3.2)),
    4:  ('clarinet',          'Panda',      'wind',   (3.5, 0.2)),
    5:  ('tuba',              'Elephant',   'wind',   (5.5, 4.3)),
    15: ('double bass',       'Giraffe',    'pluck',  (3.8, 8.3)),
    3:  ('bassoon',           'Hippo',      'wind',   (2.2, 7.0)),
    9:  ('bass finger piano', 'Gorilla',    'pluck',  (4.9, 6.5)),
    1:  ('violin martele',    'Flamingo',   'bow',    (-2.2, 5.5)),
    7:  ('clarinet martele',  'Penguin',    'wind',   (1.7, 5.6)),
    16: ('trumpet',           'Lion',       'wind',   (-2.4, 8.0)),
    14: ('oboe martele',      'Tortoise',   'wind',   (1.2, 9.5)),       # the troll
}
TROLL = 14

# The animals.  Colours are linear RGB.  leg: extra leg length; neck: extra neck; fat, tall: the torso.
ANIMALS = {
    'Aardvark':   dict(body=(0.55, 0.38, 0.30), belly=(0.75, 0.60, 0.50), ears='long', snout='long', tail='thick'),
    'Kangaroo':   dict(body=(0.62, 0.40, 0.22), belly=(0.86, 0.72, 0.52), ears='long', snout='short', tail='thick', foot=1.5, tall=1.1),
    'Meerkat':    dict(body=(0.66, 0.52, 0.34), belly=(0.82, 0.72, 0.55), ears='small', snout='short', tail='thin', size=0.78, fat=0.8, tall=1.2, mask=(0.12, 0.08, 0.05)),
    'Zebra':      dict(body=(0.9, 0.9, 0.9), belly=(0.95, 0.95, 0.95), ears='point', snout='muzzle', tail='tuft', stripes=True, crest=(0.03, 0.03, 0.03), muzzle=(0.08, 0.08, 0.08)),
    'Lemur':      dict(body=(0.42, 0.42, 0.45), belly=(0.9, 0.9, 0.88), ears='small', snout='short', tail='ringed', size=0.85, mask=(0.03, 0.03, 0.03), face=(0.92, 0.92, 0.9)),
    'Rhinoceros': dict(body=(0.42, 0.44, 0.48), belly=(0.55, 0.57, 0.6), ears='small', snout='horn', tail='thin', size=1.2, fat=1.2),
    'Otter':      dict(body=(0.33, 0.20, 0.11), belly=(0.80, 0.68, 0.52), ears='small', snout='short', tail='thick', size=0.9, muzzle=(0.85, 0.75, 0.6)),
    'Panda':      dict(body=(0.93, 0.93, 0.92), belly=(0.96, 0.96, 0.95), ears='round', snout='short', tail='pom', limb=(0.03, 0.03, 0.03), ear=(0.03, 0.03, 0.03), mask=(0.03, 0.03, 0.03), fat=1.1),
    'Elephant':   dict(body=(0.50, 0.55, 0.66), belly=(0.62, 0.67, 0.76), ears='flap', snout='trunk', tail='tuft', size=1.35, fat=1.25),
    'Giraffe':    dict(body=(0.95, 0.72, 0.25), belly=(0.97, 0.85, 0.55), ears='point', snout='muzzle', tail='tuft', spots=True, neck=0.85, leg=0.45, size=1.1, knobs=True, muzzle=(0.85, 0.70, 0.50)),
    'Hippo':      dict(body=(0.52, 0.42, 0.56), belly=(0.80, 0.62, 0.70), ears='small', snout='wide', tail='pom', size=1.2, fat=1.3, muzzle=(0.72, 0.52, 0.62)),
    'Gorilla':    dict(body=(0.07, 0.07, 0.08), belly=(0.20, 0.20, 0.22), ears='small', snout='short', tail='none', size=1.2, fat=1.2, arm=1.35, muzzle=(0.25, 0.25, 0.27), face=(0.22, 0.22, 0.24)),
    'Flamingo':   dict(body=(0.98, 0.42, 0.55), belly=(1.0, 0.62, 0.70), ears='none', snout='bill', tail='pom', neck=0.55, leg=0.7, leg_r=0.04, one_leg=True, foot=0.7, wing=True, size=0.95, fat=0.85),
    'Penguin':    dict(body=(0.03, 0.03, 0.05), belly=(0.96, 0.96, 0.96), ears='none', snout='beak', tail='none', wing=True, foot_col=(1.0, 0.45, 0.05), size=0.9, big_belly=True),
    'Lion':       dict(body=(0.85, 0.58, 0.20), belly=(0.95, 0.80, 0.50), ears='round', snout='short', tail='tuft', mane=(0.38, 0.17, 0.05), size=1.1, muzzle=(0.96, 0.88, 0.70)),
    'Tortoise':   dict(body=(0.36, 0.55, 0.20), belly=(0.80, 0.78, 0.45), ears='none', snout='short', tail='none', shell=(0.16, 0.30, 0.10), size=0.9),
    'Koala':      dict(body=(0.52, 0.54, 0.58), belly=(0.90, 0.90, 0.90), ears='fluffy', snout='nose', tail='none', size=0.8, ear=(0.60, 0.62, 0.66)),
    'Wombat':     dict(body=(0.40, 0.27, 0.16), belly=(0.60, 0.46, 0.32), ears='small', snout='nose', tail='none', size=0.75, fat=1.2),
    'Mommy':      dict(body=(0.52, 0.54, 0.58), belly=(0.98, 0.80, 0.84), ears='fluffy', snout='nose', tail='none', size=1.1, ear=(0.60, 0.62, 0.66), big_belly=True),
}


# ---------------------------------------------------------------------------------------- the music
def seconds_of(tempo_map):
    """Beats to seconds under a Csound t statement (WreckingCrew_quartet.seconds_at)."""
    def one(beat):
        t = 0.0
        for (b0, m0), (b1, m1) in zip(tempo_map[:-1], tempo_map[1:]):
            if beat <= b0:
                break
            x = min(beat, b1) - b0
            d0, d1 = 60.0 / m0, 60.0 / m1
            t += d0 * x + (d1 - d0) * x * x / (2.0 * (b1 - b0)) if b1 > b0 else 0.0
        return t + max(0.0, beat - tempo_map[-1][0]) * 60.0 / tempo_map[-1][1]
    return one


def load_piece(npy, tempo_map):
    rows = np.load(npy)
    sec = seconds_of(tempo_map)
    piece = {}
    for pan, (name, animal, style, slot) in PLAYERS.items():
        r = rows[rows[:, 7] == pan]
        if not len(r):
            continue
        r = r[np.argsort(r[:, 1], kind='stable')]
        spells, s0, e0 = [], r[0, 1], r[0, 1] + r[0, 2]
        for x in r[1:]:
            if x[1] - e0 > SPELL_GAP:
                spells.append((s0, e0))
                s0 = x[1]
            e0 = max(e0, x[1] + x[2])
        spells.append((s0, e0))
        piece[pan] = dict(name=name, animal=animal, style=style, slot=slot,
                          att=np.array([sec(b) for b in r[:, 1]]),
                          end=np.array([sec(b) for b in r[:, 1] + r[:, 2]]),
                          spells=[(sec(a), sec(b)) for a, b in spells])
    return piece, sec(float((rows[:, 1] + rows[:, 2]).max()))


# ------------------------------------------------------------------------------------- the geometry
MATS = {}


def mat(name, rgb, rough=0.9, sheen=0.6, metallic=0.0, emit=0.0):
    key = (name, tuple(rgb))
    if key in MATS:
        return MATS[key]
    m = bpy.data.materials.new(name)
    if m.node_tree is None:
        m.use_nodes = True
    b = m.node_tree.nodes.get('Principled BSDF')
    for k, v in (('Base Color', (*rgb, 1.0)), ('Roughness', rough), ('Metallic', metallic), ('Sheen Weight', sheen),
                 ('Sheen Roughness', 0.6), ('Emission Color', (*rgb, 1.0)), ('Emission Strength', emit)):
        if k in b.inputs:
            b.inputs[k].default_value = v
    m.diffuse_color = (*rgb, 1.0)
    MATS[key] = m
    return m


def mat_pattern(name, kind, c1, c2):
    """Stripes (the zebra) or patches (the giraffe), in the object's own coordinates."""
    m = mat(name, c1)
    nt = m.node_tree
    b = nt.nodes.get('Principled BSDF')
    tc = nt.nodes.new('ShaderNodeTexCoord')
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.interpolation = 'CONSTANT'
    ramp.color_ramp.elements[0].color = (*c1, 1.0)
    ramp.color_ramp.elements[1].color = (*c2, 1.0)
    if kind == 'stripes':
        tex = nt.nodes.new('ShaderNodeTexWave')
        tex.bands_direction = 'Z'
        tex.inputs['Scale'].default_value = 4.5
        tex.inputs['Distortion'].default_value = 1.2
        ramp.color_ramp.elements[1].position = 0.55
        out = tex.outputs.get('Fac') or tex.outputs[-1]
    else:
        tex = nt.nodes.new('ShaderNodeTexVoronoi')
        tex.feature = 'DISTANCE_TO_EDGE'
        tex.inputs['Scale'].default_value = 3.5
        ramp.color_ramp.elements[1].position = 0.07
        out = tex.outputs['Distance']
    nt.links.new(tc.outputs['Object'], tex.inputs['Vector'])
    nt.links.new(out, ramp.inputs['Fac'])
    nt.links.new(ramp.outputs['Color'], b.inputs['Base Color'])
    return m


class Mesh:
    """One mesh under construction, in several materials."""

    def __init__(self):
        self.bm = bmesh.new()
        self.mats = []

    def _done(self, made, m, smooth=True):
        """Give the new faces their material.  made: what a bmesh operator returned, or None for every face."""
        if m not in self.mats:
            self.mats.append(m)
        i = self.mats.index(m)
        faces = self.bm.faces if made is None else {f for v in made['verts'] for f in v.link_faces}
        for f in faces:
            f.material_index = i
            f.smooth = smooth

    def ell(self, c, r, m, rot=None, seg=16, rings=10):
        mx = Matrix.Translation(c) @ (rot or Matrix()) @ Matrix.Diagonal((r[0], r[1], r[2], 1.0))
        self._done(bmesh.ops.create_uvsphere(self.bm, u_segments=seg, v_segments=rings, radius=1.0, matrix=mx), m)

    def cyl(self, p0, p1, r0, m, r1=None, seg=12):
        p0, p1 = Vector(p0), Vector(p1)
        d = p1 - p0
        mx = Matrix.Translation((p0 + p1) / 2) @ d.to_track_quat('Z', 'Y').to_matrix().to_4x4()
        self._done(bmesh.ops.create_cone(self.bm, cap_ends=True, segments=seg, radius1=r0, radius2=r0 if r1 is None else r1,
                                         depth=d.length, matrix=mx), m)

    def box(self, c, size, m, rot=None):
        mx = Matrix.Translation(c) @ (rot or Matrix()) @ Matrix.Diagonal((size[0], size[1], size[2], 1.0))
        self._done(bmesh.ops.create_cube(self.bm, size=1.0, matrix=mx), m, smooth=False)

    def ring(self, c, R, r, m, rot=None, n=14):
        """A hoop of radius R in the xz plane (turned by rot) about c."""
        rot = rot or Matrix()
        pts = [Vector(c) + rot @ Vector((R * math.cos(a), 0.0, R * math.sin(a)))
               for a in np.linspace(0.0, 2 * math.pi, n + 1)]
        for a, b in zip(pts[:-1], pts[1:]):
            self.cyl(a, b, r, m, seg=8)

    def obj(self, name, parent=None, loc=(0.0, 0.0, 0.0)):
        me = bpy.data.meshes.new(name)
        self.bm.normal_update()
        self.bm.to_mesh(me)
        self.bm.free()
        for m in self.mats:
            me.materials.append(m)
        ob = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(ob)
        ob.parent = parent
        ob.location = loc
        return ob


def mat_vcol(name, rough=0.9, sheen=0.3, emit=0.0):
    """A material that takes its colour from the mesh's colour attribute 'Col' (Scatter)."""
    key = (name, 'vcol')
    if key in MATS:
        return MATS[key]
    m = mat(name, (1.0, 1.0, 1.0), rough=rough, sheen=sheen)
    nt = m.node_tree
    b = nt.nodes.get('Principled BSDF')
    at = nt.nodes.new('ShaderNodeAttribute')
    at.attribute_name = 'Col'
    nt.links.new(at.outputs['Color'], b.inputs['Base Color'])
    if emit:
        nt.links.new(at.outputs['Color'], b.inputs['Emission Color'])
        b.inputs['Emission Strength'].default_value = emit
    MATS[key] = m
    return m


def mat_veil(name, rgb, emit=0.5, soft=2.0):
    """Something soft and see-through (mist, a sunbeam): it fades towards its edges (the sooner the larger
    soft is), and Scenery turns it up and down through the node 'amount'."""
    m = bpy.data.materials.new(name)
    if m.node_tree is None:
        m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    mix = nt.nodes.new('ShaderNodeMixShader')
    clear = nt.nodes.new('ShaderNodeBsdfTransparent')
    glow = nt.nodes.new('ShaderNodeEmission')
    glow.inputs['Color'].default_value = (*rgb, 1.0)
    glow.inputs['Strength'].default_value = emit
    lw = nt.nodes.new('ShaderNodeLayerWeight')
    lw.inputs['Blend'].default_value = 0.35
    inv = nt.nodes.new('ShaderNodeMath')
    inv.operation = 'SUBTRACT'
    inv.inputs[0].default_value = 1.0
    amt = nt.nodes.new('ShaderNodeValue')
    amt.name = 'amount'
    amt.outputs[0].default_value = 0.0
    mul = nt.nodes.new('ShaderNodeMath')
    mul.operation = 'MULTIPLY'
    pw = nt.nodes.new('ShaderNodeMath')
    pw.operation = 'POWER'
    pw.inputs[1].default_value = soft
    nt.links.new(lw.outputs['Facing'], inv.inputs[1])
    nt.links.new(inv.outputs[0], pw.inputs[0])
    nt.links.new(pw.outputs[0], mul.inputs[0])
    nt.links.new(amt.outputs[0], mul.inputs[1])
    nt.links.new(mul.outputs[0], mix.inputs[0])
    nt.links.new(clear.outputs[0], mix.inputs[1])
    nt.links.new(glow.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs['Surface'])
    for attr, val in (('surface_render_method', 'BLENDED'), ('blend_method', 'BLEND'), ('use_backface_culling', True)):
        try:
            setattr(m, attr, val)
        except (AttributeError, TypeError):
            pass
    return m


class Scatter:
    """Many copies of a few shapes in one mesh, put together as arrays, each copy with its own colours
    (the colour attribute 'Col', for mat_vcol).  A copy can be given the point it grows from: the mesh then
    has a shape key, 'bud', in which every such copy is shrunk to that point."""
    _shapes = {}

    def __init__(self):
        self.v, self.alt, self.col, self.loops, self.counts, self.n, self.grown = [], [], [], [], [], 0, False

    @classmethod
    def shape(cls, kind, *a):
        """ico, subdivisions | cone or pipe (a cone without its ends), segments, radius at the top (the base radius is 1; z from -0.5 to 0.5)"""
        if (kind, *a) not in cls._shapes:
            bm = bmesh.new()
            if kind == 'ico':
                bmesh.ops.create_icosphere(bm, subdivisions=a[0], radius=1.0)
            else:
                bmesh.ops.create_cone(bm, cap_ends=kind == 'cone', segments=a[0], radius1=1.0, radius2=a[1], depth=1.0)
            bm.verts.index_update()
            faces = [[q.index for q in f.verts] for f in bm.faces]
            cls._shapes[kind, *a] = (np.array([q.co[:] for q in bm.verts]), np.array([i for f in faces for i in f]), np.array([len(f) for f in faces]))
            bm.free()
        return cls._shapes[kind, *a]

    @staticmethod
    def compose(*pieces):
        """One shape of several: (shape, its size, where, which colour).  Returns the shape and each vertex's colour number."""
        v, loops, counts, part, n = [], [], [], [], 0
        for (pv, pl, pc), size, at, which in pieces:
            v.append(pv * np.array(size, float) + np.array(at, float))
            loops.append(pl + n)
            counts.append(pc)
            part.append(np.full(len(pv), which))
            n += len(pv)
        return (np.concatenate(v), np.concatenate(loops), np.concatenate(counts)), np.concatenate(part)

    def raw(self, v, loops, counts, col):
        """A mesh as it stands: its vertices, the corners of its faces, how many corners each face has, a colour for each vertex."""
        self.v.append(v)
        self.alt.append(v)
        self.col.append(np.asarray(col, float))
        self.loops.append(loops + self.n)
        self.counts.append(counts)
        self.n += len(v)

    def _put(self, w, shape, col, shade, part, grow):
        v, loops, counts = shape
        N, nv = w.shape[:2]
        col = np.asarray(col, float)
        c = col[:, part, :] if col.ndim == 3 else np.broadcast_to(col if col.ndim == 1 else col[:, None, :], (N, nv, 3))
        if shade is not None:
            c = c * shade[None, :, None]
        self.v.append(w.reshape(-1, 3))
        self.col.append(np.array(c, float).reshape(-1, 3))
        self.alt.append(w.reshape(-1, 3) if grow is None else np.repeat(np.asarray(grow, float).reshape(N, 3), nv, axis=0))
        self.grown |= grow is not None
        self.loops.append((loops[None, :] + (self.n + nv * np.arange(N))[:, None]).ravel())
        self.counts.append(np.tile(counts, N))
        self.n += N * nv

    def add(self, shape, pos, size=1.0, rotz=None, col=(1.0, 1.0, 1.0), shade=None, part=None, grow=None):
        """Copies of shape at pos (N, 3).  size: one number, (N,) or (N, 3).  rotz (N,): a turn about z.
        col: (3,), (N, 3), or (N, P, 3) with part saying which of the P each vertex takes.  shade: a factor
        for each vertex of the shape.  grow (N, 3): where each copy is when it is a bud."""
        pos = np.asarray(pos, float).reshape(-1, 3)
        N = len(pos)
        if not N:
            return
        size = np.asarray(size, float)
        size = np.full((N, 1), float(size)) if size.ndim == 0 else size.reshape(N, -1)
        w = shape[0][None, :, :] * size[:, None, :]
        if rotz is not None:
            c, s = np.cos(rotz)[:, None], np.sin(rotz)[:, None]
            w = np.stack((w[..., 0] * c - w[..., 1] * s, w[..., 0] * s + w[..., 1] * c, w[..., 2]), -1)
        self._put(w + pos[:, None, :], shape, col, shade, part, grow)

    def tubes(self, p0, p1, r0, r1, col, seg=6, grow=None, ends=True):
        """Round sticks from p0 to p1 (N, 3), r0 thick at p0 and r1 at p1."""
        shape = self.shape('cone' if ends else 'pipe', seg, 1.0)
        v = shape[0]
        p0, p1 = np.asarray(p0, float).reshape(-1, 3), np.asarray(p1, float).reshape(-1, 3)
        N = len(p0)
        if not N:
            return
        r0, r1 = np.broadcast_to(np.asarray(r0, float), (N,)), np.broadcast_to(np.asarray(r1, float), (N,))
        d = p1 - p0
        ln = np.linalg.norm(d, axis=1)
        z = d / np.maximum(ln, 1e-9)[:, None]
        ref = np.where(np.abs(z[:, 2:3]) > 0.99, np.array([1.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]))
        x = np.cross(ref, z)
        x /= np.linalg.norm(x, axis=1)[:, None]
        y = np.cross(z, x)
        rad = np.where(v[None, :, 2] > 0, r1[:, None], r0[:, None])
        w = (v[None, :, 0:1] * rad[..., None]) * x[:, None, :] + (v[None, :, 1:2] * rad[..., None]) * y[:, None, :] \
            + (v[None, :, 2:3] * ln[:, None, None]) * z[:, None, :] + ((p0 + p1) / 2)[:, None, :]
        self._put(w, shape, col, None, None, grow)

    def obj(self, name, material, smooth=True, shadow=True):
        me = bpy.data.meshes.new(name)
        v, loops, counts = np.concatenate(self.v), np.concatenate(self.loops), np.concatenate(self.counts)
        me.vertices.add(len(v))
        me.vertices.foreach_set('co', v.ravel())
        me.loops.add(len(loops))
        me.loops.foreach_set('vertex_index', loops.astype(np.int32))
        me.polygons.add(len(counts))
        me.polygons.foreach_set('loop_start', np.concatenate(([0], np.cumsum(counts)[:-1])).astype(np.int32))
        me.polygons.foreach_set('use_smooth', np.full(len(counts), smooth))
        me.update(calc_edges=True)
        ca = me.color_attributes.new('Col', 'FLOAT_COLOR', 'POINT')
        ca.data.foreach_set('color', np.concatenate((np.concatenate(self.col), np.ones((len(v), 1))), 1).ravel())
        me.materials.append(material)
        ob = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(ob)
        ob.visible_shadow = shadow
        if self.grown:
            ob.shape_key_add(name='Basis')
            k = ob.shape_key_add(name='bud')
            k.data.foreach_set('co', np.concatenate(self.alt).ravel())
            k.slider_min, k.slider_max = -0.5, 1.0
            k.value = 1.0
        return ob


def empty(name):
    ob = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def rot_y(deg):
    return Matrix.Rotation(math.radians(deg), 4, 'Y')


def rot_x(deg):
    return Matrix.Rotation(math.radians(deg), 4, 'X')


def rot_z(deg):
    return Matrix.Rotation(math.radians(deg), 4, 'Z')


def build_animal(name, kind):
    """A plush animal standing at the origin, facing +x.  Returns its parts and where things attach."""
    sp = ANIMALS[kind]
    fur = (mat_pattern(kind + ' fur', 'stripes', sp['body'], (0.03, 0.03, 0.03)) if sp.get('stripes') else
           mat_pattern(kind + ' fur', 'patches', sp['belly'], (0.55, 0.30, 0.10)) if sp.get('spots') else
           mat(kind + ' fur', sp['body']))
    belly = mat(kind + ' belly', sp['belly'])
    limb = mat(kind + ' limb', sp['limb']) if 'limb' in sp else fur
    muzzle = mat(kind + ' muzzle', sp['muzzle']) if 'muzzle' in sp else belly
    button = mat('button', (0.01, 0.01, 0.01), rough=0.25, sheen=0.0)
    fat, tall, leg, neck = sp.get('fat', 1.0), sp.get('tall', 1.0), sp.get('leg', 0.0), sp.get('neck', 0.0)
    top = leg + 0.20 + 0.84 * tall                         # the top of the torso
    hz = top + 0.20 + neck                                 # the middle of the head
    H = Vector((0.03, 0.0, hz))
    b = Mesh()
    b.ell((0, 0, leg + 0.20 + 0.42 * tall), (0.30 * fat, 0.36 * fat, 0.42 * tall), fur)
    bb = 1.35 if sp.get('big_belly') else 1.0
    b.ell((0.15 * fat, 0, leg + 0.18 + 0.40 * tall), (0.18 * fat, 0.25 * fat * bb, 0.30 * tall * bb), belly)
    if neck:
        b.cyl((0, 0, top - 0.12), (0.03, 0, hz - 0.1), 0.13 if neck > 0.7 else 0.07, fur)
    b.ell(H, (0.33, 0.34, 0.31), mat(kind + ' face', sp['face']) if 'face' in sp else fur)
    mouth = Vector((0.40, 0.0, hz - 0.10))
    s = sp['snout']
    if s in ('short', 'muzzle', 'nose'):
        b.ell(H + Vector((0.27, 0, -0.07)), (0.14, 0.16, 0.12) if s != 'muzzle' else (0.20, 0.17, 0.15), muzzle)
        b.ell(H + Vector((0.40 if s != 'muzzle' else 0.45, 0, -0.03)), (0.05, 0.07, 0.06) if s == 'nose' else (0.04, 0.05, 0.04), button)
        mouth = H + Vector((0.42 if s != 'muzzle' else 0.47, 0, -0.12))
    elif s == 'long':                                      # the aardvark
        b.ell(H + Vector((0.42, 0, -0.14)), (0.28, 0.10, 0.10), fur, rot=rot_y(18))
        b.ell(H + Vector((0.68, 0, -0.23)), (0.05, 0.06, 0.05), button)
        mouth = H + Vector((0.68, 0, -0.27))
    elif s == 'trunk':
        for i, (x, z, r) in enumerate([(0.30, -0.05, 0.13), (0.40, -0.14, 0.11), (0.47, -0.27, 0.10), (0.50, -0.41, 0.09),
                                       (0.50, -0.55, 0.08), (0.53, -0.66, 0.075)]):
            b.ell(H + Vector((x, 0, z)), (r, r, r * 1.2), fur, seg=12, rings=8)
        for y in (-0.13, 0.13):
            b.cyl(H + Vector((0.25, y, -0.14)), H + Vector((0.44, y * 1.2, -0.22)), 0.035, mat('ivory', (0.95, 0.92, 0.82)), r1=0.01, seg=8)
        mouth = H + Vector((0.53, 0, -0.72))
    elif s == 'wide':                                      # the hippo
        b.ell(H + Vector((0.27, 0, -0.10)), (0.24, 0.28, 0.18), muzzle)
        for y in (-0.10, 0.10):
            b.ell(H + Vector((0.46, y, -0.02)), (0.035, 0.035, 0.035), button)
        mouth = H + Vector((0.50, 0, -0.14))
    elif s == 'horn':                                      # the rhinoceros
        b.ell(H + Vector((0.27, 0, -0.10)), (0.22, 0.20, 0.16), fur)
        b.cyl(H + Vector((0.38, 0, 0.0)), H + Vector((0.50, 0, 0.30)), 0.085, mat('ivory', (0.95, 0.92, 0.82)), r1=0.01)
        mouth = H + Vector((0.48, 0, -0.14))
    elif s == 'beak':                                      # the penguin
        b.cyl(H + Vector((0.28, 0, -0.05)), H + Vector((0.50, 0, -0.09)), 0.07, mat('beak', (1.0, 0.45, 0.05)), r1=0.01)
        mouth = H + Vector((0.48, 0, -0.10))
    elif s == 'bill':                                      # the flamingo
        b.ell(H + Vector((0.34, 0, -0.10)), (0.14, 0.08, 0.09), mat('bill', (1.0, 0.75, 0.75)), rot=rot_y(30))
        b.ell(H + Vector((0.45, 0, -0.20)), (0.07, 0.06, 0.08), button)
        mouth = H + Vector((0.46, 0, -0.24))
    for y in (-0.14, 0.14):
        if 'mask' in sp:
            b.ell(H + Vector((0.24, y, 0.07)), (0.09, 0.09, 0.10), mat(kind + ' mask', sp['mask']))
        b.ell(H + Vector((0.285 + (0.035 if 'mask' in sp else 0.0), y, 0.08)), (0.04, 0.04, 0.045), button, seg=10, rings=8)
        if 'mask' in sp:                                   # a glint, so the button shows on the dark patch
            b.ell(H + Vector((0.35, y + 0.012, 0.10)), (0.012, 0.012, 0.012), mat('glint', (1, 1, 1), rough=0.2, sheen=0.0), seg=6, rings=4)
    ear = mat(kind + ' ear', sp['ear']) if 'ear' in sp else fur
    for sy in (-1, 1):
        e = sp['ears']
        if e == 'round':
            b.ell(H + Vector((-0.02, sy * 0.25, 0.25)), (0.07, 0.12, 0.12), ear)
        elif e == 'small':
            b.ell(H + Vector((-0.02, sy * 0.27, 0.22)), (0.05, 0.07, 0.07), ear)
        elif e == 'fluffy':                                # the koala
            b.ell(H + Vector((-0.02, sy * 0.33, 0.17)), (0.09, 0.17, 0.17), ear)
            b.ell(H + Vector((0.04, sy * 0.33, 0.17)), (0.05, 0.11, 0.11), belly)
        elif e == 'long':
            b.ell(H + Vector((-0.04, sy * 0.16, 0.46)), (0.05, 0.09, 0.26), ear, rot=rot_x(-sy * 12))
            b.ell(H + Vector((0.0, sy * 0.16, 0.46)), (0.03, 0.055, 0.20), belly, rot=rot_x(-sy * 12))
        elif e == 'point':
            b.ell(H + Vector((-0.04, sy * 0.24, 0.30)), (0.045, 0.07, 0.14), ear, rot=rot_x(-sy * 30))
        elif e == 'flap':                                  # the elephant
            b.ell(H + Vector((-0.08, sy * 0.44, 0.02)), (0.05, 0.27, 0.30), ear, rot=rot_z(sy * 20))
            b.ell(H + Vector((-0.03, sy * 0.45, 0.02)), (0.03, 0.20, 0.23), belly, rot=rot_z(sy * 20))
    if sp.get('knobs'):
        for y in (-0.10, 0.10):
            b.cyl(H + Vector((0, y, 0.25)), H + Vector((0, y, 0.42)), 0.03, fur, seg=8)
            b.ell(H + Vector((0, y, 0.44)), (0.045, 0.045, 0.045), mat('knob', (0.3, 0.16, 0.06)), seg=8, rings=6)
    if 'mane' in sp:
        b.ell(H + Vector((-0.07, 0, 0.0)), (0.26, 0.47, 0.46), mat('mane', sp['mane']))
    if 'crest' in sp:
        for i in range(7):
            b.ell(H + Vector((-0.02 - 0.05 * i, 0, 0.31 - 0.03 * i * i * 0.3)) + Vector((0, 0, -0.07 * max(0, i - 3))),
                  (0.06, 0.04, 0.08), mat('crest', sp['crest']), seg=8, rings=6)
    if 'shell' in sp:
        b.ell((-0.20, 0, leg + 0.62), (0.25, 0.44, 0.50), mat('shell', sp['shell'], rough=0.7, sheen=0.2))
        for i, (y, z) in enumerate([(0, 0.62), (0.2, 0.85), (-0.2, 0.85), (0.2, 0.40), (-0.2, 0.40)]):
            b.ell((-0.42, y, leg + z), (0.05, 0.11, 0.11), mat('shell plate', (0.30, 0.45, 0.14)), seg=10, rings=6)
    t = sp['tail']
    base = Vector((-0.27 * fat, 0, leg + 0.38))
    if t == 'thick':
        b.ell(base + Vector((-0.22, 0, -0.14)), (0.34, 0.11, 0.12), fur, rot=rot_y(-22))
    elif t == 'thin':
        b.cyl(base, base + Vector((-0.45, 0, -0.1)), 0.04, fur, r1=0.02, seg=8)
    elif t == 'tuft':
        b.cyl(base, base + Vector((-0.35, 0, -0.18)), 0.03, fur, seg=8)
        b.ell(base + Vector((-0.38, 0, -0.20)), (0.08, 0.07, 0.07), mat('tuft', (0.12, 0.07, 0.03)), seg=8, rings=6)
    elif t == 'pom':
        b.ell(base + Vector((-0.06, 0, 0.0)), (0.10, 0.10, 0.10), belly if kind != 'Panda' else fur, seg=10, rings=8)
    elif t == 'ringed':
        for i in range(9):
            a = i / 8.0
            b.ell(base + Vector((-0.12 - 0.42 * a, 0, 0.10 + 0.75 * a * a)), (0.085, 0.085, 0.085),
                  mat('ring dark', (0.03, 0.03, 0.03)) if i % 2 else mat('ring light', (0.92, 0.92, 0.9)), seg=10, rings=8)
    root = empty(name)
    body = b.obj(name + ' body', root)
    parts = dict(root=root, body=body, kind=kind, size=sp.get('size', 1.0), mouth=mouth, top=top, fat=fat, leg=leg)
    lr, foot = sp.get('leg_r', 0.13), sp.get('foot', 1.0)
    foot_m = mat(kind + ' foot', sp['foot_col']) if 'foot_col' in sp else limb
    for side, sy in (('L', 1), ('R', -1)):
        g = Mesh()
        g.ell((0, 0, -(0.14 + leg / 2)), (lr, lr, 0.22 + leg / 2), limb if lr > 0.05 else mat(kind + ' shank', (0.95, 0.55, 0.60)))
        g.ell((0.07, 0, -(0.30 + leg) + 0.07), (0.18 * foot, 0.12, 0.08), foot_m)
        parts['leg' + side] = g.obj(f'{name} leg {side}', root, (0, sy * 0.17 * fat, leg + 0.30))
        g = Mesh()
        al = sp.get('arm', 1.0)
        if sp.get('wing'):
            g.ell((0, sy * 0.02, -0.22), (0.11, 0.045, 0.28), fur)
        else:
            g.ell((0, 0, -0.20 * al), (0.10, 0.10, 0.25 * al), limb)
            g.ell((0, 0, -0.42 * al), (0.085, 0.085, 0.085), belly if kind in ('Koala', 'Wombat', 'Mommy') else limb, seg=10, rings=8)
        parts['arm' + side] = g.obj(f'{name} arm {side}', root, (0.04, sy * (0.33 * fat + 0.03), top - 0.22))
    parts['arm_len'] = 0.42 * sp.get('arm', 1.0)
    if sp.get('one_leg'):                                  # the flamingo stands on one
        parts['legL'].rotation_euler = (0.0, -1.1, 0.0)
        parts['legL'].scale = (1.0, 1.0, 0.55)
    root.scale = (parts['size'],) * 3
    return parts


def harness(g, a, holds):
    """A marching band carrier on the animal: straps over the shoulders, a belt, a plate on the chest and a
    bar from the plate to each of the instrument's holds."""
    strap = mat('strap', (0.93, 0.93, 0.90), rough=0.6, sheen=0.2)
    metal = mat('carrier', (0.75, 0.77, 0.80), rough=0.3, sheen=0.0, metallic=0.8)
    fat, top, leg = a['fat'], a['top'], a['leg']
    tall = (top - leg - 0.20) / 0.84
    cz, rx, ry, rz = leg + 0.20 + 0.42 * tall, 0.30 * fat, 0.36 * fat, 0.42 * tall
    for sy in (-1, 1):
        y = sy * 0.22 * fat
        k = math.sqrt(1.0 - (y / ry) ** 2) * 1.06
        pts = [Vector((rx * k * math.cos(f), y, cz + rz * k * math.sin(f))) for f in np.radians(np.linspace(8, 172, 10))]
        for p0, p1 in zip(pts[:-1], pts[1:]):
            g.cyl(p0, p1, 0.03, strap, seg=6)
    belt = [Vector((rx * 1.05 * math.cos(f), ry * 1.05 * math.sin(f), cz + 0.02)) for f in np.linspace(0.0, 2 * math.pi, 17)]
    for p0, p1 in zip(belt[:-1], belt[1:]):
        g.cyl(p0, p1, 0.03, strap, seg=6)
    plate = Vector((rx * 1.05 + 0.03, 0.0, cz + 0.08))
    g.box(plate, (0.05, 0.36 * fat, 0.22), metal)
    for h in holds:
        h = Vector(h)
        g.cyl(plate + Vector((0.02, max(-0.14 * fat, min(0.14 * fat, h.y)), 0.0)), h, 0.02, metal, seg=6)


def build_prop(name, a):
    """The instrument of player `name`, in the animal's coordinates; returns the arms' rest angles (degrees,
    left and right; forward is negative) and how far an attack moves them."""
    m, top, fat = a['mouth'], a['top'], a['fat']
    sh = top - 0.22                                        # the shoulders
    cx = 0.30 * fat
    wood = mat('wood', (0.30, 0.13, 0.05), rough=0.5, sheen=0.1)
    dark = mat('ebony', (0.02, 0.02, 0.02), rough=0.4, sheen=0.1)
    brass = mat('brass', (0.85, 0.60, 0.18), rough=0.3, sheen=0.0, metallic=0.9)
    silver = mat('silver', (0.80, 0.82, 0.85), rough=0.25, sheen=0.0, metallic=0.9)
    gold = mat('gold', (0.90, 0.68, 0.20), rough=0.35, sheen=0.0, metallic=0.6)
    string = mat('string', (0.95, 0.95, 0.9), rough=0.4, sheen=0.0)
    g, tools, pose, holds = Mesh(), {}, (-55, -55, 16), []
    if name == 'flute':
        g.cyl((m.x + 0.02, -0.55, m.z), (m.x + 0.02, 0.30, m.z), 0.028, silver)
        pose, holds = (-100, -100, 6), [(m.x + 0.02, -0.24, m.z), (m.x + 0.02, 0.16, m.z)]
    elif name in ('oboe', 'oboe martele', 'clarinet', 'clarinet martele'):
        col = dark if 'clarinet' in name else mat('oboe wood', (0.33, 0.10, 0.05), rough=0.4, sheen=0.1)
        end = Vector((m.x + 0.42, 0, m.z - 0.52))
        g.cyl(m, end, 0.028, col, r1=0.034)
        g.cyl(end, end + Vector((0.07, 0, -0.09)), 0.034, col, r1=0.085 if 'clarinet' in name else 0.055)
        for k in (0.3, 0.5, 0.7):
            g.ell(Vector(m).lerp(end, k) + Vector((0.02, 0, 0.02)), (0.02, 0.02, 0.02), silver, seg=8, rings=6)
        pose, holds = (-62, -62, 8), [Vector(m).lerp(end, 0.62)]
    elif name == 'bassoon':
        lo, hi = Vector((cx + 0.10, -0.30, 0.25 + a['leg'])), Vector((cx - 0.05, -0.24, top + 0.75))
        g.cyl(lo, hi, 0.06, mat('bassoon', (0.35, 0.05, 0.05), rough=0.4, sheen=0.1), r1=0.045)
        g.cyl(hi, hi + Vector((0, 0, 0.06)), 0.05, silver)
        g.cyl(lo.lerp(hi, 0.62), m, 0.013, silver, seg=8)
        pose, holds = (-45, -70, 8), [lo.lerp(hi, 0.36)]
    elif name == 'trumpet':
        e = m + Vector((0.62, 0, 0))
        g.cyl(m, e - Vector((0.16, 0, 0)), 0.022, brass)
        g.cyl(e - Vector((0.16, 0, 0)), e, 0.022, brass, r1=0.12)
        g.box(m + Vector((0.22, 0, -0.03)), (0.12, 0.05, 0.10), brass)
        pose, holds = (-95, -95, 8), [m + Vector((0.28, 0, -0.03))]
    elif name == 'french horn':
        c = Vector((cx + 0.14, 0.05, sh - 0.12))
        g.ring(c, 0.22, 0.03, brass, rot=rot_z(20))
        g.ring(c, 0.14, 0.025, brass, rot=rot_z(20))
        g.cyl(c + Vector((0.0, -0.10, -0.18)), c + Vector((-0.08, -0.42, -0.26)), 0.04, brass, r1=0.24)
        g.cyl(c + Vector((0.05, 0.02, 0.21)), m, 0.014, brass, seg=8)
        pose, holds = (-50, -35, 6), [c + Vector((-0.2, 0, 0))]
    elif name == 'tuba':
        c = Vector((cx + 0.20, 0.0, sh - 0.25))
        g.ring(c, 0.30, 0.07, brass)
        g.ring(c, 0.17, 0.05, brass)
        g.cyl(c + Vector((0.12, 0, 0.25)), c + Vector((0.12, 0, 0.75)), 0.08, brass, r1=0.13)
        g.cyl(c + Vector((0.12, 0, 0.75)), c + Vector((0.14, 0, 1.05)), 0.13, brass, r1=0.42, seg=20)
        g.cyl(c + Vector((-0.10, 0, 0.28)), m, 0.02, brass, seg=8)
        pose, holds = (-48, -48, 5), [c + Vector((-0.28, 0.1, 0)), c + Vector((-0.28, -0.1, 0))]
    elif name in ('violin pizzicato', 'violin martele'):
        c = Vector((cx + 0.12, 0.05, sh - (0.22 if 'pizz' in name else 0.02)))
        tip = c + Vector((0.02, 0.62, 0.22 if 'pizz' in name else 0.05))
        r = rot_x(-20 if 'pizz' in name else -5)
        g.ell(c, (0.055, 0.21, 0.15), wood, rot=r)
        g.ell(c + r @ Vector((0, 0.17, 0)), (0.05, 0.12, 0.11), wood, rot=r)
        g.cyl(c + Vector((0.05, 0.1, 0.03)), tip, 0.022, dark, seg=8)
        g.ell(tip, (0.04, 0.04, 0.04), wood, seg=8, rings=6)
        pose, holds = ((-70, -50, 14) if 'pizz' in name else (-80, -78, 4)), [c + Vector((-0.04, 0, -0.05))]
        if 'martele' in name:                              # the bow, in the right hand
            t = Mesh()
            t.cyl((0, -0.10, -a['arm_len']), (0, 0.95, -a['arm_len'] - 0.02), 0.012, mat('bow', (0.45, 0.25, 0.1)), seg=6)
            tools['R'] = t
    elif name == 'double bass':
        c = Vector((cx + 0.22, 0.05, 0.62))
        g.ell(c, (0.15, 0.36, 0.44), wood)
        g.ell(c + Vector((0, 0, 0.42)), (0.13, 0.26, 0.30), wood)
        g.cyl(c + Vector((0.08, 0, 0.55)), c + Vector((0.08, 0, 1.45)), 0.04, dark, seg=8)
        g.ell(c + Vector((0.08, 0, 1.50)), (0.06, 0.06, 0.08), wood, seg=8, rings=6)
        g.cyl(c + Vector((0, 0, -0.42)), c + Vector((0, 0, -0.62)), 0.02, silver, seg=6)
        for y in (-0.03, 0.0, 0.03):
            g.cyl(c + Vector((0.155, y, -0.15)), c + Vector((0.125, y, 1.45)), 0.006, string, seg=4)
        pose, holds = (-60, -45, 14), [c + Vector((-0.13, 0.1, 0.25)), c + Vector((-0.13, -0.1, 0.25))]
    elif name == 'harp':
        x0, x1, z1 = cx + 0.15, cx + 0.80, 1.85
        g.cyl((x1, 0, 0.18), (x1, 0, z1), 0.04, gold)
        g.cyl((x0, 0, 0.18), (x0 + 0.12, 0, z1 - 0.25), 0.06, gold, r1=0.04)
        g.cyl((x0 + 0.12, 0, z1 - 0.25), (x1, 0, z1), 0.035, gold)
        g.box(((x0 + x1) / 2, 0, 0.17), (x1 - x0 + 0.2, 0.34, 0.08), gold)
        for wx in (x0 - 0.04, x1 + 0.04):               # on wheels, like the marimba
            for wy in (-0.19, 0.19):
                g.cyl((wx, wy - 0.03, 0.08), (wx, wy + 0.03, 0.08), 0.08, dark, seg=12)
                g.cyl((wx, wy, 0.08), (wx, wy, 0.16), 0.015, dark, seg=6)
        for i in range(9):
            k = (i + 1) / 10.0
            g.cyl((x0 + 0.03 + (x1 - x0) * k * 0.9, 0, 0.21 + 0.2 * (1 - k)), (x0 + 0.12 + (x1 - x0 - 0.12) * k, 0, z1 - 0.25 * (1 - k)), 0.006, string, seg=4)
        pose, holds = (-62, -62, 16), [(x0 - 0.02, 0.1, sh - 0.25), (x0 - 0.02, -0.1, sh - 0.25)]
    elif name == 'marimba':
        z, x = sh - 0.16, cx + 0.62
        for i in range(11):
            y = (i - 5) * 0.115
            ln = 0.40 - 0.016 * i
            g.box((x, y, z), (ln, 0.095, 0.035), mat('rosewood', (0.42, 0.14, 0.06), rough=0.5, sheen=0.1) if i % 2 else mat('padauk', (0.60, 0.22, 0.08), rough=0.5, sheen=0.1))
            g.cyl((x, y, z - 0.04), (x, y, z - 0.10 - 0.03 * (10 - i)), 0.035, silver, seg=8)
        for dx in (-0.16, 0.16):
            g.box((x + dx, 0, z - 0.03), (0.03, 1.36, 0.03), dark)
        for dx, dy in ((-0.16, -0.66), (0.16, -0.66), (-0.16, 0.66), (0.16, 0.66)):
            g.cyl((x + dx, dy, z - 0.03), (x + dx, dy, 0.08), 0.018, dark, seg=6)
            g.cyl((x + dx, dy - 0.03, 0.06), (x + dx, dy + 0.03, 0.06), 0.06, dark, seg=10)
        for side in ('L', 'R'):
            t = Mesh()
            t.cyl((0, 0, -a['arm_len'] + 0.05), (0, 0, -a['arm_len'] - 0.36), 0.012, mat('mallet stick', (0.8, 0.65, 0.4)), seg=6)
            t.ell((0, 0, -a['arm_len'] - 0.38), (0.045, 0.045, 0.045), mat('mallet head', (0.75, 0.10, 0.10)), seg=10, rings=8)
            tools[side] = t
        pose, holds = (-96, -96, 16), [(x - 0.16, 0.3, z - 0.03), (x - 0.16, -0.3, z - 0.03)]
    elif name in ('finger piano', 'bass finger piano'):
        big = 'bass' in name
        c = Vector((cx + (0.36 if big else 0.30), 0, sh - (0.44 if big else 0.34)))
        sz = (0.46, 0.74, 0.30) if big else (0.38, 0.58, 0.14)
        g.box(c, sz, mat('kalimba wood', (0.62, 0.36, 0.14), rough=0.5, sheen=0.1), rot=rot_y(-12))
        for i in range(7):
            y = (i - 3) * sz[1] / 8.5
            ln = sz[0] * (0.9 - 0.08 * abs(i - 3))
            g.box(c + Vector((0.04 - (sz[0] - ln) / 2, y, sz[2] / 2 + 0.012)), (ln, sz[1] / 13, 0.012), silver, rot=rot_y(-12))
        pose, holds = (-58, -58, 14), [c + Vector((-sz[0] * 0.45, 0.12, -0.02)), c + Vector((-sz[0] * 0.45, -0.12, -0.02))]
    harness(g, a, holds)
    prop = g.obj(a['root'].name + ' ' + name, a['root'])
    for side, t in tools.items():
        t.obj(f'{a["root"].name} tool {side}', a['arm' + side])
    return prop, pose


def build_costume():
    """The troll: a shaggy cloak and a horned hood, over the tortoise."""
    g = Mesh()
    moss = mat('troll moss', (0.10, 0.16, 0.06))
    g.ell((0, 0, 0.72), (0.52, 0.58, 0.76), moss)
    g.ell((0.03, 0, 1.42), (0.46, 0.47, 0.42), mat('troll hood', (0.16, 0.20, 0.08)))
    bone = mat('ivory', (0.95, 0.92, 0.82))
    for sy in (-1, 1):
        g.cyl((0.0, sy * 0.30, 1.70), (0.05, sy * 0.52, 2.05), 0.09, bone, r1=0.01)
        g.ell((0.40, sy * 0.17, 1.52), (0.09, 0.10, 0.11), mat('troll eye', (1.0, 0.85, 0.1), emit=0.4))
        g.ell((0.47, sy * 0.17, 1.52), (0.035, 0.04, 0.05), mat('button', (0.01, 0.01, 0.01), rough=0.25, sheen=0.0), seg=8, rings=6)
        g.ell((0.25, sy * 0.55, 0.80), (0.14, 0.14, 0.30), moss)
    g.ell((0.50, 0, 1.36), (0.13, 0.11, 0.12), mat('troll nose', (0.35, 0.42, 0.15)))
    for i in range(10):
        a = i * 0.628
        g.ell((0.45 * math.cos(a), 0.50 * math.sin(a), 0.12), (0.12, 0.12, 0.16), moss, seg=8, rings=6)
    return g.obj('troll costume')


# ---------------------------------------------------------------------------------------- the world
def smooth(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3.0 - 2.0 * x)


class World:
    """The loop of path, the land it lies on, and the friends' place on it at each moment."""

    def __init__(self, total, stop, slow_from):
        # The friends' speed: a short start, a stop at the bridge, and a slowing to the door.
        ts = np.arange(0.0, total + 0.02, 0.01)
        v = np.full_like(ts, SPEED)
        v *= np.clip(ts / 1.5, 0.0, 1.0)
        if stop:
            v *= 1.0 - np.clip((ts - (stop[0] - 4.0)) / 4.0, 0.0, 1.0) * np.clip((stop[1] + 3.0 - ts) / 3.0, 0.0, 1.0)
        v *= np.clip((slow_from + 13.0 - ts) / 13.0, 0.0, 1.0)
        self.arrive = slow_from + 13.0                    # when the friends reach the end of the path
        self.ts, self.dist = ts, np.concatenate(([0.0], np.cumsum(v[:-1]) * 0.01))
        self.L = float(self.dist[-1])
        th = np.linspace(0.0, 2 * math.pi, 6001)
        r = 1.0 + 0.16 * np.sin(3 * th + 1.0) + 0.07 * np.sin(5 * th + 0.4)
        x, y = r * np.cos(th), r * np.sin(th)
        seg = np.hypot(np.diff(x), np.diff(y))
        k = self.L / seg.sum()
        self.px, self.py = x * k, y * k
        self.ps = np.concatenate(([0.0], np.cumsum(seg) * k))
        self.bridge = None
        if stop:
            sb = self.s(stop[0]) + 11.0                    # the middle of the bridge
            self.bridge = dict(s=sb, B=Vector(self.xy(sb)), t=Vector(self.tangent(sb)), n=Vector(self.normal(sb)))
            self.bridge['z'] = self.base(*self.bridge['B']) + 0.3

    def s(self, t):
        return float(np.interp(t, self.ts, self.dist))

    def speed(self, t):
        return (self.s(t + 0.05) - self.s(t - 0.05)) / 0.1

    def xy(self, s):
        s = s % self.L
        return float(np.interp(s, self.ps, self.px)), float(np.interp(s, self.ps, self.py))

    def tangent(self, s):
        (x0, y0), (x1, y1) = self.xy(s - 0.3), self.xy(s + 0.3)
        d = math.hypot(x1 - x0, y1 - y0) or 1.0
        return (x1 - x0) / d, (y1 - y0) / d

    def normal(self, s):                                   # to the left: the inside of the loop
        tx, ty = self.tangent(s)
        return -ty, tx

    @staticmethod
    def base(x, y):
        return 1.2 * math.sin(x / 23.0 + 0.5) * math.cos(y / 19.0) + 0.7 * math.sin((x + y) / 13.0)

    def land(self, x, y):
        """The ground without the bridge deck."""
        h = self.base(x, y)
        b = self.bridge
        if b:
            p = Vector((x, y)) - b['B']
            flat = smooth((p.length - 10.0) / 14.0)        # level ground about the bridge
            h = b['z'] - 0.3 + (h - (b['z'] - 0.3)) * flat
            u = p.dot(b['n'])
            if -70.0 < u < 45.0:
                h -= 1.0 * math.exp(-(p.dot(b['t']) / 3.0) ** 2) * smooth((u + 70.0) / 8.0) * smooth((45.0 - u) / 8.0)
        return h

    def ground(self, x, y):
        b = self.bridge
        if b:
            p = Vector((x, y)) - b['B']
            if abs(p.dot(b['t'])) <= 8.0 and abs(p.dot(b['n']) - 2.0) <= 9.0:
                return b['z']
        return self.land(x, y)

    def at(self, s, lat=0.0):
        x, y = self.xy(s)
        nx, ny = self.normal(s)
        x, y = x + lat * nx, y + lat * ny
        return Vector((x, y, self.ground(x, y)))

    def clear(self, s):
        """Where an animal at s goes into the trees: straight in, but to one side of the stream and of the
        house (and across in one step at the middle of either)."""
        for mid, half in ((self.bridge['s'] if self.bridge else None, 7.0), (0.0, 8.5)):
            if mid is not None:
                d = (s - mid + self.L / 2) % self.L - self.L / 2
                if abs(d) < half:
                    return s - d + half * max(-1.0, min(1.0, d))     # on the same lap as s
        return s

    def footing(self, x, y):
        """What an animal stands on: the ground or the deck, and never under the water."""
        z = self.ground(x, y)
        return max(z, self.bridge['z'] - 0.92) if self.bridge else z

    # the same for many points at once (arrays), without the bridge's deck: for the scenery
    def xy_v(self, s):
        s = np.mod(s, self.L)
        return np.interp(s, self.ps, self.px), np.interp(s, self.ps, self.py)

    def frame_v(self, s):
        """The point of the path at s, and the unit normal there (to the left)."""
        x, y = self.xy_v(s)
        (x0, y0), (x1, y1) = self.xy_v(s - 0.3), self.xy_v(s + 0.3)
        d = np.maximum(np.hypot(x1 - x0, y1 - y0), 1e-9)
        return x, y, -(y1 - y0) / d, (x1 - x0) / d

    def stream_v(self, x, y):
        """Across the stream (along the path at the bridge) and along it, from the middle of the bridge."""
        b = self.bridge
        px, py = x - b['B'].x, y - b['B'].y
        return px * b['t'].x + py * b['t'].y, px * b['n'].x + py * b['n'].y

    def land_v(self, x, y):
        h = 1.2 * np.sin(x / 23.0 + 0.5) * np.cos(y / 19.0) + 0.7 * np.sin((x + y) / 13.0)
        b = self.bridge
        if b:
            a, u = self.stream_v(x, y)
            z0 = b['z'] - 0.3
            h = z0 + (h - z0) * smooth_v((np.hypot(a, u) - 10.0) / 14.0)
            h = h - np.where((u > -70.0) & (u < 45.0), np.exp(-(a / 3.0) ** 2) * smooth_v((u + 70.0) / 8.0) * smooth_v((45.0 - u) / 8.0), 0.0)
        return h

    def at_v(self, s, lat):
        x, y, nx, ny = self.frame_v(s)
        x, y = x + lat * nx, y + lat * ny
        return x, y, self.land_v(x, y)

    def side_v(self, x, y):
        lat, s = np.empty(len(x)), np.empty(len(x))
        px, py, ps = self.px[::10], self.py[::10], self.ps[::10]
        for a in range(0, len(x), 4000):
            xx, yy = x[a:a + 4000], y[a:a + 4000]
            ss = ps[np.argmin((px[None, :] - xx[:, None]) ** 2 + (py[None, :] - yy[:, None]) ** 2, axis=1)]
            cx, cy, nx, ny = self.frame_v(ss)
            lat[a:a + 4000], s[a:a + 4000] = (xx - cx) * nx + (yy - cy) * ny, ss
        return lat, s

    def side(self, x, y):
        """How far to the left of the path a point is (nearest point of the path)."""
        i = int(np.argmin((self.px[::10] - x) ** 2 + (self.py[::10] - y) ** 2)) * 10
        s = self.ps[i]
        px, py = self.xy(s)
        nx, ny = self.normal(s)
        return (x - px) * nx + (y - py) * ny, s


def smooth_v(q):
    q = np.clip(q, 0.0, 1.0)
    return q * q * (3.0 - 2.0 * q)


def mat_water():
    """The stream: glossy, with ripples that Scenery moves along it (the node 'flow')."""
    m = mat('water', (0.10, 0.36, 0.72), rough=0.08, sheen=0.0)
    nt = m.node_tree
    tc, mp, nz, bump = (nt.nodes.new(k) for k in ('ShaderNodeTexCoord', 'ShaderNodeMapping', 'ShaderNodeTexNoise', 'ShaderNodeBump'))
    mp.name = 'flow'
    nz.inputs['Scale'].default_value = 1.4
    bump.inputs['Strength'].default_value = 0.4
    nt.links.new(tc.outputs['Object'], mp.inputs['Vector'])
    nt.links.new(mp.outputs['Vector'], nz.inputs['Vector'])
    nt.links.new(nz.outputs[0], bump.inputs['Height'])
    nt.links.new(bump.outputs['Normal'], nt.nodes.get('Principled BSDF').inputs['Normal'])
    return m


def tuft_shape(rng, blades=5):
    """A tuft of grass a unit high and about a unit across: each blade a bent strip. Returns the shape and its shading (dark at the root)."""
    v, loops, counts, shade = [], [], [], []
    for k in range(blades):
        a = 2 * math.pi * k / blades + rng.uniform(-0.4, 0.4)
        d, p = np.array([math.cos(a), math.sin(a), 0.0]), np.array([-math.sin(a), math.cos(a), 0.0])
        out, h = rng.uniform(0.25, 0.5), rng.uniform(0.7, 1.0)
        n = len(v)
        v += [d * 0.10 - p * 0.09, d * 0.10 + p * 0.09, d * (0.10 + out * 0.4) + p * 0.06 + (0, 0, h * 0.6), d * (0.10 + out * 0.4) - p * 0.06 + (0, 0, h * 0.6),
              d * (0.10 + out) + (0, 0, h)]
        loops += [n, n + 1, n + 2, n + 3, n + 3, n + 2, n + 4]
        counts += [4, 3]
        shade += [0.62, 0.62, 0.95, 0.95, 1.2]
    return (np.array(v), np.array(loops), np.array(counts)), np.array(shade)


def flower_shape(kind):
    """A flower a unit high: stem (colour 0), petals (1), middle (2)."""
    v = [(-0.03, 0, 0), (0.03, 0, 0), (0.03, 0, 1), (-0.03, 0, 1), (0, -0.03, 0), (0, 0.03, 0), (0, 0.03, 1), (0, -0.03, 1)]
    stem = (np.array(v, float), np.array([0, 1, 2, 3, 4, 5, 6, 7]), np.array([4, 4]))
    ico = Scatter.shape('ico', 1)
    if kind == 'tulip':
        return Scatter.compose((stem, 1.0, (0, 0, 0), 0), (ico, (0.17, 0.17, 0.26), (0, 0, 1.15), 1))
    pv, pl = [], []
    for k in range(6):
        a = math.pi * k / 3
        d, p = np.array([math.cos(a), math.sin(a), 0.0]), np.array([-math.sin(a), math.cos(a), 0.0])
        pl += [len(pv) + i for i in range(4)]
        pv += [d * 0.08 + (0, 0, 1.0), d * 0.26 - p * 0.10 + (0, 0, 1.05), d * 0.44 + (0, 0, 1.02), d * 0.26 + p * 0.10 + (0, 0, 1.05)]
    petals = (np.array(pv), np.array(pl), np.full(6, 4))
    return Scatter.compose((stem, 1.0, (0, 0, 0), 0), (petals, 1.0, (0, 0, 0), 1), (ico, (0.11, 0.11, 0.07), (0, 0, 1.05), 2))


def build_world(w, rng, scenery=True):
    """The land, the path, the stream and its bridge, the trees and all that grows, home, the sky and the
    sun.  Returns where home and its door are, and (unless scenery is False: --check) the Scenery, which is
    what of all this changes with time."""
    scene = bpy.context.scene
    b = w.bridge
    home = w.at(0.0, 13.0)
    hz = w.land(home.x, home.y)
    n0, t0 = Vector((*w.normal(0.0), 0.0)), Vector((*w.tangent(0.0), 0.0))
    front = Vector((home.x, home.y, hz)) - n0 * 3.02
    if not scenery:
        return home, front, None
    sc = Scenery(w)
    half = 1.9 * w.L / (2 * math.pi)
    U = rng.uniform
    ico1, ico2 = Scatter.shape('ico', 1), Scatter.shape('ico', 2)
    puffy = 0.78 + 0.17 * (ico2[0][:, 2] + 1.0)           # a crown's shading: lighter on top
    pond = b['B'] + b['n'] * 42.0 if b else Vector((1e6, 1e6))
    water_z = b['z'] - 0.3 - 0.62 if b else 0.0

    def about(x, y):
        """Of each point: how far left of the path, how far along it, across and along the stream, from the pond, from home, from the bridge."""
        lat, s = w.side_v(x, y)
        a, u = w.stream_v(x, y) if b else (np.full(len(x), 999.0), np.full(len(x), 999.0))
        return lat, s, a, u, np.hypot(x - pond.x, y - pond.y), np.hypot(x - home.x, y - home.y), np.hypot(a, u)

    wet = lambda a, u, dp, m=0.0: ((np.abs(a) < 3.0 + m) & (u > -69.0) & (u < 47.0)) | (dp < 7.3 + m)
    deck = lambda a, u, m=0.0: (np.abs(a) < 8.0 + m) & (np.abs(u - 2.0) < 9.0 + m)
    indoors = lambda x, y, m=0.6: ((np.abs((x - home.x) * t0.x + (y - home.y) * t0.y) < 4.0 + m)
                                   & (np.abs((x - home.x) * n0.x + (y - home.y) * n0.y) < 3.0 + m))
    patch = lambda x, y: np.clip(0.5 + 0.5 * np.sin(x / 7.3 + 1.0) * np.sin(y / 9.1 + 2.0) + 0.18 * np.sin(x / 2.3) * np.sin(y / 2.9 + 1.0), 0.0, 1.2)
    wood = lambda frac: smooth_v((frac - 0.34) / 0.05) * smooth_v((0.74 - frac) / 0.05)     # 1 along the forest part of the walk
    plush = mat_vcol('felt', rough=0.95, sheen=0.35)

    # ---- the ground: a grid, coloured vertex by vertex
    n = 300
    xs = np.linspace(-half * 1.6, half * 1.6, n)
    gx, gy = (q.ravel() for q in np.meshgrid(xs, xs))
    lat, s, a, u, dp, dh, db = about(gx, gy)
    under = wood(s / w.L) * np.maximum(smooth_v((lat - 6.5) / 3.0), smooth_v((-12.0 - lat) / 4.0))     # under the trees
    col = np.array([0.20, 0.47, 0.10]) + patch(gx, gy)[:, None] * np.array([0.12, 0.12, 0.05])
    col += (np.array([0.08, 0.24, 0.10]) - col) * (0.8 * under)[:, None]
    col *= (1.0 - 0.25 * smooth_v((46.0 - db) / 20.0))[:, None]                                # darker about the bridge
    col += (np.array([0.30, 0.26, 0.18]) - col) * (np.exp(-(a / 2.6) ** 2) * ((u > -69.0) & (u < 46.0)))[:, None]     # the stream's bed
    col += (np.array([0.50, 0.46, 0.22]) - col) * (0.55 * smooth_v((3.2 - np.abs(lat)) / 1.4))[:, None]            # worn, beside the path
    g = Scatter()
    i, j = (q.ravel() for q in np.meshgrid(np.arange(n - 1), np.arange(n - 1)))
    g.raw(np.stack((gx, gy, w.land_v(gx, gy)), 1), np.stack((j * n + i, j * n + i + 1, (j + 1) * n + i + 1, (j + 1) * n + i), 1).ravel(), np.full(len(i), 4), col)
    g.obj('ground', mat_vcol('ground', rough=0.95, sheen=0.2))
    g = Mesh()
    g.cyl((0, 0, -3.4), (0, 0, -3.0), 460.0, mat('far land', (0.24, 0.50, 0.13), sheen=0.2), seg=48)
    g.obj('far land')

    # ---- the path: a ribbon just over the ground (not over the bridge), and pebbles along its edges
    ss = np.arange(0.0, w.L + 0.5, 0.75)
    wide = 1.6 + 0.12 * np.sin(ss * 1.3)
    left, right = np.stack(w.at_v(ss, wide), 1), np.stack(w.at_v(ss, -wide), 1)
    k = np.arange(len(ss) - 1)
    if b:
        k = k[np.abs((ss[k] + 0.375 - b['s'] + w.L / 2) % w.L - w.L / 2) > 8.3]
    m = len(ss)
    g = Scatter()
    tone = (0.92 + 0.10 * np.sin(ss * 0.9))[:, None] * np.array([0.72, 0.58, 0.38])
    g.raw(np.concatenate((left, right)) + (0, 0, 0.06), np.stack((k, k + m, k + m + 1, k + 1), 1).ravel(), np.full(len(k), 4), np.concatenate((tone, tone)))
    g.obj('path', mat_vcol('path', rough=0.95, sheen=0.15))
    g = Scatter()
    N = 1700
    s = U(0.0, w.L, N)
    x, y, z = w.at_v(s, rng.choice([-1.0, 1.0], N) * (1.72 + U(0.0, 0.45, N)))
    ok = np.abs((s - b['s'] + w.L / 2) % w.L - w.L / 2) > 8.4 if b else np.ones(N, bool)
    r = U(0.09, 0.22, N)
    g.add(ico1, np.stack((x, y, z + 0.03), 1)[ok], np.stack((r, r * U(0.7, 1.0, N), U(0.05, 0.09, N)), 1)[ok], rotz=U(0, 6.28, N)[ok],
          col=(U(0.72, 1.08, N)[:, None] * np.array([0.64, 0.61, 0.56]))[ok])

    # ---- the stream, its pond and what is in and beside them; the bridge
    if b:
        e = Mesh()
        water = mat_water()
        sc.flow = water.node_tree.nodes['flow']
        us = np.arange(-66.0, 42.0, 1.5)
        edge = []
        for q in (b['B'] + b['n'] * v for v in us):
            edge.append((e.bm.verts.new((q.x + b['t'].x * 2.6, q.y + b['t'].y * 2.6, water_z)), e.bm.verts.new((q.x - b['t'].x * 2.6, q.y - b['t'].y * 2.6, water_z))))
        for p0, p1 in zip(edge[:-1], edge[1:]):
            e.bm.faces.new((p0[0], p0[1], p1[1], p1[0]))
        e._done(None, water)
        e.cyl((pond.x, pond.y, water_z - 0.13), (pond.x, pond.y, water_z), 7.0, water, seg=40)
        e.obj('stream').visible_shadow = False
        to_xy = lambda a, u: (b['B'].x + b['t'].x * a + b['n'].x * u, b['B'].y + b['t'].y * a + b['n'].y * u)
        N = 70                                            # stones in the water
        a, u = U(-2.2, 2.2, N), U(-64.0, 40.0, N)
        x, y = to_xy(a, u)
        r = U(0.2, 0.5, N)
        g.add(ico1, np.stack((x, y, np.full(N, water_z)), 1)[~deck(a, u, 0.5)], np.stack((r, r * 0.8, r * 0.5), 1)[~deck(a, u, 0.5)], rotz=U(0, 6.28, N)[~deck(a, u, 0.5)],
              col=(U(0.6, 1.0, N)[:, None] * np.array([0.5, 0.5, 0.52]))[~deck(a, u, 0.5)])
        N = 16                                            # lily pads on the pond, some in flower
        ang, rad = U(0, 6.28, N), 6.0 * np.sqrt(U(0.02, 1.0, N))
        pads = np.stack((pond.x + rad * np.cos(ang), pond.y + rad * np.sin(ang), np.full(N, water_z + 0.02)), 1)
        r = U(0.45, 0.8, N)
        g.add(Scatter.shape('cone', 10, 1.0), pads, np.stack((r, r, np.full(N, 0.03)), 1), col=U(0.8, 1.1, N)[:, None] * np.array([0.10, 0.42, 0.14]))
        g.add(ico1, pads[::3] + (0, 0, 0.12), 0.2, col=(1.0, 0.55, 0.75))
        N = 320                                           # reeds along the banks
        a, u = rng.choice([-1.0, 1.0], N) * U(2.5, 3.3, N), U(-64.0, 44.0, N)
        ok = ~deck(a, u, 1.0)
        x, y = to_xy(a[ok], u[ok])
        z, h = w.land_v(x, y), U(0.9, 1.6, ok.sum())
        lean = U(-0.15, 0.15, (ok.sum(), 2))
        foot, top = np.stack((x, y, z - 0.1), 1), np.stack((x + lean[:, 0], y + lean[:, 1], z + h), 1)
        g.tubes(foot, top, 0.03, 0.02, (0.25, 0.48, 0.14), seg=4)
        g.tubes(foot + (top - foot) * 0.72, foot + (top - foot) * 0.95, 0.07, 0.07, (0.36, 0.20, 0.08), seg=6)
        e = Mesh()                                        # the bridge: planks across the way, a rail down each side
        planks = [mat('plank a', (0.47, 0.30, 0.15), rough=0.75, sheen=0.1), mat('plank b', (0.40, 0.25, 0.12), rough=0.75, sheen=0.1)]
        rail = mat('rail', (0.30, 0.17, 0.08), rough=0.7, sheen=0.1)
        ang = math.degrees(math.atan2(b['t'].y, b['t'].x))
        c = b['B'] + b['n'] * 2.0
        for k in range(32):
            q = c + b['t'] * (-7.75 + 0.5 * k)
            e.box((q.x, q.y, b['z'] - 0.06), (0.47, 18.0, 0.12), planks[(k * 7) % 3 % 2], rot=rot_z(ang))
        e.box((c.x, c.y, b['z'] - 0.24), (15.8, 17.8, 0.24), rail, rot=rot_z(ang))
        for sy in (-8.8, 8.8):
            for dx in np.linspace(-7.6, 7.6, 7):
                q = c + b['t'] * dx + b['n'] * sy
                e.cyl((q.x, q.y, b['z'] - 0.3), (q.x, q.y, b['z'] + 1.12), 0.13, rail, seg=8)
                e.ell((q.x, q.y, b['z'] + 1.2), (0.17, 0.17, 0.14), rail, seg=10, rings=6)
            p0, p1 = c + b['t'] * -7.6 + b['n'] * sy, c + b['t'] * 7.6 + b['n'] * sy
            for hgt in (1.0, 0.55):
                e.cyl((p0.x, p0.y, b['z'] + hgt), (p1.x, p1.y, b['z'] + hgt), 0.08 if hgt > 0.8 else 0.05, rail, seg=8)
        e.obj('bridge')
    g.obj('stones', mat_vcol('stone', rough=0.9, sheen=0.05), smooth=False)

    # ---- trees: none near the path (and a wide clear strip outside it, where the camera goes)
    N = 4600
    tx, ty = U(-half * 0.97, half * 0.97, N), U(-half * 0.97, half * 0.97, N)
    lat, s, a, u, dp, dh, db = about(tx, ty)
    forest = (s / w.L > 0.36) & (s / w.L < 0.72)
    ok = ((lat <= -15.0) | (lat >= 7.5)) & (U(0, 1, N) < np.where(forest, 1.0, 0.35)) & (dh > 11.0) & ~wet(a, u, dp, 2.0) & ~deck(a, u, 1.8)
    tx, ty, forest, db = tx[ok], ty[ok], forest[ok], db[ok]
    if b:                                                 # and four big ones where the path comes to the bridge and leaves it
        gate = [w.at(b['s'] + ds, dl) for ds in (-11.0, 11.0) for dl in (8.4, 12.5)]
        tx, ty = np.concatenate((tx, [q.x for q in gate])), np.concatenate((ty, [q.y for q in gate]))
        forest, db = np.concatenate((forest, np.ones(4, bool))), np.concatenate((db, np.full(4, 12.0)))
    T = len(tx)
    tz, hgt, r = w.land_v(tx, ty), U(4.5, 8.5, T), U(0, 1, T)
    if b:
        hgt[-4:] = 8.8
    # 0 fir, 1 round, 2 birch, 3 poplar, 4 fruit, 5 bare (about the bridge: they come into leaf when the troll is found out)
    kind = np.where(forest, np.select([r < 0.45, r < 0.80, r < 0.92], [0, 1, 2], 3), np.select([r < 0.45, r < 0.65, r < 0.85], [1, 4, 2], 3))
    if sc.spooky:
        kind = np.where(db < 46.0, np.where(U(0, 1, T) < 0.78, 5, 0), kind)
        kind[-4:] = 5
    base = np.stack((tx, ty, tz), 1)
    up = lambda k: np.stack((np.zeros(len(k)), np.zeros(len(k)), k), 1)
    bark = U(0.8, 1.15, T)[:, None] * np.array([0.28, 0.16, 0.08])
    greens = np.array([(0.10, 0.36, 0.10), (0.16, 0.44, 0.09), (0.07, 0.29, 0.13), (0.22, 0.48, 0.12)])
    green = greens[rng.integers(0, 4, T)] * U(0.88, 1.12, (T, 1))
    g = Scatter()
    i = np.nonzero(kind == 0)[0]                          # firs: four skirts
    g.tubes(base[i] - (0, 0, 0.25), base[i] + up(0.3 * hgt[i]), 0.30, 0.20, bark[i], seg=8)
    cone = Scatter.shape('cone', 12, 0.03)
    for k in range(4):
        ch, rad = 0.36 * hgt[i], hgt[i] * (0.33 - 0.062 * k)
        g.add(cone, base[i] + up(hgt[i] * (0.20 + 0.19 * k) + 0.5 * ch), np.stack((rad, rad, ch), 1), rotz=U(0, 6.28, len(i)),
              col=(0.9 + 0.06 * k) * U(0.85, 1.1, (len(i), 1)) * np.array([0.05, 0.27, 0.14]), shade=0.78 + 0.4 * (cone[0][:, 2] + 0.5))

    def crown(i, h, at, big, small, tint, many=5):
        """A round crown: one big puff and smaller ones about it."""
        c = base[i] + up(at * h)
        g.add(ico2, c, np.stack((big * h, big * h, 0.9 * big * h), 1), col=tint, shade=puffy)
        turn = U(0, 6.28, len(i))
        for k in range(many):
            a = turn + 2 * math.pi * k / many
            g.add(ico2, c + np.stack((0.66 * big * h * np.cos(a), 0.66 * big * h * np.sin(a), U(-0.08, 0.10, len(i)) * h), 1), small * h * U(0.85, 1.15, len(i)),
                  col=tint * U(0.9, 1.1, (len(i), 1)), shade=puffy)
        return c
    i = np.nonzero(kind == 1)[0]
    g.tubes(base[i] - (0, 0, 0.25), base[i] + up(0.5 * hgt[i]), 0.38, 0.26, bark[i], seg=8)
    crown(i, hgt[i], 0.68, 0.30, 0.19, green[i])
    i = np.nonzero(kind == 2)[0]                          # birches: a thin pale trunk, a light top
    g.tubes(base[i] - (0, 0, 0.25), base[i] + up(0.8 * hgt[i]), 0.14, 0.08, U(0.9, 1.05, (len(i), 1)) * np.array([0.86, 0.85, 0.78]), seg=8)
    crown(i, hgt[i], 0.80, 0.15, 0.12, U(0.9, 1.1, (len(i), 1)) * np.array([0.46, 0.64, 0.16]), many=4)
    i = np.nonzero(kind == 3)[0]                          # poplars: tall and narrow
    g.tubes(base[i] - (0, 0, 0.25), base[i] + up(0.3 * hgt[i]), 0.22, 0.16, bark[i], seg=8)
    g.add(ico2, base[i] + up(0.62 * hgt[i]), np.stack((0.15 * hgt[i], 0.15 * hgt[i], 0.42 * hgt[i]), 1), col=U(0.9, 1.1, (len(i), 1)) * np.array([0.20, 0.46, 0.12]), shade=puffy)
    i = np.nonzero(kind == 4)[0]                          # fruit trees: small and round, with apples
    h = 0.62 * hgt[i]
    g.tubes(base[i] - (0, 0, 0.25), base[i] + up(0.5 * h), 0.24, 0.17, bark[i], seg=8)
    c = crown(i, h, 0.70, 0.32, 0.20, green[i])
    for k in range(12):
        d = rng.normal(size=(len(i), 3))
        d[:, 2] = np.abs(d[:, 2]) * 0.5 - 0.15
        d /= np.linalg.norm(d, axis=1)[:, None]
        g.add(ico1, c + d * (0.33 * h)[:, None] * np.array([1.0, 1.0, 0.9]), 0.15, col=np.where(U(0, 1, (len(i), 1)) < 0.7, np.array([0.85, 0.08, 0.06]), np.array([0.95, 0.55, 0.08])))
    # the bare ones: a crooked trunk, three or four arms with fingers; their leaves and blossom are buds (Scatter's shape key) until the day brightens
    leaves = [Scatter() for _ in range(5)]
    seg0, seg1, rad0, rad1 = [], [], [], []
    for i in np.nonzero(kind == 5)[0]:
        k = hgt[i] / 6.5
        pts, lean = [base[i] - (0, 0, 0.3)], U(-0.35, 0.35, 2) * k
        for _ in range(4):
            pts.append(pts[-1] + (lean[0] + U(-0.4, 0.4) * k, lean[1] + U(-0.4, 0.4) * k, hgt[i] * 0.2))
        rr = np.linspace(0.44, 0.17, 5) * k
        seg0 += pts[:-1]
        seg1 += pts[1:]
        rad0 += list(rr[:-1])
        rad1 += list(rr[1:])
        tips, sizes = [pts[-1] + (0, 0, 0.2)], [U(1.5, 2.0) * k]
        for _ in range(int(rng.integers(3, 5))):
            az, q = U(0, 6.28), pts[int(rng.integers(2, 4))]
            for bend, rise, ln, r0, r1 in ((0.0, 0.45, U(1.1, 1.7), 0.15, 0.11), (U(-0.7, 0.7), 1.3, U(0.8, 1.2), 0.11, 0.07), (U(-1.0, 1.0), 0.6, U(0.6, 1.0), 0.07, 0.04)):
                az += bend
                d = np.array([math.cos(az), math.sin(az), rise])
                q1 = q + d / np.linalg.norm(d) * ln * k
                seg0.append(q)
                seg1.append(q1)
                rad0.append(r0 * k)
                rad1.append(r1 * k)
                q = q1
            for _ in range(2):                            # fingers
                d = np.array([math.cos(az + U(-1.2, 1.2)), math.sin(az + U(-1.2, 1.2)), U(0.2, 1.0)])
                seg0.append(q)
                seg1.append(q + d / np.linalg.norm(d) * U(0.5, 0.8) * k)
                rad0.append(0.04 * k)
                rad1.append(0.015 * k)
            tips.append(q)
            sizes.append(U(1.0, 1.5) * k)
        lf = leaves[min(4, int(db[i] / 9.5))]             # the nearer the bridge, the sooner in leaf
        tips, sizes = np.array(tips), np.array(sizes)
        fresh = U(0.9, 1.1, (len(tips), 1)) * np.array([0.30, 0.62, 0.14])
        lf.add(ico2, tips + up(0.35 * sizes), np.stack((sizes, sizes, 0.85 * sizes), 1), col=fresh, shade=puffy, grow=tips)
        for _ in range(14):                               # blossom
            d = rng.normal(size=(len(tips), 3))
            d[:, 2] = np.abs(d[:, 2]) * 0.8
            d /= np.linalg.norm(d, axis=1)[:, None]
            lf.add(ico1, tips + up(0.35 * sizes) + d * sizes[:, None] * np.array([1.0, 1.0, 0.85]), U(0.10, 0.17, len(tips)),
                   col=np.where(U(0, 1, (len(tips), 1)) < 0.7, np.array([1.0, 0.50, 0.70]), np.array([1.0, 0.86, 0.90])), grow=tips)
    if seg0:
        e = Scatter()
        e.tubes(np.array(seg0), np.array(seg1), np.array(rad0), np.array(rad1), (0.105, 0.085, 0.09), seg=7)
        e.obj('bare trees', mat_vcol('bark', rough=0.9, sheen=0.1))
        for k, lf in enumerate(leaves):
            if lf.n:
                sc.buds.append((lf.obj(f'new leaves {k}', plush).data.shape_keys.key_blocks['bud'], 0.5 + 0.55 * k))
    g.obj('trees', plush)
    print(f'[plush] path {w.L:.0f} units round, {T} trees ({int((kind == 5).sum())} of them bare, about the bridge)')

    # ---- bushes along the edge of the trees, toadstools, rocks
    g, e = Scatter(), Scatter()
    N = 800
    s, inner = U(0.0, w.L, N), U(0, 1, N) < 0.6
    lat = np.where(inner, U(7.6, 11.0, N), U(-15.0, -4.5, N))
    x, y, z = w.at_v(s, lat)
    _, _, a, u, dp, dh, db = about(x, y)
    ok = ~wet(a, u, dp, 1.2) & ~deck(a, u, 1.5) & (dh > 9.0) & (db > 30.0) & (U(0, 1, N) < np.where(wood(s / w.L) > 0.5, 0.9, 0.45))
    x, y, z, inner = x[ok], y[ok], z[ok], inner[ok]
    N = len(x)
    r = np.where(inner, U(0.5, 0.85, N), U(0.4, 0.62, N))
    tint = greens[rng.integers(0, 4, N)] * U(0.75, 1.0, (N, 1))
    for k in range(3):
        a = U(0, 6.28, N)
        rk = r * (1.0 if k == 0 else U(0.6, 0.8, N))
        off = 0.0 if k == 0 else 0.8
        g.add(ico2, np.stack((x + off * r * np.cos(a), y + off * r * np.sin(a), z + 0.6 * rk), 1), np.stack((rk, rk, 0.78 * rk), 1), col=tint * U(0.9, 1.1, (N, 1)), shade=puffy)
    berry = np.nonzero(U(0, 1, N) < 0.3)[0]
    for k in range(7):
        d = rng.normal(size=(len(berry), 3))
        d[:, 2] = np.abs(d[:, 2])
        d /= np.linalg.norm(d, axis=1)[:, None]
        g.add(ico1, np.stack((x, y, z + 0.6 * r), 1)[berry] + d * (r[berry] * 0.95)[:, None] * np.array([1.0, 1.0, 0.78]), 0.075,
              col=np.where((berry % 2 == 0)[:, None], np.array([0.80, 0.06, 0.10]), np.array([0.25, 0.12, 0.55])))
    toadstool, tpart = Scatter.compose((Scatter.shape('cone', 8, 0.8), (0.16, 0.16, 0.5), (0, 0, 0.25), 0), (ico2, (0.5, 0.5, 0.28), (0, 0, 0.56), 1),
                                       *((ico1, 0.075, q, 0) for q in ((0, 0, 0.83), (0.27, 0, 0.74), (-0.27, 0, 0.74), (0, 0.27, 0.74), (0, -0.27, 0.74))))
    N = 420
    s = U(0.0, w.L, N)
    x, y, z = w.at_v(s, np.where(U(0, 1, N) < 0.6, U(7.6, 12.5, N), U(-9.0, -3.6, N)))
    _, _, a, u, dp, dh, _ = about(x, y)
    ok = ~wet(a, u, dp, 0.6) & ~deck(a, u, 0.8) & (dh > 8.0) & (U(0, 1, N) < np.where(wood(s / w.L) > 0.5, 1.0, 0.25))
    caps = np.where(U(0, 1, (ok.sum(), 1)) < 0.8, np.array([0.80, 0.07, 0.05]), np.array([0.90, 0.50, 0.10]))
    g.add(toadstool, np.stack((x, y, z), 1)[ok], U(0.35, 0.8, ok.sum()), rotz=U(0, 6.28, ok.sum()),
          col=np.stack((np.broadcast_to(np.array([0.94, 0.91, 0.83]), caps.shape), caps), 1), part=tpart)
    g.obj('bushes', plush)
    N = 150
    s = U(0.0, w.L, N)
    x, y, z = w.at_v(s, rng.choice([-1.0, 1.0], N) * U(3.8, 14.0, N))
    if b:
        a, u = rng.choice([-1.0, 1.0], 220) * U(3.1, 5.5, 220), U(-62.0, 42.0, 220)
        qx, qy = to_xy(a, u)
        x, y = np.concatenate((x, qx)), np.concatenate((y, qy))
        z = w.land_v(x, y)
    _, _, a, u, dp, dh, _ = about(x, y)
    ok = ~wet(a, u, dp, 0.2) & ~deck(a, u, 0.8) & (dh > 8.0)
    r = U(0.25, 0.7, ok.sum())
    e.add(ico1, np.stack((x, y, z + 0.05), 1)[ok], np.stack((r, r * U(0.7, 1.0, ok.sum()), r * U(0.4, 0.7, ok.sum())), 1), rotz=U(0, 6.28, ok.sum()),
          col=U(0.7, 1.1, (ok.sum(), 1)) * np.array([0.46, 0.46, 0.48]))
    e.obj('rocks', mat_vcol('rock', rough=0.95, sheen=0.05), smooth=False)

    # ---- grass in tufts, and flowers in the meadow
    g = Scatter()
    tufts = [tuft_shape(rng) for _ in range(4)]
    N = 64000
    s, lat = U(0.0, w.L, N), U(-16.0, 16.0, N)
    x, y, z = w.at_v(s, lat)
    _, _, a, u, dp, dh, db = about(x, y)
    shady = wood(s / w.L) * ((lat > 7.5) | (lat < -15.0))
    ok = (np.abs(lat) > 1.9) & ~wet(a, u, dp, 0.2) & ~deck(a, u, 0.15) & ~indoors(x, y, 0.2) & (U(0, 1, N) > 0.45 * shady)
    high = U(0.16, 0.30, N) * np.where((lat > 8.0) | (lat < -4.5), U(1.0, 1.9, N), 1.0)
    tint = (np.array([0.22, 0.52, 0.10]) + patch(x, y)[:, None] * np.array([0.16, 0.13, 0.04])) * U(0.85, 1.15, (N, 1))
    tint *= ((1.0 - 0.25 * shady) * (1.0 - 0.15 * smooth_v((46.0 - db) / 20.0)))[:, None]
    which = rng.integers(0, 4, N)
    for k, (shape, shade) in enumerate(tufts):
        i = ok & (which == k)
        g.add(shape, np.stack((x, y, z - 0.02), 1)[i], np.stack((U(0.24, 0.36, N), U(0.24, 0.36, N), high), 1)[i], rotz=U(0, 6.28, N)[i], col=tint[i], shade=shade)
    g.obj('grass', mat_vcol('grass', rough=0.9, sheen=0.3), smooth=False, shadow=False)
    petals = np.array([(1.0, 0.85, 0.10), (1.0, 0.30, 0.42), (0.96, 0.96, 1.0), (0.62, 0.32, 0.92), (1.0, 0.50, 0.10), (0.90, 0.10, 0.12)])
    daisy, tulip = flower_shape('daisy'), flower_shape('tulip')

    def flowers(g, x, y, tint, grow=False):
        lat, s, a, u, dp, dh, _ = about(x, y)
        ok = (np.abs(lat) > 2.1) & ~wet(a, u, dp, 0.3) & ~deck(a, u, 0.3) & ~indoors(x, y, 0.3)
        x, y, tint, lat = x[ok], y[ok], tint[ok], lat[ok]
        N = len(x)
        at = np.stack((x, y, w.land_v(x, y)), 1)
        k = U(0.24, 0.40, N) * np.where((lat > 8.0) | (lat < -4.5), 1.4, 1.0)
        cols = np.stack((np.broadcast_to(np.array([0.12, 0.42, 0.10]), (N, 3)), tint, np.broadcast_to(np.array([1.0, 0.80, 0.10]), (N, 3))), 1)
        tul = U(0, 1, N) < 0.3
        for (shape, part), i in ((daisy, ~tul), (tulip, tul)):
            g.add(shape, at[i], np.stack((k, k, k * U(0.8, 1.25, N)), 1)[i], rotz=U(0, 6.28, N)[i], col=cols[i], part=part, grow=at[i] if grow else None)
        return N
    g = Scatter()
    N = 330
    s, lat = U(0.0, w.L, N), rng.choice([-1.0, 1.0], N) * U(2.3, 14.0, N)
    ok = ((s / w.L > 0.04) & (s / w.L < 0.40)) | (s / w.L > 0.74)
    cx, cy, _ = w.at_v(s[ok], lat[ok])
    many = rng.integers(6, 17, len(cx))
    x, y = np.repeat(cx, many) + rng.normal(0.0, 0.8, many.sum()), np.repeat(cy, many) + rng.normal(0.0, 0.8, many.sum())
    count = flowers(g, x, y, np.repeat(petals[rng.integers(0, 6, len(cx))], many, axis=0))
    g.obj('flowers', mat_vcol('petal', rough=0.8, sheen=0.3), smooth=False, shadow=False)
    sc.meadow = np.stack((cx, cy, w.land_v(cx, cy)), 1)
    if sc.spooky:                                         # and about the bridge, flowers that come up when the day brightens
        g = Scatter()
        N = 700
        ang, rad = U(0, 6.28, N), U(9.0, 36.0, N)
        flowers(g, b['B'].x + rad * np.cos(ang), b['B'].y + rad * np.sin(ang), petals[rng.integers(0, 6, N)], grow=True)
        sc.buds.append((g.obj('spring flowers', mat_vcol('petal', rough=0.8, sheen=0.3), smooth=False, shadow=False).data.shape_keys.key_blocks['bud'], 1.2))
    print(f'[plush] {int(ok.sum())} clumps of flowers, {count} flowers')

    # ---- home
    g = Mesh()
    ang = math.degrees(math.atan2(t0.y, t0.x))
    wall, roof, door = mat('wall', (0.95, 0.88, 0.70)), mat('roof', (0.70, 0.12, 0.10)), mat('door', (0.35, 0.18, 0.08))
    trim, pane = mat('trim', (0.96, 0.96, 0.92)), mat('window', (0.55, 0.80, 0.95), rough=0.2, sheen=0.0)
    g.box((home.x, home.y, hz + 2.0), (8.0, 6.0, 4.4), wall, rot=rot_z(ang))
    g._done(bmesh.ops.create_cone(g.bm, cap_ends=True, segments=4, radius1=math.sqrt(0.5), radius2=0.03, depth=1.0,
                                  matrix=Matrix.Translation((home.x, home.y, hz + 5.6)) @ rot_z(ang) @ Matrix.Diagonal((9.6, 7.6, 3.0, 1.0)) @ rot_z(45)), roof, smooth=False)
    q = Vector((home.x, home.y, hz)) + t0 * 2.4 + n0 * 0.6
    g.box((q.x, q.y, hz + 6.2), (0.9, 0.9, 2.4), mat('brick', (0.62, 0.25, 0.18)), rot=rot_z(ang))
    g.box((q.x, q.y, hz + 7.45), (1.1, 1.1, 0.16), trim, rot=rot_z(ang))
    g.box(front + Vector((0, 0, 1.2)), (1.5, 0.12, 2.4), door, rot=rot_z(ang))
    g.box(front + Vector((0, 0, 1.25)) + n0 * 0.01, (1.8, 0.10, 2.65), trim, rot=rot_z(ang))
    g.ell(front + t0 * 0.5 - n0 * 0.1 + Vector((0, 0, 1.15)), (0.07, 0.07, 0.07), mat('brass', (0.85, 0.60, 0.18), rough=0.3, sheen=0.0, metallic=0.9), seg=8, rings=6)
    g.box(front - n0 * 0.5 + Vector((0, 0, 0.06)), (2.2, 1.0, 0.16), mat('stone', (0.62, 0.60, 0.56), rough=0.8, sheen=0.0), rot=rot_z(ang))
    box_m, bloom = mat('window box', (0.40, 0.22, 0.10)), [mat(f'bloom {k}', c) for k, c in enumerate(((1.0, 0.30, 0.42), (1.0, 0.85, 0.10), (0.96, 0.96, 1.0)))]
    for d in (-2.5, 2.5):
        q = front + t0 * d
        g.box(q + Vector((0, 0, 2.3)), (1.2, 0.12, 1.2), pane, rot=rot_z(ang))
        g.box(q + Vector((0, 0, 2.3)) + n0 * 0.01, (1.4, 0.10, 1.4), trim, rot=rot_z(ang))
        g.box(q + Vector((0, 0, 2.3)) - n0 * 0.03, (0.08, 0.12, 1.2), trim, rot=rot_z(ang))
        g.box(q + Vector((0, 0, 2.3)) - n0 * 0.03, (1.2, 0.12, 0.08), trim, rot=rot_z(ang))
        for side in (-1, 1):
            g.box(q + t0 * (side * 0.95) + Vector((0, 0, 2.3)) - n0 * 0.02, (0.45, 0.10, 1.4), mat('shutter', (0.16, 0.42, 0.30)), rot=rot_z(ang))
        g.box(q + Vector((0, 0, 1.5)) - n0 * 0.18, (1.5, 0.34, 0.26), box_m, rot=rot_z(ang))
        for k in range(6):
            g.ell(q + t0 * (-0.6 + 0.24 * k) - n0 * 0.18 + Vector((0, 0, 1.72)), (0.13, 0.13, 0.11), bloom[k % 3], seg=8, rings=6)
    g.obj('home')

    # ---- far hills and clouds (little of the sky is ever in the picture), the sky and the sun
    g = Scatter()
    N = 34
    ang, rad = np.arange(N) * 6.283 / N + U(-0.06, 0.06, N), U(150.0, 235.0, N)
    g.add(ico2, np.stack((rad * np.cos(ang), rad * np.sin(ang), np.full(N, -7.0)), 1), np.stack((U(45, 80, N), U(45, 80, N), U(16, 36, N)), 1),
          col=np.array([0.26, 0.50, 0.24]) + ((rad - 150.0) / 85.0)[:, None] * np.array([0.14, 0.10, 0.28]))
    g.obj('hills', mat_vcol('hill', rough=1.0, sheen=0.0), shadow=False)
    g = Scatter()
    N = 30
    ang, rad, high = U(0, 6.28, N), U(190.0, 420.0, N), U(40.0, 110.0, N)
    c = np.stack((rad * np.cos(ang), rad * np.sin(ang), high), 1)
    for k in range(5):
        big = U(16.0, 27.0, N) * (1.0 if k == 0 else U(0.55, 0.8, N))
        g.add(ico2, c + (0 if k == 0 else 1) * np.stack((U(-20, 20, N), U(-20, 20, N), U(-2, 4, N)), 1), np.stack((big, big, 0.42 * big), 1), col=(1.0, 1.0, 1.0),
              shade=0.84 + 0.08 * (ico2[0][:, 2] + 1.0))
    cloud = mat_vcol('cloud', rough=1.0, sheen=0.0, emit=0.55)
    sc.clouds, sc.cloud_glow = g.obj('clouds', cloud, shadow=False), cloud.node_tree.nodes.get('Principled BSDF').inputs['Emission Strength']
    world = bpy.data.worlds.new('sky')
    if world.node_tree is None:
        world.use_nodes = True
    nt = world.node_tree
    tc, sep, lift, day, dusk, mix, dim, amt = (nt.nodes.new(k) for k in ('ShaderNodeTexCoord', 'ShaderNodeSeparateXYZ', 'ShaderNodeMath', 'ShaderNodeValToRGB',
                                                                       'ShaderNodeValToRGB', 'ShaderNodeMix', 'ShaderNodeMath', 'ShaderNodeValue'))
    lift.operation, dim.operation, mix.data_type = 'MULTIPLY_ADD', 'MULTIPLY_ADD', 'RGBA'
    lift.inputs[1].default_value = lift.inputs[2].default_value = 0.5
    dim.inputs[1].default_value, dim.inputs[2].default_value = -0.62, 0.95      # the sky's light: 0.95 by day, a third of it in the gloom
    for ramp, lo, hi in ((day, (0.80, 0.88, 0.97), (0.25, 0.50, 0.98)), (dusk, (0.36, 0.33, 0.47), (0.10, 0.10, 0.22))):
        ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = 0.47, 0.8
        ramp.color_ramp.elements[0].color, ramp.color_ramp.elements[1].color = (*lo, 1.0), (*hi, 1.0)
    bg = nt.nodes.get('Background')
    nt.links.new(tc.outputs['Generated'], sep.inputs[0])
    nt.links.new(sep.outputs['Z'], lift.inputs[0])
    nt.links.new(lift.outputs[0], day.inputs[0])
    nt.links.new(lift.outputs[0], dusk.inputs[0])
    nt.links.new(amt.outputs[0], mix.inputs[0])
    nt.links.new(day.outputs['Color'], mix.inputs[6])
    nt.links.new(dusk.outputs['Color'], mix.inputs[7])
    nt.links.new(mix.outputs[2], bg.inputs['Color'])
    nt.links.new(amt.outputs[0], dim.inputs[0])
    nt.links.new(dim.outputs[0], bg.inputs['Strength'])
    scene.world, sc.sky = world, amt.outputs[0]
    sun = bpy.data.objects.new('sun', bpy.data.lights.new('sun', 'SUN'))
    sun.data.energy, sun.data.angle = 4.0, 0.035
    sun.rotation_euler = (math.radians(38), math.radians(12), math.radians(40))
    scene.collection.objects.link(sun)
    sc.sun = sun

    # ---- mist on the water, and the beams of the sun when it comes back
    if sc.spooky:
        g = Scatter()
        N = 190
        a, u = rng.normal(0.0, 4.0, N), U(-34.0, 40.0, N)
        x, y = to_xy(a, u)
        r = U(1.5, 3.4, N)
        g.add(ico2, np.stack((x, y, np.maximum(w.land_v(x, y), water_z) + U(0.75, 1.3, N)), 1), np.stack((r, r, U(0.4, 0.75, N)), 1), col=(1.0, 1.0, 1.0))
        veil = mat_veil('mist', (0.74, 0.79, 0.92), emit=0.4, soft=2.5)
        sc.mist, sc.mist_amount = g.obj('mist', veil, shadow=False), veil.node_tree.nodes['amount'].outputs[0]
        g = Scatter()
        to_sun = sun.rotation_euler.to_matrix() @ Vector((0.0, 0.0, 1.0))
        N = 11
        a, u = U(-16.0, 16.0, N), U(6.0, 26.0, N)
        x, y = to_xy(a, u)
        foot = np.stack((x, y, w.land_v(x, y) - 1.0), 1)
        g.tubes(foot + np.array(to_sun) * 46.0, foot, U(0.4, 0.8, N), U(1.2, 2.0, N), (1.0, 1.0, 1.0), seg=20, ends=False)
        veil = mat_veil('sunbeam', (1.0, 0.90, 0.55), emit=1.4, soft=3.0)
        sc.beams, sc.beam_amount = g.obj('sunbeams', veil, shadow=False), veil.node_tree.nodes['amount'].outputs[0]

    # ---- butterflies over the meadow flowers, and some that come to the bridge when the day brightens
    wing = [mat(f'wing {k}', c, sheen=0.2, emit=0.25) for k, c in enumerate(((1.0, 0.55, 0.10), (0.35, 0.60, 1.0), (1.0, 0.95, 0.40), (1.0, 0.45, 0.70), (0.95, 0.95, 1.0)))]
    spots = [(q, False) for q in sc.meadow[rng.permutation(len(sc.meadow))[:16]]]
    if sc.spooky:
        spots += [(np.array(w.at(b['s'] + ds, dl)), True) for ds, dl in zip(U(-12.0, 12.0, 9), U(-5.0, 9.0, 9))]
    for k, (q, late) in enumerate(spots):
        root = empty(f'butterfly {k}')
        wings = []
        for side in (1, -1):
            e = Mesh()
            vs = [e.bm.verts.new(p) for p in ((0.06, 0.0, 0.0), (0.10, side * 0.20, 0.0), (-0.02, side * 0.24, 0.0), (-0.10, side * 0.11, 0.0), (-0.06, 0.0, 0.0))]
            e.bm.faces.new(vs if side > 0 else vs[::-1])
            e._done(None, wing[k % 5], smooth=False)
            wings.append(e.obj(f'butterfly {k} wing {side}', root))
            wings[-1].visible_shadow = False
        sc.flutter.append(dict(root=root, wings=wings, home=q, late=late, ph=U(0, 6.28, 4), r=U(0.8, 2.2, 2), w=U(0.35, 0.8, 3)))
    return home, front, sc


class Scenery:
    """What of the world changes with time.  The stream runs and the butterflies fly throughout.  As the
    friends come to the bridge the day goes dark (gloom): the sun dims and cools, the sky turns to dusk,
    mist lies on the water.  When the troll is found out it lifts: the sun comes back (and a little
    brighter for a while, with beams through the trees), the mist clears, and the bare trees about the
    bridge come into leaf and blossom, the nearest first."""

    def __init__(self, w):
        self.w, self.buds, self.flutter, self.meadow = w, [], [], np.zeros((0, 3))
        self.flow = self.mist = self.beams = self.sun = self.sky = self.clouds = None
        self.dark = self.reveal = None                    # when the gloom begins; when it lifts
        self.spooky = w.bridge is not None

    def times(self, stop, reveal):
        if stop and reveal is not None:
            self.dark, self.reveal = stop[0] - 24.0, reveal

    def gloom(self, t):
        return 0.0 if self.reveal is None else smooth((t - self.dark) / 18.0) * (1.0 - smooth((t - self.reveal) / 3.5))

    def apply(self, t):
        g, r = self.gloom(t), self.reveal
        since = t - r if r is not None else 1e6
        flush = smooth(since / 2.5) * (1.0 - smooth((since - 3.0) / 8.0)) if r is not None else 0.0
        self.sun.data.energy = 4.0 - 2.9 * g + 1.4 * flush
        self.sun.data.color = tuple(a + (c - a) * g for a, c in zip((1.0, 0.96, 0.88), (0.55, 0.64, 1.0)))
        self.sky.default_value = g
        self.cloud_glow.default_value = 0.55 - 0.42 * g
        self.clouds.location = (0.6 * t, 0.25 * t, 0.0)
        if self.flow is not None:
            n = self.w.bridge['n']
            self.flow.inputs['Location'].default_value = (-n.x * 0.45 * t, -n.y * 0.45 * t, 0.12 * t)
        if self.mist is not None:
            self.mist_amount.default_value = 0.42 * g
            self.mist.location = (0.5 * math.sin(t * 0.21), 0.5 * math.cos(t * 0.17), 0.08 * math.sin(t * 0.5))
            self.beam_amount.default_value = 0.22 * smooth((since - 0.6) / 2.0) * (1.0 - smooth((since - 5.0) / 9.0)) if r is not None else 0.0
        for key, delay in self.buds:
            x = (since - delay) / 1.4
            c = 2.2                                       # out with a spring: a little too big, then back
            key.value = 1.0 if x <= 0.0 else 0.0 if x >= 1.0 else -((c + 1.0) * (x - 1.0) ** 3 + c * (x - 1.0) ** 2)
        for f in self.flutter:
            k = smooth((since - 2.0) / 3.0) if f['late'] else 1.0
            ph, rr, ww = f['ph'], f['r'], f['w']
            x, y = rr[0] * math.sin(ww[0] * t + ph[0]), rr[1] * math.sin(ww[1] * t + ph[1])
            dx, dy = rr[0] * ww[0] * math.cos(ww[0] * t + ph[0]), rr[1] * ww[1] * math.cos(ww[1] * t + ph[1])
            f['root'].location = (f['home'][0] + x, f['home'][1] + y, f['home'][2] + 0.75 + 0.3 * math.sin(ww[2] * 2.0 * t + ph[2]) + 0.06 * math.sin(t * 9.0 + ph[3]))
            f['root'].rotation_euler = (0.0, 0.0, math.atan2(dy, dx))
            f['root'].scale = (1.6 * k,) * 3
            flap = 0.15 + 1.05 * abs(math.sin(t * 13.0 + ph[3]))
            f['wings'][0].rotation_euler = (flap, 0.0, 0.0)
            f['wings'][1].rotation_euler = (-flap, 0.0, 0.0)


# ------------------------------------------------------------------------------------ the performance
class Player:
    """One animal: where it is, which way it faces and how it moves at time t."""

    def __init__(self, pan, info, w, order):
        self.pan, self.w = pan, w
        self.__dict__.update(info)
        self.parts = build_animal(self.animal, self.animal)
        self.prop, self.pose = build_prop(self.name, self.parts)
        self.lat, self.back = self.slot[0] * 1.25, self.slot[1] * 1.15
        self.ahead = 6.5 + 0.9 * ((order * 5) % 6)        # how far ahead of the friends it waits
        self.troll = pan == TROLL
        sp = ANIMALS[self.animal]
        self.radius = 0.46 * sp.get('size', 1.0) * sp.get('fat', 1.0) ** 0.7 + ROOM.get(self.name, 0.0)
        self.starts = np.array([a for a, _ in self.spells])
        self.track = None                                 # where it really goes: Walk.simulate()
        self.spot = (0.0, 0.0)                            # its own spot in the trees: along, and further in (Walk.places)
        self.stations = []
        for a, b in self.spells:
            still = w.speed(a) < 0.3                      # the friends are standing: gather about them
            self.stations.append(w.s(a) + (1.5 - 0.75 * self.back if still else self.ahead))
        self.reveal = None

    def room(self, t):
        """How much further back it keeps at the end, to leave the walk to the door clear for the friends."""
        return 2.8 * smooth((t - (self.w.arrive - 9.0)) / 7.0) if self.lat > -1.0 else 0.0

    def wings(self, s, x):
        """Between its place beside the path at s (x = 1) and the trees (x = 0)."""
        far = self.w.clear(s) + self.spot[0]
        return far + (s - far) * x, self.lat + (OFFSTAGE + self.spot[1]) * (1.0 - x)

    def place(self, t):
        """Where it means to be at t: (distance along the path, distance to its left).  Walk.simulate()
        then walks it there, round whoever and whatever is in the way."""
        w, sp, st = self.w, self.spells, self.stations
        k = int(np.searchsorted(self.starts, t, side='right')) - 1
        trail = lambda tt, kk: max(st[kk], w.s(tt) - self.back - self.room(tt))
        come = lambda kk: smooth((t - (sp[kk][0] - ENTER[0])) / (ENTER[0] - ENTER[1]))
        if self.troll and self.reveal is not None and len(sp) > 1 and t < sp[1][0]:
            gate = w.bridge['s'] - 7.6                    # on the path at the near end of the bridge
            if t < self.reveal:
                return gate, 0.0
            k = smooth((t - self.reveal) / (sp[1][0] - self.reveal))    # out of the costume and to his place
            return gate + (st[1] - gate) * k, self.lat * k
        if k < 0:                                         # before its first spell
            return self.wings(st[0], come(0))
        a, b = sp[k]
        last = k + 1 == len(sp) and self.w.ts[-1] - b < 12.0
        if t <= b + (0.0 if last else EXIT[0]):           # playing, and a moment more in its place
            return trail(t, k), self.lat
        e = trail(b + (0.0 if last else EXIT[0]), k)
        if k + 1 < len(sp):
            gap = sp[k + 1][0] - b
            if gap < DASH:                                # run ahead along the path
                return e + (st[k + 1] - e) * smooth((t - b) / gap), self.lat
            # into the trees, along through them as the friends walk on, and out again at its next place
            t0, t1 = b + EXIT[0], sp[k + 1][0] - ENTER[1]
            along = e + (st[k + 1] - e) * smooth((t - t0) / (t1 - t0))
            return self.wings(along, max(1.0 - smooth((t - t0) / (EXIT[1] - EXIT[0])), come(k + 1)))
        elif last:                                        # playing to the end: stay
            return e, self.lat
        return self.wings(e, 1.0 - smooth((t - (b + EXIT[0])) / (EXIT[1] - EXIT[0])))

    def until(self, t):
        """When the move it is making at t is over (t itself while it keeps its place): Walk.simulate()
        plans the whole of a move, round whoever is in the way, and not a step at a time."""
        sp = self.spells
        k = int(np.searchsorted(self.starts, t, side='right')) - 1
        if self.troll and self.reveal is not None and len(sp) > 1 and t < sp[1][0]:
            return t if t < self.reveal else sp[1][0]
        if k < 0:
            return max(t, sp[0][0] - ENTER[1]) if t >= sp[0][0] - ENTER[0] else t
        a, b = sp[k]
        last = k + 1 == len(sp) and self.w.ts[-1] - b < 12.0
        if last or t <= b + EXIT[0]:
            return t
        if k + 1 < len(sp):
            if sp[k + 1][0] - b < DASH:
                return sp[k + 1][0]
            if t >= sp[k + 1][0] - ENTER[0]:
                return max(t, sp[k + 1][0] - ENTER[1])
        return max(t, b + EXIT[1])

    def apply(self, t):
        w, P, tr = self.w, self.parts, self.track
        f = min(max(t * FPS, 0.0), len(tr['x']) - 1.001)
        k, u = int(f), f - int(f)
        at = lambda name: float(tr[name][k] * (1.0 - u) + tr[name][k + 1] * u)
        x, y = at('x'), at('y')
        pos = Vector((x, y, w.footing(x, y) + at('jump')))
        speed, travelled = at('speed'), at('dist')
        head = math.atan2(at('hy'), at('hx'))
        i = int(np.searchsorted(self.att, t, side='right')) - 1
        since = t - self.att[i] if i >= 0 else 99.0
        hit = math.exp(-since / 0.09) if since < 0.7 else 0.0
        sounding = i >= 0 and t < self.end[max(0, i - 3):i + 1].max()
        hop = 0.12 * abs(math.sin(math.pi * travelled / 0.8)) * min(1.0, speed / 0.6)
        sz = P['size']
        root = P['root']
        root.location = (pos.x, pos.y, pos.z + hop * sz)
        root.rotation_euler = (0.0, 0.10 * hit if self.style == 'wind' else 0.0, head)
        puff = 0.035 * (1.0 if sounding and self.style == 'wind' else 0.0) + 0.012 * math.sin(t * 2.2 + self.pan)
        root.scale = (sz * (1.0 + puff), sz * (1.0 + puff), sz * (1.0 - 0.07 * hit - 0.5 * puff))
        aL, aR, move = self.pose
        swing = 0.55 * math.sin(math.pi * travelled / 0.8) * min(1.0, speed / 0.6)
        dl = move * hit if i % 2 == 0 else 0.0
        dr = move * hit if i % 2 == 1 else 0.0
        if self.style == 'wind':
            dl = dr = move * (0.5 + 0.5 * math.sin(t * 9.0 + self.pan)) * (1.0 if sounding else 0.0)
        elif self.style == 'bow':
            dl, dr = 0.0, 0.0
        P['armL'].rotation_euler = (0.0, math.radians(aL + dl), 0.0)
        P['armR'].rotation_euler = (0.0, math.radians(aR + dr), 0.55 * hit * (1 if i % 2 else -1) if self.style == 'bow' else 0.0)
        if not ANIMALS[self.animal].get('one_leg'):
            P['legL'].rotation_euler = (0.0, swing, 0.0)
        P['legR'].rotation_euler = (0.0, -swing, 0.0)
        return pos, head


def route(p, goal, C, r, keep=None):
    """The next point to make for from p so as to reach goal round the circles (centres C, radii r):
    the shortest way along straight lines between p, goal and eight points round each circle.
    keep: the point it was making for; if the way to that is still open it holds to it (or an animal
    with two ways round of about a length changes its mind at every look).
    Returns the point, and False if there is no way through."""
    if len(C):
        # a circle that already holds p or the goal is shrunk to let the animal out or in
        r = np.minimum(r, np.minimum(np.hypot(C[:, 0] - p[0], C[:, 1] - p[1]), np.hypot(C[:, 0] - goal[0], C[:, 1] - goal[1])) - 0.02)
        C, r = C[r > 0.05], r[r > 0.05]
    if not len(C):
        return goal, True

    def blocked(A, B):                                    # does the line from A[i] to B[j] cross a circle?
        AB = B[None, :, :] - A[:, None, :]
        AC = C[None, None, :, :] - A[:, None, None, :]
        t = np.clip((AC * AB[:, :, None, :]).sum(-1) / np.maximum((AB ** 2).sum(-1), 1e-12)[..., None], 0.0, 1.0)
        near = AC - t[..., None] * AB[:, :, None, :]
        return ((near ** 2).sum(-1) < (r * r)[None, None, :] - 1e-9).any(-1)
    if not blocked(p[None], goal[None])[0, 0]:
        return goal, True
    if keep is not None:
        r, full = np.maximum(r - 0.15, 0.0), r
        still = not blocked(p[None], keep[None])[0, 0]
        r = full
        if still:
            return keep, True
    pts = (C[:, None, :] + RING[None] * (r[:, None, None] / math.cos(math.pi / 8) + 0.02)).reshape(-1, 2)
    pts = pts[~(np.hypot(pts[:, None, 0] - C[None, :, 0], pts[:, None, 1] - C[None, :, 1]) < r[None, :] - 1e-9).any(1)]
    N = np.concatenate((p[None], pts, goal[None]))
    W = np.hypot(N[:, None, 0] - N[None, :, 0], N[:, None, 1] - N[None, :, 1])
    W[blocked(N, N)] = np.inf
    n = len(N)
    dist, prev, done = np.full(n, np.inf), np.zeros(n, int), np.zeros(n, bool)
    dist[0] = 0.0
    for _ in range(n):
        u = int(np.argmin(np.where(done, np.inf, dist)))
        if not np.isfinite(dist[u]) or done[u] or u == n - 1:
            break
        done[u] = True
        nd = dist[u] + W[u]
        better = nd < dist
        dist[better], prev[better] = nd[better], u
    if not np.isfinite(dist[-1]):
        return goal, False
    u = n - 1
    while prev[u] != 0:
        u = prev[u]
    return N[u], True


RING = np.stack((np.cos(np.arange(8) * math.pi / 4 + math.pi / 8), np.sin(np.arange(8) * math.pi / 4 + math.pi / 8)), 1)


class Walk:
    def __init__(self, args, piece, music_end):
        self.piece, self.end = piece, music_end
        stop = None
        if TROLL in piece and args.stop != 'none':
            if args.stop:
                stop = [sum(float(x) * 60 ** i for i, x in enumerate(reversed(v.split(':')))) for v in args.stop.split()]
            else:                                         # from just after the troll's first spell starts to the start of his second
                sp = piece[TROLL]['spells']
                stop = [sp[0][0] + 2.0, (sp[1][0] if len(sp) > 1 else sp[0][1]) - 3.0]
        self.stop = stop
        slow = music_end - 23.0
        self.w = World(max(args.duration, music_end) + 1.0, stop, slow)
        rng = np.random.default_rng(args.seed)
        self.home, self.door, self.scenery = build_world(self.w, rng, scenery=not args.check)
        self.house = ((self.home.x, self.home.y), self.w.tangent(0.0), self.w.normal(0.0))
        self.players = [Player(pan, info, self.w, n) for n, (pan, info) in enumerate(piece.items())]
        self.troll = next((p for p in self.players if p.troll), None)
        self.costume = None
        if self.troll and stop:
            self.troll.reveal = stop[1] - 1.0
            self.costume = build_costume()
            if self.scenery:
                self.scenery.times(stop, self.troll.reveal)
        self.friends = [build_animal('Koala', 'Koala'), build_animal('Wombat', 'Wombat')]
        self.mommy = build_animal('Mommy', 'Mommy')
        m = Mesh()
        m.box((0, 0, 0.55), (1.6, 0.9, 0.08), mat('table', (0.55, 0.33, 0.15), rough=0.6, sheen=0.1))
        for dx, dy in ((-0.7, -0.35), (0.7, -0.35), (-0.7, 0.35), (0.7, 0.35)):
            m.cyl((dx, dy, 0.0), (dx, dy, 0.52), 0.04, mat('table', (0.55, 0.33, 0.15), rough=0.6, sheen=0.1), seg=6)
        for i, col in enumerate([(1.0, 0.5, 0.6), (1.0, 0.9, 0.3), (0.5, 0.8, 0.4), (0.9, 0.5, 0.2)]):
            m.cyl((-0.55 + 0.37 * i, 0, 0.59), (-0.55 + 0.37 * i, 0, 0.61), 0.15, mat('plate', (0.97, 0.97, 0.97), rough=0.3, sheen=0.0), seg=12)
            m.ell((-0.55 + 0.37 * i, 0, 0.68), (0.10, 0.10, 0.08), mat(f'snack {i}', col), seg=10, rings=6)
        self.table = m.obj('snacks')
        n0, t0 = Vector((*self.w.normal(0.0), 0.0)), Vector((*self.w.tangent(0.0), 0.0))
        mp = self.door - n0 * 1.3 + t0 * 1.6
        self.mommy_at = Vector((mp.x, mp.y, self.w.land(mp.x, mp.y)))
        tp = self.door - n0 * 2.2 - t0 * 1.8
        self.table.location = (tp.x, tp.y, self.w.land(tp.x, tp.y))
        self.table.rotation_euler = (0, 0, math.atan2(t0.y, t0.x))
        self.greet = [self.mommy_at - n0 * 1.15 + t0 * d for d in (-0.5, 0.5)]     # where the friends end, before Mommy
        gate, there = self.w.at(0.0), (self.greet[0] + self.greet[1]) / 2
        self.walkway = [gate.lerp(there, f) for f in (0.15, 0.36, 0.57, 0.78, 1.0)]     # the animals keep off it
        m = Mesh()
        for i in range(9):
            q = gate.lerp(there, 0.12 + 0.11 * i) + t0 * (0.22 if i % 2 else -0.22)
            m.cyl((q.x, q.y, self.w.land(q.x, q.y) - 0.02), (q.x, q.y, self.w.land(q.x, q.y) + 0.05), 0.42, mat('stone', (0.62, 0.60, 0.56), rough=0.8, sheen=0.0), seg=10)
        m.obj('stepping stones')
        self.places()
        kept = Path(args.tracks) if args.tracks else None
        mark = np.array([float(np.abs(np.array([self.w.at(*p.place(t))[:2] for p in self.players for t in np.arange(0.0, self.w.ts[-1], 7.0)])).sum())])
        if kept and kept.exists():                        # the walk as another process worked it out
            self.sim = dict(np.load(kept))
            if abs(float(self.sim['mark'][0]) - mark[0]) > 1e-3 * mark[0]:
                sys.exit(f'{kept} is the walk of another piece or another version of this program: delete it, or give another --tracks')
            print(f'[plush] the walk is read from {kept}')
            self.tracks()
        else:
            self.simulate()
            if kept:
                np.savez_compressed(kept, mark=mark, **self.sim)
                print(f'[plush] the walk is kept in {kept}')
        cam = bpy.data.objects.new('camera', bpy.data.cameras.new('camera'))
        cam.data.lens, cam.data.clip_end = 30.0, 600.0
        bpy.context.scene.collection.objects.link(cam)
        bpy.context.scene.camera = self.cam = cam
        print(f'[plush] {len(self.players)} players, {sum(len(p.spells) for p in self.players)} spells; music ends {music_end:.1f} s; '
              + (f'the friends stand at the bridge {stop[0]:.0f} to {stop[1]:.0f} s' if stop else 'no stop'))

    def places(self):
        """Settle where each animal waits, so that none is given a place another has.  In the trees each waits
        straight in from its place beside the path, the deeper the further its lane is from the outside of
        the loop: animals that come out together then come side by side or in file, and their ways do not
        cross.  Beside the path, a place already taken (by one standing there at the same time) is moved
        along the path to the nearest that is free."""
        w, P = self.w, self.players
        for rank, p in enumerate(sorted(P, key=lambda p: p.lat)):
            p.spot = (0.0, 15.0 + 1.0 * rank - p.lat - OFFSTAGE)      # 15 to 30 in from the path: the loop is 28 across at its narrowest
        taken = []                                        # (whose, its radius, x, y, from, to)
        if self.troll and self.troll.reveal is not None:
            g = w.at(w.bridge['s'] - 7.6)
            taken.append((self.troll, self.troll.radius, g.x, g.y, 0.0, self.troll.spells[min(1, len(self.troll.spells) - 1)][0]))
        for q, r in zip([self.mommy_at, self.table.location] + self.walkway, [0.6, 1.0] + [1.55] * (len(self.walkway) - 1) + [2.1]):
            taken.append((None, r, q[0], q[1], w.arrive - 30.0 if r > 1.0 else 0.0, 1e9))      # Mommy, the table, the walk to the door
        moved = 0
        for a, k, p in sorted((a, k, p) for p in P for k, (a, b) in enumerate(p.spells)):
            b = p.spells[k][1]
            if p.troll and p.reveal is not None and k == 0:
                continue
            last = k + 1 == len(p.spells) and w.ts[-1] - b < 12.0
            for d in [x * s for x in np.arange(0.0, 9.0, 0.7) for s in ((1, -1) if x else (1,))]:
                st = p.stations[k] + d
                leave = float(np.interp(st + p.back + p.room(a + 8.0), w.dist, w.ts))      # when the friends are far enough past for it to fall in
                t0, t1 = a - ENTER[1] - 0.5, (1e9 if last and leave >= b else min(leave, b + EXIT[0]))
                q = w.at(st, p.lat)
                if all(o is p or t1 < f or t0 > u or math.hypot(q.x - x, q.y - y) > p.radius + r + CLEAR for o, r, x, y, f, u in taken):
                    break
            else:
                d, st = 0.0, p.stations[k]
            moved += d != 0.0
            p.stations[k] = st
            taken.append((p, p.radius, q.x, q.y, t0, t1))
            if last and t1 < 1e9:                         # and where it stands at the end, having fallen in
                e = w.at(max(st, w.s(b) - p.back - p.room(b)), p.lat)
                taken.append((p, p.radius, e.x, e.y, b, 1e9))
        print(f'[plush] {moved} of {len(taken)} places beside the path moved along it: another animal had them')

    def friend(self, t, j):
        """A friend's place, heading, pace and steps taken at t: on the path, and at the end up to Mommy."""
        w = self.w
        s, lat = w.s(t), (-0.6, 0.6)[j]
        p = w.at(s, lat)
        tx, ty = w.tangent(s)
        head, v, walked = math.atan2(ty, tx), w.speed(t), s
        g = self.greet[j]
        leg = math.hypot(g.x - p.x, g.y - p.y)
        t1 = w.arrive
        k = smooth((t - t1) / (leg / 0.95))
        if k > 0.0:
            x, y = p.x + (g.x - p.x) * k, p.y + (g.y - p.y) * k
            p = Vector((x, y, w.ground(x, y)))
            to_door = math.atan2(g.y - p.y, g.x - p.x) if k < 0.98 else math.atan2(self.mommy_at.y - g.y, self.mommy_at.x - g.x)
            turn = smooth((t - t1) / 0.8)
            head = head + turn * ((to_door - head + math.pi) % (2 * math.pi) - math.pi)
            v = 0.95 if 0.02 < k < 0.98 else 0.0
            walked = s + leg * k
        return p, head, v, walked

    def around_home(self, p, goal, r):
        """Where to make for from p so as to reach goal without going through the house."""
        c, t0, n0 = self.house
        hx, hy = 4.0 + r + 0.35, 3.0 + r + 0.35
        loc = lambda q: np.array([(q[0] - c[0]) * t0[0] + (q[1] - c[1]) * t0[1], (q[0] - c[0]) * n0[0] + (q[1] - c[1]) * n0[1]])
        a, b = loc(p), loc(goal)
        if abs(a[0]) < hx and abs(a[1]) < hy:             # it is against the wall: out to the margin first
            if hx - abs(a[0]) < hy - abs(a[1]):
                a[0] = math.copysign(hx * 1.02, a[0])
            else:
                a[1] = math.copysign(hy * 1.02, a[1])
            return np.array([c[0] + a[0] * t0[0] + a[1] * n0[0], c[1] + a[0] * t0[1] + a[1] * n0[1]])
        if abs(b[0]) < hx and abs(b[1]) < hy:             # the goal is inside: the nearest place outside it
            if hx - abs(b[0]) < hy - abs(b[1]):
                b[0] = math.copysign(hx, b[0])
            else:
                b[1] = math.copysign(hy, b[1])

        def hits(a, b, hx, hy):                           # does the line a-b cross the box?
            t0_, t1_ = 0.0, 1.0
            for i, h in ((0, hx), (1, hy)):
                d = b[i] - a[i]
                if abs(d) < 1e-9:
                    if abs(a[i]) >= h:
                        return False
                else:
                    lo, hi = (-h - a[i]) / d, (h - a[i]) / d
                    t0_, t1_ = max(t0_, min(lo, hi)), min(t1_, max(lo, hi))
                    if t0_ >= t1_:
                        return False
            return True
        if hits(a, b, hx - 0.02, hy - 0.02):
            best = None
            for cx in (-hx, hx):
                for cy in (-hy, hy):
                    q = np.array([cx * 1.03, cy * 1.03])
                    if hits(a, q, hx - 0.05, hy - 0.05):
                        continue
                    cost = np.hypot(*(q - a)) + np.hypot(*(b - q)) + (50.0 if hits(q, b, hx - 0.05, hy - 0.05) else 0.0)
                    if np.hypot(*(q - a)) > 0.05 and (best is None or cost < best[0]):
                        best = (cost, q)
            if best is not None:
                b = best[1]
        return np.array([c[0] + b[0] * t0[0] + b[1] * n0[0], c[1] + b[0] * t0[1] + b[1] * n0[1]])

    def simulate(self):
        """Walk every animal to where it means to be (Player.place), a frame at a time: none of them through
        another animal, the friends, Mommy, the table or the house.  Before a move (Player.until says how
        long it has) an animal picks a way round whoever stands between (route), and picks again every few
        frames as they move.  One who still runs into somebody steps back and tries another way.  It is
        worked out once and kept (--tracks), so frame N is the same picture whoever renders it."""
        w, dt, P = self.w, 1.0 / FPS, self.players
        m, n = len(P), int(round(w.ts[-1] * FPS))
        t0 = time.time()
        G = np.array([[w.at(*p.place(k * dt))[:2] for k in range(n)] for p in P])
        U = np.array([[min(n - 1, int(round(p.until(k * dt) * FPS))) for k in range(n)] for p in P])     # the frame its move ends
        trees = np.zeros((m, n), bool)                    # who is in the trees, by where it really is
        magic = np.zeros((m, n), bool)
        FR = np.array([[self.friend(k * dt, j)[0][:2] for k in range(n)] for j in (0, 1)])
        fixed = np.array([self.mommy_at[:2], self.table.location[:2]] + [q[:2] for q in self.walkway])
        R0 = np.array([p.radius for p in P] + [0.38, 0.38, 0.6, 1.0] + [1.55] * (len(self.walkway) - 1) + [2.1])
        clear_from = w.arrive - 30.0                      # the walk to the door is kept clear only for the friends' return
        Rt = np.repeat(R0[None, :], n, axis=0)
        Rt[:, m + 4:] *= np.clip((np.arange(n) * dt - clear_from) / 4.0, 0.0, 1.0)[:, None]
        hc, ht, hn = self.house
        hut = np.array([[hc[0] + d * ht[0], hc[1] + d * ht[1]] for d in (-2.2, 0.0, 2.2)])     # the house, to route(): three circles
        fs = np.linalg.norm(np.diff(FR, axis=1, prepend=FR[:, :1]), axis=2) / dt
        pos = G[:, 0].copy()
        was = pos.copy()
        X = np.zeros((m, n, 2))
        backing = np.zeros((m, n), bool)
        st = [dict(mode='free', timer=0.0, tries=0, held=0.0, magic=False, wp=None, age=0, grudge={}) for _ in P]
        bumps, lost, looking = [], 0, np.zeros(m, bool)
        for k in range(n):                                # frame 0 too: there they only step apart
            B = np.concatenate((pos, FR[:, k], fixed))    # every body, where it is now
            vel = np.concatenate(((pos - was) / dt, (FR[:, min(k + 1, n - 1)] - FR[:, k]) / dt, np.zeros((len(fixed), 2))))
            was = pos.copy()
            V = np.hypot(vel[:, 0], vel[:, 1])            # how fast each is going
            inland = np.array([w.side(q[0], q[1])[0] for q in pos])
            trees[:, k] = inland > IN_THE_TREES
            R = Rt[k]
            inplace = np.zeros(len(B), bool)              # walking in its place beside the friends
            for i in range(m):                            # 3 s late and still far off: it goes through whatever is in the way (a little magic) until it is in place
                a, lag = st[i], math.hypot(pos[i][0] - G[i, k][0], pos[i][1] - G[i, k][1])
                a['held'] = a['held'] + dt if lag > 4.0 and U[i, k] == k else 0.0
                a['magic'] = (a['magic'] and lag > 0.5) or a['held'] > 3.0
                inplace[i] = U[i, k] == k and lag < 0.6
            spell = np.array([a['magic'] for a in st])
            ghost = np.concatenate((trees[:, k] | spell, np.zeros(2 + len(fixed), bool)))
            ghost[m + 4:] = Rt[k, m + 4:] <= 0.0
            solid = np.nonzero(~ghost)[0]
            aware = ~ghost
            looking = ((inland < FRINGE) | (looking & (inland < FRINGE + 3.0))) & ~spell     # (once looking, it keeps on a little deeper: no dithering at the line)
            aware[:m] = looking                           # these look where they are going, and are looked out for
            seen = np.nonzero(aware)[0]
            for i in range(m):
                a, p = st[i], pos[i]
                if a['mode'] == 'back':
                    q = p + a['dir'] * (BACK_SPEED * dt)
                    backing[i, k] = True
                    a['timer'] -= dt
                    if a['timer'] <= 0.0:
                        a['mode'], a['wp'] = 'free', None
                else:
                    moving = U[i, k] > k and aware[i]                 # on a move with a set end: make for the end
                    goal = G[i, U[i, k]] if moving else G[i, k]
                    far = math.hypot(goal[0] - p[0], goal[1] - p[1])
                    top = min(VMAX, max(2.5, 1.15 * far / max((U[i, k] - k) * dt, 0.25))) if moving else VMAX
                    if a.get('leg') != U[i, k] if moving else a.get('leg') is not None:      # another move: the old way there is no use
                        a['wp'], a['age'], a['leg'] = None, 0, (U[i, k] if moving else None)
                    if not aware[i] or far < 0.3:
                        a['wp'], a['age'] = None, 0
                        tgt = self.around_home(p, goal, R[i]) if ghost[i] else goal
                        h = G[i, min(k + 1, n - 1)] - G[i, k]
                        hl = math.hypot(h[0], h[1])
                        if not ghost[i] and not moving and hl > 0.2 * dt:      # walking in its place: round anybody standing in the way
                            h = h / hl
                            for j in solid[:np.searchsorted(solid, m)]:
                                if j != i and V[j] < 0.6 * hl / dt and not inplace[j]:
                                    e = B[j] - goal
                                    ahead, side, rs = e[0] * h[0] + e[1] * h[1], e[1] * h[0] - e[0] * h[1], R[i] + R[j] + 0.12
                                    if abs(side) < rs and -rs - 1.0 < ahead < rs + 1.5:
                                        f = smooth((rs + 1.5 - ahead) / (1.5 + 0.2 * rs)) * smooth((ahead + rs + 1.0) / (1.0 + 0.2 * rs))
                                        sgn = (1.0 if side < 0 else -1.0) if abs(side) > 0.05 else (1.0 if i % 2 else -1.0)
                                        tgt = tgt + np.array([-h[1], h[0]]) * (sgn * (rs - abs(side)) * f)
                    else:
                        if a['wp'] is None or (k + i) % REPLAN == 0:
                            who = seen[seen != i]
                            for j in who[V[who] < 0.3]:   # somebody is standing where it is going: beside them, then
                                e = goal - B[j]
                                if math.hypot(e[0], e[1]) < R[i] + R[j] + 0.05:
                                    goal = B[j] + e / (math.hypot(e[0], e[1]) or 1.0) * (R[i] + R[j] + 0.06)
                            far = math.hypot(goal[0] - p[0], goal[1] - p[1]) or 1e-9
                            u = vel[who] - (goal - p) * (top / far)       # each one's motion as this animal sees it
                            tau = np.clip(-((B[who] - p) * u).sum(1) / np.maximum((u * u).sum(1), 1e-9), 0.0, 1.5)
                            C = B[who] + vel[who] * tau[:, None]          # where each will be when they are nearest
                            rr = R[who] + R[i] + CLEAR + np.array([0.5 if a['grudge'].get(int(j), -1) > k else 0.0 for j in who])
                            C, rr = np.concatenate((C, hut)), np.concatenate((rr, np.full(3, 3.6 + R[i] + 0.15)))
                            ab = goal - p
                            tt = np.clip(((C - p) @ ab) / max(far * far, 1e-9), 0.0, 1.0)
                            near = np.hypot(*(p + tt[:, None] * ab - C).T) < rr + 4.0          # only those about the way there
                            a['wp'], ok = route(p, goal, C[near], rr[near], keep=a['wp'] if a['age'] < 30 else None)
                            a['age'] = a['age'] + REPLAN if a['wp'] is not goal else 0
                            if not ok:                    # shut in: straight at it (and so a bump, and another way)
                                lost += 1
                        tgt = a['wp']
                        if a['wp'] is not goal and math.hypot(tgt[0] - p[0], tgt[1] - p[1]) <= top * dt:
                            a['wp'], a['age'] = None, 0   # there: pick the next
                    d = tgt - p
                    step = math.hypot(d[0], d[1])
                    q = tgt.copy() if step <= top * dt else p + d * (top * dt / step)
                    if far < 0.02:
                        a['tries'] = 0
                dd = B - q
                gap = np.hypot(dd[:, 0], dd[:, 1]) - (R + R[i])
                gap[i] = 9.0
                gap[ghost] = 9.0
                j = int(np.argmin(gap))
                pace = math.hypot(q[0] - p[0], q[1] - p[1]) / dt
                if gap[j] < -0.02 and not backing[i, k] and not ghost[i]:
                    gives = j >= m or pace > V[j] + 0.2   # two going the same pace only nudge each other apart, below
                    if gives and pace > 0.2 and a['tries'] < 6 and not (inplace[i] and inplace[j]):
                        away = p - B[j]
                        a.update(mode='back', timer=BACK_TIME, dir=away / (math.hypot(away[0], away[1]) or 1.0), tries=a['tries'] + 1, wp=None)
                        a['grudge'][j] = k + 75           # and a wider way round that one for a while
                        q = p
                        bumps.append((k, i, j))
                pos[i] = q
                B[i] = q
                V[i] = pace
            for _ in range(8):                            # and nobody inside anybody or the house: the faster one gives way
                for i in range(m):
                    dd = pos[i] - B
                    dist = np.hypot(dd[:, 0], dd[:, 1])
                    dist[i] = 99.0
                    over = R + R[i] - dist
                    over[ghost] = -1.0
                    if ghost[i]:
                        over[:] = -1.0
                    for j in np.nonzero(over > 0.0)[0]:
                        if j < m and V[j] > V[i] + 0.2:
                            continue                      # the other is the faster: it moves
                        share = 0.5 if j < m and abs(V[i] - V[j]) <= 0.2 else 1.0      # two alike: half each
                        pos[i] = pos[i] + dd[j] / (dist[j] or 1.0) * (over[j] * share)
                        B[i] = pos[i]
                    u = (pos[i][0] - hc[0]) * ht[0] + (pos[i][1] - hc[1]) * ht[1]
                    v = (pos[i][0] - hc[0]) * hn[0] + (pos[i][1] - hc[1]) * hn[1]
                    hx, hy = 4.0 + 0.7 * R[i], 3.0 + 0.7 * R[i]
                    if abs(u) < hx and abs(v) < hy:
                        if hx - abs(u) < hy - abs(v):
                            du, dv = math.copysign(hx, u) - u, 0.0
                        else:
                            du, dv = 0.0, math.copysign(hy, v) - v
                        pos[i] = pos[i] + np.array([du * ht[0] + dv * hn[0], du * ht[1] + dv * hn[1]])
                        B[i] = pos[i]
            X[:, k] = pos
            magic[:, k] = [a['magic'] for a in st]
        self.sim = dict(X=X, FR=FR, R=Rt, fixed=fixed, G=G, backing=backing, trees=trees, magic=magic, bumps=np.array(bumps).reshape(-1, 3))
        print(f'[plush] walked the animals through {n} frames in {time.time() - t0:.0f} s: {len(bumps)} bumps, {lost} times with no way through')
        self.tracks()

    def tracks(self):
        """What the frames need of the walk: the place, the pace, the way it faces, the steps taken, the hops."""
        w, dt, P = self.w, 1.0 / FPS, self.players
        X, FR, backing = self.sim['X'], self.sim['FR'], self.sim['backing']
        n = X.shape[1]
        ts = np.arange(n) * dt
        mid = FR.mean(axis=0)
        ker = np.ones(9) / 9.0
        box = lambda v: np.convolve(np.pad(v, 4, mode='edge'), ker, mode='valid')
        jumps = leaps = 0
        for i, p in enumerate(P):
            x, y = X[i, :, 0], X[i, :, 1]
            vx, vy = np.gradient(box(x), dt), np.gradient(box(y), dt)
            speed = np.hypot(vx, vy)
            going = np.arctan2(vy, vx) + np.where(box(backing[i].astype(float)) > 0.5, math.pi, 0.0)
            to_f = np.arctan2(mid[:, 1] - y, mid[:, 0] - x)
            kk = np.clip((speed - 0.15) / 0.5, 0.0, 1.0)
            kk = kk * kk * (3.0 - 2.0 * kk)
            head = to_f + kk * ((going - to_f + math.pi) % (2 * math.pi) - math.pi)
            jump = np.zeros(n)
            b = w.bridge
            if b:
                c = b['B'] + b['n'] * 2.0
                al = (x - c.x) * b['t'].x + (y - c.y) * b['t'].y
                u = (x - c.x) * b['n'].x + (y - c.y) * b['n'].y
                for rail in (-8.8, 8.8):
                    for kx in np.nonzero((np.sign(u[1:] - rail) != np.sign(u[:-1] - rail)) & (np.abs(al[1:]) < 8.1))[0]:
                        jump = np.maximum(jump, RAIL_JUMP * np.clip(1.0 - ((ts - ts[kx]) / RAIL_TIME) ** 2, 0.0, None))
                        jumps += 1
                # and a leap over the stream, where it is crossed off the bridge
                for kx in np.nonzero((np.sign(al[1:]) != np.sign(al[:-1])) & (np.abs(u[1:]) > 8.8) & (u[1:] > -66.0) & (u[1:] < 49.0))[0]:
                    jump = np.maximum(jump, 1.5 * np.clip(1.0 - ((ts - ts[kx]) / 0.55) ** 2, 0.0, None))
                    leaps += 1
            p.track = dict(x=x, y=y, speed=speed, hx=box(np.cos(head)), hy=box(np.sin(head)), jump=jump,
                           dist=np.concatenate(([0.0], np.cumsum(np.hypot(np.diff(x), np.diff(y))))))
        print(f'[plush] {jumps} hops over a rail, {leaps} leaps over the stream')

    def check(self):
        """--check: how the walk came out, in numbers."""
        X, FR, R, fixed = (self.sim[k] for k in ('X', 'FR', 'R', 'fixed'))
        m, n = X.shape[:2]
        names = [p.animal for p in self.players] + ['Koala', 'Wombat', 'Mommy', 'the table'] + ['the walk to the door'] * len(self.walkway)
        allb = np.concatenate((X, FR, np.repeat(fixed[:, None, :], n, axis=1)))
        worst = []
        for i in range(m):
            for j in range(i + 1, len(allb)):
                gap = np.hypot(*(allb[i] - allb[j]).T) - R[:, i] - R[:, j]
                gap[self.sim['trees'][i] | self.sim['magic'][i] | ((self.sim['trees'][j] | self.sim['magic'][j]) if j < m else (R[:, j] <= 0.0))] = 9.0      # not in the trees
                k = int(np.argmin(gap))
                if gap[k] < -0.05:
                    worst.append((float(gap[k]), names[i], names[j], k / FPS, int((gap < -0.05).sum())))
        print(f'[check] pairs that overlap by more than 0.05 (out of the trees): {len(worst)}')
        for g, a, b, t, cnt in sorted(worst)[:12]:
            print(f'   {a} and {b}: {-g:.2f} at {int(t) // 60}:{t % 60:04.1f}, {cnt} frames')
        bm = self.sim['bumps']
        pairs = {}
        for k, i, j in bm:
            pairs.setdefault((int(i), int(j)), []).append(k / FPS)
        print(f'[check] bumps: {len(bm)}' + ''.join(f'; {names[i]} into {names[j]} at {int(v[0]) // 60}:{v[0] % 60:04.1f}' + (f' ({len(v)} times)' if len(v) > 1 else '')
                                                    for (i, j), v in sorted(pairs.items(), key=lambda x: x[1][0])))
        c, t0, n0 = self.house
        u = (X[..., 0] - c[0]) * t0[0] + (X[..., 1] - c[1]) * t0[1]
        v = (X[..., 0] - c[0]) * n0[0] + (X[..., 1] - c[1]) * n0[1]
        inside = (np.abs(u) < 4.0) & (np.abs(v) < 3.0)
        print(f'[check] frames an animal went through things to catch up: {int(self.sim["magic"].sum())}'
              + ''.join(f' {names[i]} {int(self.sim["magic"][i].sum())}' for i in range(m) if self.sim['magic'][i].any()))
        print(f'[check] frames with an animal inside the house: {int(inside.sum())}'
              + ''.join(f' {names[i]} {int(inside[i].sum())}' for i in range(m) if inside[i].any()))
        late = []
        for i, p in enumerate(self.players):
            for a, b in p.spells:
                k = min(n - 1, int(round(a * FPS)))
                goal = self.w.at(*p.place(a))
                d = math.hypot(X[i, k, 0] - goal.x, X[i, k, 1] - goal.y)
                if d > 0.5:
                    late.append((d, p.animal, a))
        print(f'[check] spells that start with the animal more than 0.5 from its place: {len(late)} of {sum(len(p.spells) for p in self.players)}'
              + ''.join(f'; {a} {d:.1f} at {int(t) // 60}:{int(t) % 60:02d}' for d, a, t in sorted(late, reverse=True)[:6]))
        sp = np.array([p.track['speed'].max() for p in self.players])
        print(f'[check] fastest: {names[int(sp.argmax())]} {sp.max():.1f} units a second; hops: '
              + ', '.join(f'{p.animal} {int((np.diff((p.track["jump"] > 0).astype(int)) > 0).sum())}' for p in self.players if p.track['jump'].any()))

    def apply(self, t):
        w = self.w
        s = w.s(t)
        if self.scenery:
            self.scenery.apply(t)
        centre = (self.friend(t, 0)[0] + self.friend(t, 1)[0]) / 2
        for j, f in enumerate(self.friends):
            p, head, v, walked = self.friend(t, j)
            step = math.sin(math.pi * walked / 0.55 + j * 1.3) * min(1.0, v / 0.5)
            happy = 0.25 * abs(math.sin((t - self.end) * 5.0 + j)) if t > self.end - 1.5 else 0.0
            f['root'].location = (p.x, p.y, p.z + (0.05 * abs(step) + happy) * f['size'])
            look = 0.0
            if self.stop and self.stop[0] - 1 < t < self.stop[1]:
                look = 0.25 * math.sin(t * 1.3 + j * 2.0)   # looking at each other and the troll
            f['root'].rotation_euler = (0.0, 0.0, head + look)
            f['legL'].rotation_euler = (0.0, 0.5 * step, 0.0)
            f['legR'].rotation_euler = (0.0, -0.5 * step, 0.0)
            f['armL'].rotation_euler = (0.0, -0.45 * step - (2.4 * happy if happy else 0.0), 0.0)
            f['armR'].rotation_euler = (0.0, 0.45 * step - (2.4 * happy if happy else 0.0), 0.0)
        for p in self.players:
            pos, head = p.apply(t)
            if p.troll and self.costume is not None:
                r, c = p.reveal, self.costume
                sz = p.parts['size']
                if t < r:
                    c.location, c.rotation_euler, c.scale = pos, (0, 0, head), (sz * 1.08,) * 3
                else:                                     # thrown off: up, over, and flat on the planks
                    k = smooth((t - r) / 1.6)
                    p0 = w.at(*p.place(r - 0.01))
                    side = Vector((*w.normal(w.bridge['s']), 0.0)) * (-4.5 * k)
                    c.location = p0 + side + Vector((0, 0, 2.2 * math.sin(math.pi * k)))
                    c.rotation_euler = (2.6 * k, 0.0, head + 3.0 * k)
                    c.scale = (sz * 1.08, sz * 1.08, sz * 1.08 * (1.0 - 0.8 * k))
        # Mommy at the door: a wave as they go and as they come back
        m = self.mommy
        wave = (1.0 - smooth((t - 6.0) / 3.0)) + smooth((t - (self.end - 22.0)) / 4.0)
        m['root'].location = self.mommy_at
        m['root'].rotation_euler = (0.0, 0.0, math.atan2(centre.y - self.mommy_at.y, centre.x - self.mommy_at.x))
        m['armR'].rotation_euler = (0.0, math.radians(-150 + 25 * math.sin(t * 7.0)) * wave, 0.0)
        self.table.scale = (smooth((t - (self.end - 60.0)) / 2.0),) * 3
        # the camera walks with them on the outside of the loop; wider when many are in
        busy = sum(1 for p in self.players if any(a - 3.0 <= t <= b + 1.0 for a, b in p.spells))
        wide = getattr(self, '_wide', None)
        if wide is None:                                  # how many are in, smoothed over 12 s (worked out once)
            ts = np.arange(0.0, w.ts[-1], 0.5)
            n = np.array([sum(1 for p in self.players if any(a - 3.0 <= x <= b + 1.0 for a, b in p.spells)) for x in ts])
            ker = np.hanning(25)
            self._wide = wide = (ts, np.convolve(np.pad(n, 12, mode='edge'), ker / ker.sum(), mode='valid'))
        k = smooth((float(np.interp(t, *wide)) - 5.0) / 6.0)
        home = smooth((t - (w.arrive - 4.0)) / 6.0)
        back, out, up = 6.5 + 4.0 * k + 2.0 * home, 7.5 + 4.5 * k, 3.6 + 3.2 * k + 2.4 * home
        cp = w.at(s - back * (1.0 - home), -out - 2.5 * home)
        eye = Vector((cp.x, cp.y, max(cp.z, centre.z) + up))
        aim = w.at(s + 2.5, 1.2 + 1.0 * k) + Vector((0, 0, 0.9))
        aim = aim.lerp((centre + self.mommy_at) / 2 + Vector((0, 0, 0.9)), smooth((t - w.arrive) / 5.0))
        self.cam.location = eye
        self.cam.rotation_euler = (aim - eye).to_track_quat('-Z', 'Y').to_euler()


# --------------------------------------------------------------------------------------------- main
def main():
    sys.stdout.reconfigure(line_buffering=True)               # so a pod's log shows the frames as they are done
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('--npy', required=True)
    p.add_argument('--tempo', type=float, default=None)
    p.add_argument('--tempo-map', default=None, help='the piece\'s t statement: "beat tempo beat tempo ..." (or beat:tempo,beat:tempo: one word, for render_farm.sh)')
    p.add_argument('--duration', type=float, required=True, help='seconds of video')
    p.add_argument('--out', default='frames_plush')
    p.add_argument('--res-x', type=int, default=640)
    p.add_argument('--res-y', type=int, default=360)
    p.add_argument('--samples', type=int, default=16)
    p.add_argument('--frame-start', type=int, default=0)
    p.add_argument('--frame-end', type=int, default=None)
    p.add_argument('--frames', default=None, help='only these frames: 0,900,4000')
    p.add_argument('--stop', default=None, help='"m:ss m:ss": the friends stand at the bridge from, to (default: about the troll\'s first spell; none: no stop)')
    p.add_argument('--seed', type=int, default=3, help='for the trees and flowers')
    p.add_argument('--check', action='store_true', help='print how the walk came out (overlaps, the house, late arrivals) and stop')
    p.add_argument('--save-blend', default=None, help='save the scene as built (at --frame-start) and stop')
    p.add_argument('--tracks', default=None, help='keep the animals\' walk in this file: made if it is not there, read if it is. Every process of a '
                                                  'farm render must read the same one, or the animals jump where one process\'s frames meet another\'s')
    p.add_argument('--claim-block', type=int, default=0, help='share --frame-start..--frame-end with other processes given the same range: the frames '
                                                              'go in blocks of this many, each to whichever process claims it first (render_farm.sh SHARE=1)')
    p.add_argument('--gpu-name', default=None, help='accepted for render_farm.sh; not used')
    args = p.parse_args(argv)
    if not (args.tempo or args.tempo_map):
        p.error('give --tempo or --tempo-map')
    nums = [float(x) for x in (args.tempo_map or f'0 {args.tempo}').replace(':', ' ').replace(',', ' ').split()]
    tempo_map = list(zip(nums[0::2], nums[1::2]))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    for name in ('BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT'):
        try:
            scene.render.engine = name
            break
        except TypeError:
            pass
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = args.res_x, args.res_y, 100
    scene.render.fps = FPS
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.compression = 15
    scene.eevee.taa_render_samples = args.samples
    scene.view_settings.view_transform = 'Standard'
    piece, music_end = load_piece(args.npy, tempo_map)
    walk = Walk(args, piece, music_end)
    n_frames = int(math.ceil(args.duration * FPS - 1e-9))                   # as render_farm.sh counts them
    f1 = n_frames - 1 if args.frame_end is None else min(args.frame_end, n_frames - 1)
    frames = [int(x) for x in args.frames.split(',')] if args.frames else list(range(max(0, args.frame_start), f1 + 1))
    if args.check:
        walk.check()
        return walk
    if args.save_blend:
        walk.apply(frames[0] / FPS)
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(args.save_blend).resolve()))
        print(f'[plush] saved {args.save_blend}')
        return
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    whole = lambda fi: (out / f'frame_{fi:06d}.png').exists() and (out / f'frame_{fi:06d}.png').stat().st_size > 0

    def claimed(block):
        """The frames this process is to render, a block at a time: a block goes to whichever process makes
        its claim file first (concert_stage.claimed_frames).  Blocks are counted from frame 0."""
        (out / '.claims').mkdir(exist_ok=True)
        for b in range(frames[0] // block, frames[-1] // block + 1):
            todo = [fi for fi in range(max(frames[0], b * block), min(frames[-1], (b + 1) * block - 1) + 1) if not whole(fi)]
            if todo:
                try:
                    os.close(os.open(out / '.claims' / f'block_{b:06d}', os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                except FileExistsError:
                    continue
                yield from todo
    if args.claim_block > 0:
        print(f'[plush] sharing frames {frames[0]}..{frames[-1]} in blocks of {args.claim_block} (claims in {out}/.claims/)')
    t0, done = time.time(), 0
    for fi in (claimed(args.claim_block) if args.claim_block > 0 else frames):
        if whole(fi):                                     # there already: a render taken up again does only what is missing
            continue
        walk.apply(fi / FPS)
        part = out / f'.part_{os.getpid()}_{fi:06d}.png'  # under another name until it is whole
        scene.render.filepath = str(part)
        bpy.ops.render.render(write_still=True, scene=scene.name)
        os.replace(part, out / f'frame_{fi:06d}.png')
        done += 1
        print(f'  frame {fi}/{n_frames}  t={fi / FPS:.2f}s  mine={done}  elapsed={time.time() - t0:.1f}s')      # the line render_farm.sh --progress reads
    print(f'[plush] {done} frames in {time.time() - t0:.0f} s -> {out}')


if __name__ == '__main__':
    main()
