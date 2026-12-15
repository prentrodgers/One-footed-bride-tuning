#!/usr/bin/env python3
"""
concert_stage.py - animate Concert_Stage.blend from a note array and render frames.

Same contract as blender_stage.py, so render_farm.sh can drive either one:
the animation is procedural (frame N is at t = N/FPS whoever renders it),
frames land in --out as frame_%06d.png, and the mp3 is muxed afterwards with
ffmpeg exactly as before.

    blender --background Concert_Stage.blend --python concert_stage.py -- \
        --npy Uploads/x.npy --tempo 104 --duration 10 --out frames_concert \
        [--frame-start 0 --frame-end 299] [--engine cycles] [--camera "Cam 1 Audience Wide"]

A recital (make_recital.py, on Alcorcon_Recital.blend from concert_recital.py) is a piece whose
Uploads/<name>.recital.json gives the timeline: the title on the closed curtain, the curtain parting
with the applause, the pieces, the applause at the end. Its mp3 is the whole soundtrack and --duration
the whole video; concert_recital.Recital runs the curtain, title, house lights and the house shots.

The stage itself was built over Blender MCP (concert_stagekit.py); the players
are puppets posed by concert_poses.py from a per-frame musical state. Notes use
the nearest 12-tone equal-tempered pitch for fingering, frets, bars and tines.
"""
import argparse
import bisect
import json
import math
import os
import random
import sys
import time
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

REPO_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_DIR))
import concert_poses as cp          # noqa: E402  (imports concert_stagekit)
import concert_cameras as cc        # noqa: E402
import concert_lighting as cl       # noqa: E402
import concert_recital as cr        # noqa: E402

FPS = 30

# csound voice -> (player, articulation).  Unlisted voices are reported and not shown.
VOICES = {
    1: ("Finger Piano", "pluck"), 24: ("Bass Finger Piano", "pluck"),
    5: ("Marimba", "strike"), 7: ("Vibraphone", "strike"),
    20: ("Baritone Flying V", "pick"),
    17: ("Violin", "arco"), 9: ("Violin", "martele"), 2: ("Violin", "pizz"),
    18: ("Viola", "arco"), 10: ("Viola", "martele"), 3: ("Viola", "pizz"),
    19: ("Cello", "arco"), 11: ("Cello", "martele"), 4: ("Cello", "pizz"),
    14: ("Flute", "wind"), 13: ("Clarinet", "wind"), 15: ("Oboe", "wind"), 12: ("Bassoon", "wind"),
    25: ("Trumpet", "valves"), 39: ("Trumpet", "valves"), 27: ("Tuba", "valves"),
    16: ("French Horn", "valves"), 26: ("Trombone", "slide"),
    29: ("Piano", "key"),                                    # the Bosendorfer, on the piano stage (concert_piano.py)
}
# Voices with 8 instruments playing at once in the activity array, too many for one player: each note goes
# to one of two players by its stereo position (col 7, 1..16): below 8 (the audience's left) the stage-right
# player, 8 and up the stage-left one. voice -> (stage right player, stage left player)
SPLIT = {5: ("Marimba 2", "Marimba"), 1: ("Finger Piano 2", "Finger Piano")}
PAN_COL, PAN_SPLIT = 7, 8
# Sections with more than one desk (concert_orchestra.py's stage; a stage without the second desk plays as
# before): the desks share the first player's part, see share_part.
SECTIONS = {"Violin": ["Violin", "Violin 2"], "Cello": ["Cello", "Cello 2"], "Flute": ["Flute", "Flute 2"],
            "Trumpet": ["Trumpet", "Trumpet 2"], "Oboe": ["Oboe", "Oboe 2"], "Clarinet": ["Clarinet", "Clarinet 2"],
            "Bassoon": ["Bassoon", "Bassoon 2"]}
VOICE_NAMES = {6: "xylophone", 8: "harp", 21: "Super Slinky", 22: "long string", 23: "original string",
               28: "triangle wave", 40: "double bass", 41: "soprano recorder", 42: "alto recorder"}
# A stage that seats the parts of a score one to a player (concert_brandenburg.py) says which notes are
# whose in its ensemble_json "voice_map": [[voice, pan or None, player, articulation], ...]. Several parts
# played on one csound voice (three violin parts, two bass parts) are told apart by their place in the
# stereo picture, col 7, which WreckingCrew_v2.py sets from each part's seat. apply_ensemble fills this;
# with a voice_map the desks do not share parts (SECTIONS is not used).
VOICE_MAP = []
# More that a stage's ensemble_json may set ("options": {...}; apply_ensemble):
ACCENT_LIFT = 1.0        # accent_lift: share of a wind's bell swing on an accent (0: none - a piece full of accents)
SOLOISTS = []            # soloists: the players the cameras favour (close-ups and the groups made only of them)
SOLO_CLOSE_SHARE = 0.42  # with soloists, this share of the generated shots feature one player ...
SOLO_WEIGHT = 3.0        # ... a soloist's playing counting this many times over when the shot is chosen
BOW_REST_GAP = 0.0       # bow_rest: a bowed player with this long (s) or longer to wait lowers the bow (0: never)


def mapped_player(voice, pan):
    """[(player, articulation), ...] from VOICE_MAP for a note: the part seated nearest (a seat moved a little
    still finds its players), every desk of it; [] if the voice is not on this stage."""
    mine = [(abs((p if p is not None else pan) - pan), player, art) for v, p, player, art in VOICE_MAP if v == voice]
    near = min(m[0] for m in mine) if mine else 0.0
    return [m[1:] for m in mine if m[0] <= near + 1e-6]

# camera shots that feature each player (the first is preferred), and the wide shots
PLAYER_CAMS = {
    "Marimba": ["Cam 4 Marimba Player POV", "Cam 33 Marimba Player (side, full figure)"],
    "Marimba 2": ["Cam 35 Marimba 2 Player POV", "Cam 36 Marimba 2 Player (side, full figure)"],
    "Vibraphone": ["Cam 25 Vibraphone Player View"],
    "Violin": ["Cam 12 Violin Close", "Cam 21 Viola & Violin"], "Viola": ["Cam 21 Viola & Violin"],
    "Cello": ["Cam 13 Cello Close", "Cam 5 Cello & Violin"],
    "Baritone Flying V": ["Cam 18 Flying V & Amp", "Cam 20 Baritone Full String Length", "Cam 11 Fretboard Close"],
    "Finger Piano": ["Cam 10 Finger Piano (player view)", "Cam 29 Finger Piano Hands (front)", "Cam 6 Finger Pianos"],
    "Finger Piano 2": ["Cam 37 Finger Piano 2 (player view)", "Cam 38 Finger Piano 2 Hands (front)"],
    "Bass Finger Piano": ["Cam 19 Bass Finger Piano Overhead", "Cam 16 Bass Finger Piano (player view)"],
    "Flute": ["Cam 28 Flute (second row)"], "Clarinet": ["Cam 15 Bassoon & Clarinet (riser)"], "Oboe": ["Cam 34 Oboe Player", "Cam 7 Oboe Keys"],
    "Bassoon": ["Cam 23 Bassoon Close", "Cam 15 Bassoon & Clarinet (riser)"],
    "Trumpet": ["Cam 22 Trumpet Hands", "Cam 9 Trumpet & Trombone (riser)"], "Trombone": ["Cam 27 Trombone", "Cam 9 Trumpet & Trombone (riser)"],
    "Tuba": ["Cam 14 Tuba Close", "Cam 24 Tuba Side"], "French Horn": ["Cam 26 French Horn"],
    "Violin 2": ["Cam 75 Violin 2 Close"], "Cello 2": ["Cam 76 Cello 2 Close"],
    "Flute 2": ["Cam 77 Flute 2 (second row)"], "Trumpet 2": ["Cam 78 Trumpet 2 Hands"],
    "Oboe 2": ["Cam 81 Oboe 2 Player", "Cam 82 Oboe 2 Keys"], "Clarinet 2": ["Cam 85 Clarinet 2"],
    "Bassoon 2": ["Cam 83 Bassoon 2 Close"],
    "Violin 3": ["Cam 86 Violin 3 Close"], "Recorder": ["Cam 87 Recorder"], "Double Bass": ["Cam 88 Double Bass"],
    "Harpsichord": ["Cam 89 Harpsichord Keys", "Cam 90 Harpsichord Player", "Cam 91 Harpsichord (lid side)"],
    "Piano": ["Cam 66 Piano Keys (along the keyboard)", "Cam 62 Piano Over the Shoulder", "Cam 60 Piano Full (lid side)",
              "Cam 63 Piano Face", "Cam 61 Piano Hands (treble end)", "Cam 67 Piano Keys from the Left",
              "Cam 68 Piano Hands from Above"],      # as concert_piano.PLAYER_CAMS (the .blend's ensemble_json wins)
}
WIDE_CAMS = ["Cam 1 Audience Wide", "Cam 2 Front Row Left", "Cam 8 Stage Right Side", "Cam 3 Overhead"]
SPECIAL_LIGHT = {  # player -> spotlight object
    "Baritone Flying V": "Special 1 Baritone Flying V", "Violin": "Special 2 Violin", "Finger Piano": "Special 3 Finger Piano",
    "Bass Finger Piano": "Special 4 Bass Finger Piano", "Flute": "Special 5 Flute", "Clarinet": "Special 6 Clarinet",
    "Oboe": "Special 7 Oboe", "Marimba": "Special 8 Marimba", "Cello": "Special 9 Cello", "Trumpet": "Special 10 Trumpet",
    "Tuba": "Special 11 Tuba", "Bassoon": "Special 12 Bassoon", "Viola": "Special 13 Viola", "French Horn": "Special 14 French Horn",
    "Trombone": "Special 15 Trombone", "Vibraphone": "Special 16 Vibraphone",
    "Marimba 2": "Special 17 Marimba 2", "Finger Piano 2": "Special 18 Finger Piano 2",
    "Piano": "Special 19 Piano",
    "Violin 2": "Special 20 Violin 2", "Cello 2": "Special 21 Cello 2", "Flute 2": "Special 22 Flute 2",
    "Trumpet 2": "Special 23 Trumpet 2", "Oboe 2": "Special 24 Oboe 2", "Clarinet 2": "Special 25 Clarinet 2",
    "Bassoon 2": "Special 26 Bassoon 2",
    "Violin 3": "Special 27 Violin 3", "Recorder": "Special 28 Recorder", "Double Bass": "Special 29 Double Bass",
    "Harpsichord": "Special 30 Harpsichord",
    "Violin 4": "Special 31 Violin 4", "Violin 5": "Special 32 Violin 5", "Viola 2": "Special 33 Viola 2",
    "Viola 3": "Special 34 Viola 3", "Viola 4": "Special 35 Viola 4",
}


# ─────────────────────────────── notes ───────────────────────────────
def load_notes(npy, tempo):
    """-> {player: structured list of notes} using the nearest 12-TET pitch (C4 = 4800 cents = MIDI 60).
    Octave (col 5) 0 is WreckingCrew's silence marker, so those rows are not notes - the same
    filter the section modules use (blender_marimba_poc.load_notes)."""
    arr = np.load(npy)
    bps = tempo / 60.0
    aud = (arr[:, 5] > 0) & (arr[:, 14] > 0) & (arr[:, 3] > 0) & (arr[:, 2] > 0)
    arr = arr[aud]
    per, unmapped = {}, {}
    vmax = {}
    for row in arr:
        v = int(row[6])
        hit = mapped_player(v, float(row[PAN_COL])) if VOICE_MAP else None
        if not hit and (v not in VOICES or VOICE_MAP):
            unmapped[v] = unmapped.get(v, 0) + 1
            continue
        player, art = hit[0] if hit else VOICES[v]
        if v in SPLIT and not hit:
            player = SPLIT[v][0] if row[PAN_COL] < PAN_SPLIT else SPLIT[v][1]
        cents = row[5] * 1200 + row[4]
        n = dict(t0=row[1] / bps, dur=row[2] / bps, midi=int(round(cents / 100.0)) + 12, cents=float(cents),
                 vol=float(row[14]), vel=float(row[3]), art=art, voice=v)
        n["t1"] = n["t0"] + n["dur"]
        for player, art in (hit or [(player, art)]):          # every desk of a section plays the part
            per.setdefault(player, []).append(dict(n, art=art))
            vmax[player] = max(vmax.get(player, 0.0), n["vol"])
    for player, ns in per.items():
        ns.sort(key=lambda n: (n["t0"], n["midi"]))
        for n in ns:
            n["lvl"] = n["vol"] / vmax[player] if vmax[player] > 0 else 1.0
    for first, desks in ({} if VOICE_MAP else SECTIONS).items():
        desks = [d for d in desks if d in cp.PLAYERS]
        if first in per and len(desks) > 1:
            for d, ns in zip(desks, share_part(per[first], len(desks))):
                per[d] = ns
    for v, c in sorted(unmapped.items()):
        print(f"[concert] voice {v} ({VOICE_NAMES.get(v, '?')}): {c} notes not shown on stage")
    for player in sorted(per):
        ns = per[player]
        print(f"[concert] {player:18s} {len(ns):5d} notes  MIDI {min(n['midi'] for n in ns)}-{max(n['midi'] for n in ns)}")
    return per


def share_part(notes, n):
    """One part among a section's n desks, each playing one note at a time: of the notes starting together
    the highest goes to the first free desk, the next to the second (divisi); with fewer new notes than
    free desks the others double them (unison). A desk still holding a note keeps it. Notes beyond the
    desks are not shown, as a single player never showed them."""
    out, busy, i = [[] for _ in range(n)], [-1e9] * n, 0
    notes = sorted(notes, key=lambda x: (x["t0"], -x["midi"]))
    while i < len(notes):
        j = i
        while j < len(notes) and notes[j]["t0"] - notes[i]["t0"] < 0.02:
            j += 1
        group, t0 = notes[i:j], notes[i]["t0"]
        free = [d for d in range(n) if busy[d] <= t0 + 0.02] or [min(range(n), key=busy.__getitem__)]
        for q, d in enumerate(free):
            nt = dict(group[q % len(group)])
            out[d].append(nt); busy[d] = nt["t1"]
        i = j
    return out


def sounding(ns, t):
    return [n for n in ns if n["t0"] <= t < n["t1"]]


def last_onset(ns, t):
    prev = None
    for n in ns:
        if n["t0"] > t:
            break
        prev = n
    return prev


def next_onset(ns, t):
    for n in ns:
        if n["t0"] > t:
            return n
    return None


def envelope(ns, t, decay=0.6, attack=0.0):
    """0..1 activity for lights and camera: held notes sustain, released ones decay. With `attack` a note
    rises to its level over that many seconds instead of in one frame."""
    e = 0.0
    for n in ns:
        if n["t0"] > t:
            break
        if t < n["t1"]:
            e = max(e, n["lvl"] * (min(1.0, (t - n["t0"]) / attack) if attack > 0 else 1.0))
        else:
            e = max(e, n["lvl"] * math.exp(-(t - n["t1"]) / decay))
    return e


# ─────────────────────────────── mallets (marimba / vibraphone) ───────────────────────────────
BAR_SPECS = {  # rig, lowest MIDI, count, L0, w_low, w_high, gap, centre gap, top natural, top accidental
    "Marimba": ("Marimba", 45, 52, 0.52, 0.068, 0.044, 0.010, 0.020, 0.90, 0.92),
    "Marimba 2": ("Marimba 2", 45, 52, 0.52, 0.068, 0.044, 0.010, 0.020, 0.90, 0.92),
    "Vibraphone": ("Vibraphone", 53, 37, 0.37, 0.057, 0.043, 0.009, 0.020, 0.86, 0.86),
}
_ACC = {1, 3, 6, 8, 10}


def bar_points(key):
    """MIDI -> world point where a mallet strikes that bar (same layout maths the stage was built with)."""
    rig, m0, K, L0, wl, wh, gap, cen, tn, ta = BAR_SPECS[key]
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
    mw = bpy.data.objects[rig].matrix_world
    pts = {}
    for n in notes:
        if n["acc"]:
            y, z = -(cen + 0.30 * n["L"]), ta          # accidentals: struck on the end nearest the player
        else:
            y, z = cen + 0.50 * n["L"], tn
        pts[n["midi"]] = mw @ Vector((n["x"], y, z))
    return pts


def fold(midi, lo, hi):
    while midi < lo:
        midi += 12
    while midi > hi:
        midi -= 12
    return midi


class MalletPlayer:
    """Four mallets that never cross: ORDER runs low -> high pitch, which on these instruments is +x -> -x
    (low notes on the player's left). Each chord is dealt to mallets in that order, the idle mallets are
    carried along so the order and each hand's reach hold, and the player steps sideways to follow."""
    ORDER = [("L", 1), ("L", 0), ("R", 0), ("R", 1)]          # L outer, L inner, R inner, R outer
    GAP = 0.05                                                # min spacing between neighbouring heads (x)
    SPAN = 0.40                                               # max spread of the two mallets in one hand
    HEAD_R = 0.021
    LIFT = 0.07                                               # hover height above the bars

    FAST, HURRY = 0.22, 1.0                                   # a mallet struck this lately (s) costs this much (m of travel)
    ORDER2 = [("L", 0), ("R", 0)]                             # one mallet per hand (cp.MALLETS_PER_HAND)
    GAP2 = 0.08                                               # one per hand: the hands keep apart

    def __init__(self, key, notes):
        import itertools
        self.key = key
        if cp.MALLETS_PER_HAND.get(key, 2) == 1:
            self.ORDER, self.GAP = self.ORDER2, self.GAP2
        n_m = len(self.ORDER)
        self.pts = bar_points(key)
        lo, hi = min(self.pts), max(self.pts)
        rest = cp.mallet_heads_rest(key)
        self.rest = {(s, i): rest[s][i] for s, i in self.ORDER}
        self.rest_cx = sum(p.x for p in self.rest.values()) / n_m
        self.bar_z = sum(p.z for p in self.pts.values()) / len(self.pts)
        pos = {k: Vector(p) for k, p in self.rest.items()}
        self.ev = {k: [] for k in self.ORDER}                   # mallet -> [(t, point, strike)]
        struck = {k: -9.0 for k in self.ORDER}                  # mallet -> when it last struck
        i = 0
        while i < len(notes):                                  # a chord = notes starting within 30 ms
            chord = [notes[i]]
            while i + len(chord) < len(notes) and notes[i + len(chord)]["t0"] - notes[i]["t0"] < 0.03:
                chord.append(notes[i + len(chord)])
            i += len(chord)
            t0 = chord[0]["t0"]
            targets = sorted({fold(n["midi"], lo, hi) for n in chord})
            if len(targets) > n_m:                              # more notes than mallets: the outer voices
                targets = targets[:n_m] if n_m == 4 else [targets[0], targets[-1]]
            tp = [self.pts[m] for m in targets]                 # low -> high pitch = high -> low x
            def cost(c):
                x = [pos[k].x for k in self.ORDER]
                for j, p in zip(c, tp):
                    x[j] = p.x
                over = max(0.0, x[0] - x[1] - self.SPAN) + max(0.0, x[2] - x[3] - self.SPAN) if n_m == 4 else 0.0
                # hands alternate in fast notes: a mallet that struck less than FAST ago is the last choice, so
                # each has time to lift and every note gets a stroke that can be seen (2026-12-15: the nearest
                # mallet took several sixteenths running, with under a frame to lift between them)
                hurry = sum(1.0 for j in c if t0 - struck[self.ORDER[j]] < self.FAST)
                return sum(abs(pos[self.ORDER[j]].x - p.x) for j, p in zip(c, tp)) + 10.0 * over + self.HURRY * hurry
            best = min(itertools.combinations(range(n_m), len(tp)), key=cost)
            fixed, fmid = {}, {}
            lvl = {fold(n["midi"], lo, hi): n["lvl"] for n in chord}
            for j, p, m in zip(best, tp, targets):
                fixed[j] = p; fmid[j] = m
            x = [pos[k].x for k in self.ORDER]
            for j, p in fixed.items():
                x[j] = p.x
            for _ in range(3):                                  # carry the idle mallets: keep order and reach
                for j in range(n_m):
                    if j in fixed:
                        continue
                    if n_m == 4:
                        partner = {0: 1, 1: 0, 2: 3, 3: 2}[j]
                        x[j] = max(min(x[j], x[partner] + self.SPAN), x[partner] - self.SPAN)
                    if j > 0:                                   # order wins over reach
                        x[j] = min(x[j], x[j - 1] - self.GAP)
                    if j < n_m - 1:
                        x[j] = max(x[j], x[j + 1] + self.GAP)
            for j, k in enumerate(self.ORDER):
                if j in fixed:
                    self.ev[k].append((t0, fixed[j], True, fmid[j], lvl.get(fmid[j], 1.0))); pos[k] = fixed[j]
                    struck[k] = t0
                elif abs(x[j] - pos[k].x) > 1e-4:
                    carried = Vector((x[j], pos[k].y, pos[k].z))
                    self.ev[k].append((t0, carried, False, None, 0.0)); pos[k] = carried
        self.strikes = sorted((e[0], e[3], e[4]) for k in self.ORDER for e in self.ev[k] if e[2])

    # ---- the stroke: the mallet pivots at the grip (wrist and fingers); the hand stays at playing height ----
    TH_HOVER = math.radians(8)      # head ~3.5 cm over the bars between notes
    TH_TOP = math.radians(40)       # full stroke: the head starts from about hand level
    TH_REBOUND = math.radians(20)
    T_DOWN, T_REB = 0.07, 0.06      # the downstroke takes two frames: it lands hard
    T_CONTACT = 0.035               # the head rests on the bar this long (> one frame at 30 fps) before rebounding

    def _neighbours(self, k, t):
        prev = nxt = None
        for e in self.ev[k]:
            if e[0] <= t:
                prev = e
            else:
                nxt = e
                break
        return prev, nxt

    def head(self, k, t):
        """Where the head WOULD touch the bar (x, y and contact height): the stroke itself is theta()."""
        prev, nxt = self._neighbours(k, t)
        base = prev[1] if prev else self.rest[k]
        # each bar's own top: on the marimbas the accidentals sit 2 cm above the naturals, and the average
        # left the heads 1 cm short of every natural (and 1 cm into every accidental)
        z = base.z if prev and prev[2] else self.bar_z
        xy = Vector((base.x, base.y, z))
        if nxt:                                               # travel to the next bar during the lift
            gap = nxt[0] - (prev[0] if prev else nxt[0] - 1.0)
            move = min(0.30, max(0.05, gap * 0.7))
            end = nxt[0] - (self.T_DOWN if nxt[2] else 0.0)
            start = end - move
            if prev and prev[2]:                              # not while the head is still on the bar it struck
                start = max(start, prev[0] + self.T_CONTACT)
            if t > start:
                u = 1.0 if end <= start else min(1.0, (t - start) / (end - start))
                u = u * u * (3 - 2 * u)
                xy = xy.lerp(Vector((nxt[1].x, nxt[1].y, nxt[1].z if nxt[2] else self.bar_z)), u)
        h = Vector((xy.x, xy.y, xy.z + self.HEAD_R))
        w = self._rest_weight(k, t)                           # resting: back to the starting position
        if w > 0:
            h = h.lerp(Vector((self.rest[k].x, self.rest[k].y, self.bar_z + self.HEAD_R)), w)
        return h

    def theta(self, k, t):
        """Stroke angle about the grip: 0 = head on the bar."""
        prev, nxt = self._neighbours(k, t)
        sm = lambda v: (lambda c: c * c * (3 - 2 * c))(max(0.0, min(1.0, v)))
        th = self.TH_HOVER
        if prev and not prev[2]:                              # carried aside since its last stroke: the stroke before
            prev = next((e for e in reversed(self.ev[k]) if e[2] and e[0] <= t), None)     # is what it rebounds from
        if prev and prev[2]:                                  # on the bar, then the rebound, settling to a hover
            a = t - prev[0] - self.T_CONTACT
            if a < 0:
                th = 0.0
            elif a < self.T_REB:
                th = self.TH_REBOUND * math.sin(0.5 * math.pi * a / self.T_REB)
            else:
                th = self.TH_HOVER + (self.TH_REBOUND - self.TH_HOVER) * math.exp(-(a - self.T_REB) / 0.07)
        if nxt and nxt[2]:
            gap = nxt[0] - (prev[0] if prev else nxt[0] - 2.0)
            top = max(math.radians(16), min(self.TH_TOP, math.radians(12) + gap * math.radians(90)))
            t_down = nxt[0] - self.T_DOWN
            t_lift = max(nxt[0] - 0.40, (prev[0] + self.T_REB * 0.8) if prev else -9.0)
            if t >= t_down:                                   # accelerating down onto the bar
                u = (t - t_down) / self.T_DOWN
                th = top * (1 - u * u)
            elif t >= t_lift and t_down > t_lift:             # lift from wherever the last rebound left it
                th = th + (top - th) * sm((t - t_lift) / (t_down - t_lift))
        w = self._rest_weight(k, t)
        return th + (self.TH_HOVER - th) * w

    def bars(self, t):
        """{midi: signed displacement} for bars still ringing from a stroke."""
        out = {}
        amp0 = 0.0045 if self.key.startswith("Marimba") else 0.0035   # at the bar's middle: subtle but visible
        for t0, m, lvl in self.strikes:
            if t0 > t:
                break
            age = t - t0
            tau = 0.8 if self.key == "Vibraphone" else 0.25 + 0.35 * (1 - (m - min(self.pts)) / max(1, max(self.pts) - min(self.pts)))
            if age > 5 * tau:
                continue
            f = 9.0 + 0.07 * (m % 24)
            d = amp0 * (0.5 + 0.5 * lvl) * math.exp(-age / tau) * math.cos(2 * math.pi * f * age)
            if abs(d) > 2e-5 and abs(d) >= abs(out.get(m, 0.0)):
                out[m] = d
        return out

    REST_GAP, REST_OUT, REST_IN = 2.0, 0.7, 0.55

    def _rest_weight(self, k, t):
        if not hasattr(self, "_strokes"):
            self._strokes = sorted({e[0] for kk in self.ORDER for e in self.ev[kk] if e[2]})
        ts = self._strokes
        if not ts:
            return 1.0
        sm = lambda v: (lambda c: c * c * (3 - 2 * c))(max(0.0, min(1.0, v)))
        import bisect
        i = bisect.bisect_right(ts, t)
        prev = ts[i - 1] if i > 0 else None
        nxt = ts[i] if i < len(ts) else None
        if prev is not None and nxt is not None and nxt - prev <= self.REST_GAP:
            return 0.0
        w_out = 1.0 if prev is None else sm((t - prev - 0.35) / self.REST_OUT)
        w_in = 1.0 if nxt is None else sm((nxt - self.REST_IN - 0.15 - t) / self.REST_IN)
        return min(w_out, w_in)

    def _striking(self, k, t):
        return any(e[2] and -0.12 < e[0] - t < 0.16 for e in self.ev[k])

    def _heads(self, t):
        hs = [self.head(k, t) for k in self.ORDER]
        # mallets travel on their own clocks and could pass each other mid-flight: push neighbours apart,
        # letting a mallet that is on (or about to hit) its bar hold its place
        w = [10.0 if self._striking(k, t) else 1.0 for k in self.ORDER]
        for _ in range(4):
            for j in range(1, len(hs)):
                short = self.GAP - (hs[j - 1].x - hs[j].x)
                if short > 0:
                    hs[j - 1].x += short * w[j] / (w[j - 1] + w[j])
                    hs[j].x -= short * w[j - 1] / (w[j - 1] + w[j])
        return hs

    # ---- feet: planted; the body leans; a real step only when a note is out of lean-and-reach ----
    LEAN_MAX = 0.12          # shoulders can shift this far sideways by leaning from the hips (~14 deg)
    STEP_AT = 0.30           # how far the mallets may stay from the stance before she steps
    STEP_T = 0.45            # seconds for a step: the leading foot, then the trailing foot follows
    STEP_LIFT = 0.045

    def _cx(self, t):
        hs = self._heads(t)
        return sum(h.x for h in hs) / len(hs) - self.rest_cx           # +x is the player's left

    def _plan_steps(self):
        t_end = max((e[0] for k in self.ORDER for e in self.ev[k]), default=0.0) + 1.0
        self.steps = []                                         # (t0, t1, from, to)
        stance, free_at, t = 0.0, -9.0, 0.0
        while t < t_end:
            # where the mallets are about to spend the next 0.8 s, not where they flick for one note:
            # a quick reach is done by leaning, only a sustained move out of range earns a step
            ahead = [self._cx(t + dt) - stance for dt in (0.0, 0.2, 0.4, 0.6, 0.8)]
            need = sum(ahead) / len(ahead)
            if abs(need) > self.STEP_AT and min(abs(a) for a in ahead) > 0.6 * self.STEP_AT and t >= free_at:
                to = max(-1.0, min(1.0, stance + need - math.copysign(0.05, need)))   # to just short of under the hands
                t0 = max(t - 0.6 * self.STEP_T, free_at)           # start early so she arrives in time
                self.steps.append((t0, t0 + self.STEP_T, stance, to))
                stance, free_at = to, t0 + self.STEP_T + 0.25
            t += 0.05

    def _stance(self, t):
        sm = lambda v: (lambda c: c * c * (3 - 2 * c))(max(0.0, min(1.0, v)))
        x = 0.0
        for t0, t1, a, b in self.steps:
            if t >= t1:
                x = b; continue
            if t < t0:
                break
            u = (t - t0) / (t1 - t0)
            lead, trail = ("L", "R") if b > a else ("R", "L")
            ul, ut = sm(u / 0.6), sm((u - 0.4) / 0.6)
            feet = {lead: (a + (b - a) * ul, self.STEP_LIFT * math.sin(math.pi * ul)),
                    trail: (a + (b - a) * ut, self.STEP_LIFT * math.sin(math.pi * ut))}
            return feet, (feet["L"][0] + feet["R"][0]) / 2
        return {"L": (x, 0.0), "R": (x, 0.0)}, x

    def state(self, t):
        if not hasattr(self, "steps"):
            self._plan_steps()
        hs = self._heads(t)
        th = [self.theta(k, t) for k in self.ORDER]
        if len(hs) == 4:
            heads = {"L": (hs[1], hs[0]), "R": (hs[2], hs[3])}     # (inner, outer)
            theta = {"L": (th[1], th[0]), "R": (th[2], th[3])}
        else:                                                     # one per hand: "outer" mirrors "inner"
            heads = {"L": (hs[0], hs[0]), "R": (hs[1], hs[1])}
            theta = {"L": (th[0], th[0]), "R": (th[1], th[1])}
        feet, px = self._stance(t)
        cx = sum(h.x for h in hs) / len(hs) - self.rest_cx
        lean = max(-self.LEAN_MAX, min(self.LEAN_MAX, (cx - px) * 0.5))
        # body_shift is for the over-the-shoulder camera, which rides along with her stance
        return {"heads": heads, "theta": theta, "bars": self.bars(t),
                "stance": feet, "lean": lean, "body_shift": (px, 0.0, 0.0)}


# ─────────────────────────────── finger pianos ───────────────────────────────
class FingerPianoPlayer:
    """Piano-style: each hand keeps a five-tine position that follows its notes. A note is PLUCKED:
    the finger comes down onto the tine tip, pushes it down, slides off the end toward the player at
    the note's onset, and lifts back; the tine follows the finger down, then rings. A real tine rings
    at hundreds of Hz - far beyond 30 fps - so the ring is drawn as a visible decaying wobble."""
    DESCEND, PRESS, SLIP, RETURN = 0.06, 0.06, 0.05, 0.18      # seconds: approach, push, slide off, lift back
    F_VIS = 9.0                                                  # Hz: readable wobble at 30 fps
    RING_GAIN = 2.0          # the ring is drawn at twice the real few-mm swing, so it reads at camera distance

    def __init__(self, key, notes):
        self.key = key
        self.tines = cp.fp_tines(key)
        self.byname = {n["midi"]: n for n in self.tines}
        self.midis = [n["midi"] for n in self.tines]
        self.nat = [n["midi"] for n in self.tines if not n["acc"]]
        lo, hi = self.midis[0], self.midis[-1]
        self.split = (lo + hi) // 2
        self.notes = [dict(n, m=fold(n["midi"], lo, hi)) for n in notes]
        K = self.K = cp.FP_SPEC[key][0]
        self.hover = 0.010 * min(K, 2.0)                     # finger height above an idle tine
        self.slip = 0.007 * K                                # how far the finger slides past the tip
        self.dmax = 0.004 * K
        self.tau_scale = 1.0 if K < 2 else 1.6               # the long bass tines ring longer
        self.window = self.DESCEND + self.PRESS
        self._plan()

    SPAN = 0.10                                              # widest chord one hand plucks at once (m)

    def _plan(self):
        """Fingering: per hand, a list of plucks (t0, hand_x, {digit: note}). Each single note goes to the
        finger that moves the hand least; a chord goes to adjacent fingers in pitch order, as wide as a
        hand spans (any further notes still ring, unfingered)."""
        tx = {n["midi"]: n["x"] for n in self.tines}
        dx = cp.FP_DIGIT_X
        nat = [n for n in self.tines if not n["acc"]]
        self.plan = {"L": [], "R": []}
        hand = {"L": nat[9]["x"], "R": nat[18]["x"]}
        i = 0
        while i < len(self.notes):
            chord = [self.notes[i]]
            while i + len(chord) < len(self.notes) and self.notes[i + len(chord)]["t0"] - self.notes[i]["t0"] < 0.03:
                chord.append(self.notes[i + len(chord)])
            i += len(chord)
            for side in ("L", "R"):
                ns = sorted({n["m"]: n for n in chord if (n["m"] < self.split) == (side == "L")}.values(), key=lambda n: n["m"])
                if not ns:
                    continue
                sgn = 1.0 if side == "R" else -1.0
                while len(ns) > 1 and abs(tx[ns[-1]["m"]] - tx[ns[0]["m"]]) > self.SPAN:
                    ns = ns[1:] if side == "L" else ns[:-1]       # keep the notes nearest the hand's centre
                ns = ns[:4]
                if self.K >= 2 and len(ns) > 1:                  # bass tines are 3x apart and the sharps sit 6.6 cm back:
                    keep = ns[-1] if side == "L" else ns[0]      # a hand holds two neighbouring tines in one row at most
                    row = self.byname[keep["m"]]["acc"]
                    ns = [n for n in ns if self.byname[n["m"]]["acc"] == row
                          and abs(tx[n["m"]] - tx[keep["m"]]) <= 0.05][:2]
                if len(ns) == 1:
                    x = tx[ns[0]["m"]]
                    fingers_ok = range(3) if self.K >= 2 else range(4)   # no pinky for a deep bass pluck
                    j = min(fingers_ok, key=lambda j: abs((x - sgn * dx[j]) - hand[side]) + (0.02 if j == 3 else 0.0))
                    fingers = {j: ns[0]}
                else:                                        # adjacent fingers, index at the low end (R) / high end (L)
                    order = ns if side == "R" else list(reversed(ns))
                    fingers = {j: n for j, n in enumerate(order)}
                hx = sum(tx[n["m"]] - sgn * dx[j] for j, n in fingers.items()) / len(fingers)
                hand[side] = hx
                self.plan[side].append((chord[0]["t0"], hx, fingers))

    def _hand(self, side, t):
        """(hand_x, active digits) at time t: plucks under way, and the hand easing to the next one."""
        pl = self.plan[side]
        digits = {}
        prev = nxt = None
        live = [p for p in pl if p[0] - self.window <= t <= p[0] + self.RETURN]
        if live:                                             # in a fast run the next pluck starts before the last lifts off:
            lead = live[-1]                                  # the newest one sets the hand, a finger from an earlier
            for p in live:                                   # pluck stays only if the hand has not moved from it
                if abs(p[1] - lead[1]) > 0.012:
                    continue
                for j, n in p[2].items():
                    dy, dz, ride = self.gesture(n, t)
                    digits[j] = {"m": n["m"], "dy": dy, "dz": dz, "ride": ride}
        for p in pl:
            if p[0] - self.window <= t:
                prev = p
            elif nxt is None:
                nxt = p
        if prev is None:
            return (nxt[1] if nxt else None), digits
        hx = prev[1]
        if nxt:                                              # glide toward the next pluck before it starts
            t_leave = max(prev[0] + self.RETURN * 0.5, nxt[0] - self.window - 0.35)
            t_arrive = nxt[0] - self.window
            if t > t_leave and t_arrive > t_leave:
                u = min(1.0, (t - t_leave) / (t_arrive - t_leave))
                hx = hx + (nxt[1] - hx) * u * u * (3 - 2 * u)
        return hx, digits

    def depth(self, m):
        """How far a pluck pushes this tine's tip down: longer tines bend further."""
        return min(max(0.07 * self.byname[m]["L"], 0.0025), self.dmax)

    def bend(self, n, t):
        u = t - n["t0"]
        D = self.depth(n["m"])
        if -self.PRESS <= u < 0:                             # finger pushing the tip down
            return D * (u + self.PRESS) / self.PRESS
        if u >= 0:                                           # released: decaying ring
            if u > 5 * self.tau(n):
                return 0.0
            return self.RING_GAIN * D * self.ring(n, t) * math.cos(2 * math.pi * self.F_VIS * u)
        return 0.0

    def tau(self, n):
        return min(max(n["dur"], 0.3), 1.2) * self.tau_scale

    def ring(self, n, t):
        """0..1: how loudly the tine is still ringing (drives the vibration and the glow)."""
        u = t - n["t0"]
        return math.exp(-u / self.tau(n)) if u >= 0 else 0.0

    def gesture(self, n, t):
        """(dy, dz, ride) of the plucking fingertip relative to its tine tip."""
        u = t - n["t0"]
        sm = lambda x: max(0.0, min(1.0, x)) ** 2 * (3 - 2 * max(0.0, min(1.0, x)))
        if u < -self.PRESS:                                  # coming down onto the tip
            return 0.0, self.hover * (1 - sm((u + self.window) / self.DESCEND)), False
        if u < 0:                                            # pressing: rides the bending tip
            return 0.0, 0.0, True
        if u < self.SLIP:                                    # slides off the end toward the player
            s = sm(u / self.SLIP)
            return -self.slip * s, -self.depth(n["m"]) * 0.6 * s, False
        s = sm((u - self.SLIP) / (self.RETURN - self.SLIP))  # lifts back over the tine
        return -self.slip * (1 - s), -self.depth(n["m"]) * 0.6 * (1 - s) + self.hover * s, False

    def state(self, t):
        # every tine still moving: pressed by a finger or ringing after release
        bends, glow = {}, {}
        for n in self.notes:
            if n["t0"] - self.PRESS > t:
                break
            b = self.bend(n, t)
            if b and abs(b) > abs(bends.get(n["m"], 0.0)):
                bends[n["m"]] = b
            g = self.ring(n, t) * n["lvl"]
            if g > 0.02 and g > glow.get(n["m"], 0.0):
                glow[n["m"]] = g
        st = {"bend": bends, "glow": glow, "hover": self.hover}
        for side in ("L", "R"):
            hx, digits = self._hand(side, t)
            st[side] = {"digits": digits} if hx is None else {"x": hx, "digits": digits}
        return st


# ─────────────────────────────── grand piano ───────────────────────────────
class PianoPlayer:
    """Two hands on 88 keys. Notes below middle C go to the left hand, the rest to the right; a chord's
    notes go to adjacent fingers in pitch order (the thumb and little finger for a wide stretch), a
    single note to the finger that moves the hand least. A finger drops onto its key just before the
    onset, takes the key down with it, holds while the note sounds (up to HOLD_MAX) and lifts; the hand
    glides along the keyboard between chords with the knuckles at one height, as a pianist's does."""
    DESCEND, PRESS, RELEASE = 0.05, 0.03, 0.07   # seconds: finger down to the key, key going down, key coming up
    HOLD_MAX = 1.2                               # a long note is held this long at most (then the finger rests on it)
    HOVER = 0.012                                # finger height over an idle key
    SPLIT = 60                                   # middle C: below it the left hand
    SPAN = 0.17                                  # a hand's reach between its thumb and little finger (an octave)
    CHORD = 0.03                                 # onsets this close are one chord
    # Hands to the lap (concert_human.py; the puppet ignores it): whenever nothing has sounded for AWAY_GAP
    # seconds - before the first note, between a recital's pieces, after the last note - the hands leave
    # AWAY_AFTER s after the last note stops, take AWAY_MOVE s to get there, and are back over the keys
    # AWAY_BEFORE s before the next note's finger comes down.
    AWAY_GAP, AWAY_AFTER, AWAY_MOVE, AWAY_BEFORE = 4.0, 0.45, 1.1, 0.35

    def __init__(self, key, notes):
        self.key = key
        self.notes = [dict(n, m=min(max(n["midi"], cp.PIANO_LOW), cp.PIANO_HIGH)) for n in notes]
        self.window = self.DESCEND + self.PRESS
        self._plan()
        self._away_plan()
        self._pedal_plan()

    def _away_plan(self):
        """[(a, b)]: the silences of AWAY_GAP or more, from the end of one note's sound to the next onset
        (-inf before the first note, +inf after the last)."""
        self.rests, end = [], -math.inf
        for n in sorted(self.notes, key=lambda n: n["t0"]):
            if n["t0"] - end >= self.AWAY_GAP:
                self.rests.append((end, n["t0"]))
            end = max(end, n["t0"] + n["dur"])
        self.rests.append((end, math.inf))

    # The pedals (concert_human.py puts the feet on them; the puppet has none). Neither is in the sound -
    # WreckingCrew_v2 renders these pieces without pedal - so they follow the music, sparingly:
    # * sustain (right foot): down through a legato stretch - one where, over LEGATO_WINDOW seconds, the
    #   notes are mostly long (median length LEGATO_NOTE or more) and the sound never stops - and up in quick
    #   or detached playing. It goes down just after the stretch's first note and comes up as its last note
    #   ends; held at least PEDAL_MIN_DOWN, and a lift shorter than PEDAL_MIN_UP is not made. No pedal changes
    #   within a stretch: a foot pumping at every chord would pull the eye from the hands.
    # * una corda (left foot): onto the left pedal for one of the quietest notes of a piece (the lowest p4
    #   --velocity_random gave it), for SOFT_SHARE of them chosen at random, from just before the note to
    #   SOFT_HOLD after it; presses closer together than SOFT_MERGE are one.
    LEGATO_WINDOW, LEGATO_NOTE, PEDAL_MIN_DOWN, PEDAL_MIN_UP = 2.0, 0.42, 3.0, 2.0
    SOFT_SHARE, SOFT_HOLD, SOFT_MERGE, SOFT_SEED = 0.10, 1.2, 2.0, 5
    PEDAL_MOVE = 0.15                                   # seconds for a foot to take a pedal down or let it up

    def _pedal_plan(self):
        import random
        ns = sorted(self.notes, key=lambda n: n["t0"])
        # the sections between the rests (a recital's pieces): sounding without a break
        sections, prev_end = [], None
        for a, b in self.rests:
            if prev_end is not None:
                sections.append((prev_end, a))
            prev_end = b
        self.sustain, self.soft = [], []
        for s0, s1 in sections:
            sec = [n for n in ns if s0 <= n["t0"] < s1]
            if not sec:
                continue
            # sustain: sample the section every quarter second
            legato = []
            t = s0
            while t < s1:
                w = [n for n in sec if t - self.LEGATO_WINDOW / 2 <= n["t0"] < t + self.LEGATO_WINDOW / 2]
                durs = sorted(n["dur"] for n in w)
                legato.append((t, bool(durs) and durs[len(durs) // 2] >= self.LEGATO_NOTE))
                t += 0.25
            runs, start = [], None
            for t, on in legato + [(s1, False)]:
                if on and start is None:
                    start = t
                elif not on and start is not None:
                    runs.append([start, t]); start = None
            merged = []
            for r in runs:                                   # short lifts are not made
                if merged and r[0] - merged[-1][1] < self.PEDAL_MIN_UP:
                    merged[-1][1] = r[1]
                else:
                    merged.append(r)
            for a, b in merged:
                if b - a < self.PEDAL_MIN_DOWN:
                    continue
                first = next((n["t0"] for n in sec if n["t0"] >= a - 1e-6), a)
                last = max((n["t0"] + n["dur"] for n in sec if n["t0"] < b), default=b)
                self.sustain.append((first + 0.08, min(last, s1)))
            # una corda: a share of the section's quietest notes
            quiet = min(n["vel"] for n in sec)
            pick = random.Random(self.SOFT_SEED * 1000 + int(s0 * 10))
            for n in sec:
                if n["vel"] <= quiet + 1e-6 and pick.random() < self.SOFT_SHARE:
                    a, b = n["t0"] - self.PEDAL_MOVE - 0.10, n["t0"] + max(n["dur"], self.SOFT_HOLD)
                    if self.soft and a - self.soft[-1][1] < self.SOFT_MERGE:
                        self.soft[-1] = (self.soft[-1][0], b)
                    else:
                        self.soft.append((a, b))

    def pedals(self, t):
        """{"sustain": 0..1, "soft": 0..1}: how far down each pedal is at t."""
        def level(spans):
            m = self.PEDAL_MOVE
            for a, b in spans:
                if a - m <= t <= b + m:
                    u = min((t - (a - m)) / m, ((b + m) - t) / m, 1.0)
                    return u * u * (3 - 2 * u)
            return 0.0
        return {"sustain": level(self.sustain), "soft": level(self.soft)}

    def away(self, t):
        """0 at the keys .. 1 in the lap."""
        sm = lambda u: 0.0 if u <= 0 else 1.0 if u >= 1 else u * u * (3 - 2 * u)
        w = 0.0
        for a, b in self.rests:
            up = sm((t - a - self.AWAY_AFTER) / self.AWAY_MOVE) if a > -math.inf else 1.0
            back = sm((b - self.window - self.AWAY_BEFORE - t) / self.AWAY_MOVE) if b < math.inf else 1.0
            w = max(w, min(up, back))
        return w

    def _fingers(self, side, ns):
        """{digit: note} for a hand's notes of one chord (ascending), at most five."""
        kx = cp.piano_key_x
        ns = sorted({n["m"]: n for n in ns}.values(), key=lambda n: n["m"])
        while len(ns) > 1 and kx(ns[-1]["m"]) - kx(ns[0]["m"]) > self.SPAN:
            ns = ns[1:] if side == "L" else ns[:-1]         # beyond the reach: keep the notes nearest the thumb
        ns = ns[:5]
        order = ns if side == "R" else list(reversed(ns))    # from the thumb outward
        if len(order) == 1:
            return None
        if len(order) == 2 and kx(ns[-1]["m"]) - kx(ns[0]["m"]) > 0.10:
            return {4: order[0], 3: order[1]}                 # thumb and little finger
        digits = [4, 0, 1, 2, 3] if len(order) == 5 else [4, 0, 1, 2][:len(order)] if len(order) <= 2 else [4, 0, 1, 2, 3][:len(order)]
        if len(order) == 2:
            digits = [4, 1]                                   # a third: thumb and middle finger
        return {d: n for d, n in zip(digits, order)}

    def _plan(self):
        kx = cp.piano_key_x
        dx = cp.PIANO_DIGIT_X
        self.plan = {"L": [], "R": []}
        hand = {"L": kx(55), "R": kx(67)}
        i = 0
        while i < len(self.notes):
            chord = [self.notes[i]]
            while i + len(chord) < len(self.notes) and self.notes[i + len(chord)]["t0"] - self.notes[i]["t0"] < self.CHORD:
                chord.append(self.notes[i + len(chord)])
            i += len(chord)
            for side in ("L", "R"):
                ns = [n for n in chord if (n["m"] < self.SPLIT) == (side == "L")]
                if not ns:
                    continue
                sgn = 1.0 if side == "R" else -1.0
                fingers = self._fingers(side, ns)
                if fingers is None:
                    n = ns[0]
                    x = kx(n["m"])
                    # the finger that keeps the hand where it is; the thumb only for a note on the hand's inner side
                    cands = [(abs((x - sgn * dx[j]) - hand[side]) + (0.015 if j in (3, 4) else 0.0), j) for j in range(5)]
                    j = min(cands)[1]
                    fingers = {j: n}
                hx = sum(kx(n["m"]) - sgn * dx[j] for j, n in fingers.items()) / len(fingers)
                hand[side] = hx
                # depth and height: the knuckles a little behind and above the fingertips, so the hand comes
                # in toward the fallboard and up for the black keys and the fingertips land ahead of the knuckles
                spots = [cp.piano_key_spot(n["m"]) for n in fingers.values()]
                hy = sum(v.y for v in spots) / len(spots) - cp.PIANO_KC_BACK
                hz = sum(v.z for v in spots) / len(spots)
                self.plan[side].append((chord[0]["t0"], hx, fingers, hy, hz))

    def gesture(self, n, t):
        """(height above the key, how far the key is down) for a note's finger at time t."""
        u = t - n["t0"]
        hold = min(n["dur"], self.HOLD_MAX)
        if u < -self.window:
            return self.HOVER, 0.0
        if u < -self.PRESS:                                   # coming down onto the key
            v = (u + self.window) / self.DESCEND
            return self.HOVER * (1.0 - v), 0.0
        if u < 0:                                             # taking the key down
            return 0.0, (u + self.PRESS) / self.PRESS
        if u < hold:
            return 0.0, 1.0
        if u < hold + self.RELEASE:                           # the key comes back up under the finger, which lifts
            v = (u - hold) / self.RELEASE
            return self.HOVER * v, 1.0 - v
        return self.HOVER, 0.0

    def _hand(self, side, t):
        pl = self.plan[side]
        digits = {}
        live = [p for p in pl if p[0] - self.window <= t <= p[0] + self.HOLD_MAX + self.RELEASE]
        if live:
            lead = live[-1]
            for p in live:
                if abs(p[1] - lead[1]) > 0.02:
                    continue
                for j, n in p[2].items():
                    dz, press = self.gesture(n, t)
                    if dz >= self.HOVER and press <= 0.0 and p is not lead:
                        continue
                    digits[j] = {"m": n["m"], "dz": dz, "press": press, "age": t - n["t0"]}   # age: for concert_human.py
        prev = nxt = None
        for p in pl:
            if p[0] - self.window <= t:
                prev = p
            elif nxt is None:
                nxt = p
        at = lambda p: (p[1], p[3], p[4])                      # the hand's x along the keys, its depth, its height
        if prev is None:
            return (at(nxt) if nxt else None), digits
        h = at(prev)
        if nxt:
            t_leave = max(prev[0] + 0.08, nxt[0] - self.window - 0.30)
            t_arrive = nxt[0] - self.window
            if t > t_leave and t_arrive > t_leave:
                u = min(1.0, (t - t_leave) / (t_arrive - t_leave))
                e = u * u * (3 - 2 * u)
                h = tuple(a + (b - a) * e for a, b in zip(h, at(nxt)))
        return h, digits

    def state(self, t):
        # Memoised: the human pianist (concert_human.py) looks at the moments around each frame, so playing
        # through, each moment is asked for five times. The state is a pure function of t; nobody changes it.
        memo = self.__dict__.setdefault("_memo", {})
        k = round(t * 48000)
        if k in memo:
            return memo[k]
        st = self._state(t)
        memo[k] = st
        if len(memo) > 96:
            del memo[next(iter(memo))]
        return st

    def _state(self, t):
        dips = {}
        for n in self.notes:
            if n["t0"] - self.window > t:
                break
            _dz, press = self.gesture(n, t)
            if press > dips.get(n["m"], 0.0):
                dips[n["m"]] = press
        st = {"dips": dips}
        for side in ("L", "R"):
            h, digits = self._hand(side, t)
            st[side] = {"digits": digits} if h is None else {"x": h[0], "y": h[1], "z": h[2], "digits": digits,
                                                             "glide": self._glide(side, t)}
        st["at"] = lambda dt: self.state(t + dt)             # the state a little earlier or later (concert_human.py)
        st["t"] = t
        st["away"] = self.away(t)
        st["pedals"] = self.pedals(t)
        return st

    # Between fast notes the plan moves a hand in a frame or two (it leaves 0.08 s after one onset and is
    # there 0.08 s before the next): 18 cm in two frames in the F-sharp fugue. The puppet's hand, a few
    # tubes, gets away with it; a real hand (concert_human.py) reads as teleporting. "glide" is the same
    # path averaged over five frames around t, weighted to the middle: the leap takes five frames, and it
    # is still a function of t alone. The puppet ignores it.
    GLIDE = ((-2, 1.0), (-1, 2.0), (0, 3.0), (1, 2.0), (2, 1.0))      # (frames from t, weight)

    def _glide(self, side, t):
        acc, wsum = [0.0, 0.0, 0.0], 0.0
        for k, w in self.GLIDE:
            h = self._hand(side, t + k / FPS)[0]
            if h is not None:
                acc = [a + w * v for a, v in zip(acc, h)]
                wsum += w
        return tuple(a / wsum for a in acc)


# ─────────────────────────────── strings ───────────────────────────────
OPEN = {"Violin": [55, 62, 69, 76], "Viola": [48, 55, 62, 69], "Cello": [36, 43, 50, 57],
        "Double Bass": [24, 31, 38, 45],      # a violone in fifths, an octave under the cello: the part goes to C1
        "Baritone Flying V": [35, 40, 45, 50, 54, 59]}
SCALE_LEN = {"Violin": 0.328, "Viola": 0.328, "Cello": 0.690}        # in each rig's own units (viola rig is scaled 1.15)


def string_for(opens, midi):
    """The highest string whose open pitch is at or below the note: the lowest position on the fingerboard."""
    s = 0
    for i, o in enumerate(opens):
        if midi >= o:
            s = i
    return s


def stop_distance(scale, semis):
    """Distance from the nut of a stop `semis` equal-tempered semitones above the open string."""
    return scale * (1 - 2 ** (-semis / 12)) if semis > 0 else 0.0


# Visible string vibration. A real string swings hundreds of times a second - far beyond 30 fps - so it
# is drawn as a quick shimmer (a different rate per string so neighbours do not move in step), with an
# amplitude a little larger than life so it reads on camera: bowed strings sustain while the bow moves,
# plucked ones (pizzicato, guitar) ring down.
STRING_AMP = {"Violin": 0.0024, "Viola": 0.0024, "Cello": 0.0040, "Baritone Flying V": 0.0030}

# Left-hand fingering for the bowed strings, planned over the whole part (a Viterbi pass, BowedPlayer
# _plan_fingering). A hand POSITION is the semitone above the open string under the first finger; from
# there each finger reaches the semitones in FINGER_OF (violin and viola: whole-tone hand frame, with an
# extension back; cello: a half step per finger). Each note goes on a (string, position) that keeps the
# hand where it is, crosses few strings, avoids open strings and stays low on the neck where it can - so
# a run up the E string climbs through the positions the way a player shifts, instead of every note being
# played in first position on the highest string that reaches it.
FINGER_OF = {"violin": {-1: 0, 0: 0, 1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3},
             "cello": {-1: 0, 0: 0, 1: 1, 2: 2, 3: 3, 4: 3}}
# Where each finger sits in a position (semitones above the position's first-finger note). The hand is
# placed over these four spots and stays there while the notes stay within reach: the fingers do the
# work, and the hand moves only when the planned position changes - as string players are taught.
HAND_SPOTS = {"violin": (0, 2, 4, 5), "cello": (0, 1, 2, 3)}
POS_MAX = {"Violin": 13, "Viola": 13, "Cello": 10}      # highest position (semitones) the hand goes to
STOP_MAX = 29                                           # highest stop: the end of the fingerboard (semitones)
# First position puts the first finger 2 semitones up (a whole step); a shift costs more the farther it
# goes (squared, so a run climbs through 3rd, 5th, 7th position rather than leaping), less after a rest.
FIRST_POS = 2
# Fingers (2026-10-09, at the user's request): a single stopped note goes under the index finger where it
# can, then the middle, then the ring; the little finger only takes a note that would otherwise need a
# shift (its cost stays below the cheapest shift, 1.44), never to land one. A double stop is planned with
# both of its notes (a position where they fall under index and middle is cheapest), not its top note alone.
FING_COST = dict(shift=1.2, shift_sq=0.24, cross=0.15, open=0.35, high=0.03, rest_relax=0.35,
                 finger=(0.0, 0.30, 0.55, 1.10),
                 shift_onto_4=0.4, double_miss=1.5)
STRING_HZ = (11.3, 13.1, 14.7, 12.2, 15.9, 10.4)


def string_disp(key, s, amp, t):
    return amp * math.cos(2 * math.pi * STRING_HZ[s % 6] * t + 1.3 * s)


class BowedPlayer:
    def __init__(self, key, notes):
        self.key = key
        self.notes = notes
        self.opens = OPEN[key]
        # bow direction alternates note by note; position integrates speed
        self.plan = []
        pos, direction = 0.20, 1
        t_prev = notes[0]["t0"] if notes else 0.0
        for n in notes:
            if n["art"] == "pizz":
                self.plan.append((n, 0.12, 0.12)); continue
            travel = min(0.50, max(0.10, n["dur"] * (0.45 if n["art"] == "arco" else 0.9)))
            if n["art"] == "martele":
                travel = min(travel, 0.18)
            start = pos
            end = pos + direction * travel
            if end > 0.65 or end < 0.08:
                direction = -direction; end = pos + direction * travel
            end = max(0.08, min(0.65, end))
            self.plan.append((n, start, end)); pos, direction = end, -direction
        self.assign = self._plan_fingering()

    def _plan_fingering(self):
        """{id(note): (string, semitones above the open string, finger or None, position)} for every note:
        a Viterbi pass over the part's onsets (chords: their top note), then each chord's other notes on
        other strings within the same hand position."""
        fmap = FINGER_OF["cello" if cp.kind(self.key) == "Cello" else "violin"]
        pmax, C = POS_MAX[self.key], FING_COST
        groups = []
        for n in sorted(self.notes, key=lambda n: (n["t0"], -n["midi"])):
            if groups and n["t0"] - groups[-1][0] < 0.03:
                groups[-1][1].append(n)
            else:
                groups.append((n["t0"], [n]))

        def second(s, P, midi):
            """Cheapest place for a double stop's other note on another string in position P: (cost, string)."""
            best = (C["double_miss"], None)
            for s2, o in enumerate(self.opens):
                k2 = midi - o
                if s2 == s or k2 < 0:
                    continue
                if k2 == 0:
                    best = min(best, (C["open"], s2))
                elif (k2 - P) in fmap:
                    best = min(best, (C["finger"][fmap[k2 - P]], s2))
            return best

        def cands(midi, other=None):
            out = []
            for s, o in enumerate(self.opens):
                k = midi - o
                if k < 0 or k > STOP_MAX:
                    continue
                high = lambda P: C["high"] * max(0, P - FIRST_POS)
                if k == 0:                                     # open: the hand may be anywhere
                    out += [(s, P, 0, None, C["open"] + high(P)) for P in range(1, pmax + 1)]
                else:
                    for P in range(max(1, k - max(fmap)), min(pmax, k - min(fmap)) + 1):
                        if (k - P) in fmap:
                            f = fmap[k - P]
                            out.append((s, P, k, f, high(P) + C["finger"][f]))
            if other is not None:                              # a double stop: add the other note's finger
                out = [(s, P, k, f, c + second(s, P, other)[0]) for s, P, k, f, c in out]
            return out

        layers, back = [], []
        for gi, (t0, ns) in enumerate(groups):
            cs_ = cands(ns[0]["midi"], ns[1]["midi"] if len(ns) > 1 else None)
            if not cs_:                                        # out of range: the old rule, first position
                s = string_for(self.opens, ns[0]["midi"]); k = max(0, ns[0]["midi"] - self.opens[s])
                cs_ = [(s, max(1, min(pmax, k)), k, min(3, max(0, (k - 1) // 2)) if k else None, 9.0)]
            relax = C["rest_relax"] if gi and t0 - groups[gi - 1][0] > 0.6 else 1.0
            costs, bp = [], []
            for c in cs_:
                if not layers:
                    costs.append(c[4]); bp.append(-1); continue
                best, arg = 1e18, -1
                for j, (pc, pcost) in enumerate(zip(layers[-1][0], layers[-1][1])):
                    shift = 0.0 if pc[1] == c[1] else relax * (C["shift"] + C["shift_sq"] * (pc[1] - c[1]) ** 2
                                                               + (C["shift_onto_4"] if c[3] == 3 else 0.0))
                    v = pcost + shift + C["cross"] * abs(pc[0] - c[0])
                    if v < best:
                        best, arg = v, j
                costs.append(best + c[4]); bp.append(arg)
            layers.append((cs_, costs)); back.append(bp)
        assign = {}
        j = min(range(len(layers[-1][1])), key=lambda i: layers[-1][1][i]) if layers else -1
        for gi in range(len(layers) - 1, -1, -1):
            s, P, k, f, _c = layers[gi][0][j]
            ns = groups[gi][1]
            assign[id(ns[0])] = (s, k, f, P)
            used = {s}
            for n in ns[1:2]:                                  # a double stop: another string, same position
                _c, s2 = second(s, P, n["midi"])
                if s2 is not None:
                    k2 = n["midi"] - self.opens[s2]
                    assign[id(n)] = (s2, k2, None if k2 == 0 else fmap[k2 - P], P); used.add(s2)
            j = back[gi][j]
        return assign

    def _fingering(self, notes):
        """Up to two sounding notes -> [(string, stop distance, finger or None for open)], from the planned
        fingering (_plan_fingering). Two notes wanting one finger: the higher keeps it, the other moves to
        the next finger along the neck."""
        L = SCALE_LEN[self.key]
        out, used_f = [], set()
        for n in sorted(notes, key=lambda n: -n["midi"])[:2]:
            a = self.assign.get(id(n))
            if a is None:                                     # a chord's lower note left without a place in the
                s = string_for(self.opens, n["midi"])          # position (and outlasting the top note): first
                k = max(0, n["midi"] - self.opens[s])          # position on the highest string that reaches it
                a = (s, k, min(3, max(0, (k - 1) // 2)) if k else None, FIRST_POS)
            if any(o[0] == a[0] for o in out):
                continue
            s, k, f, _P = a
            if f is not None:
                while f in used_f and f < 3:
                    f += 1
                if f in used_f:
                    continue
                used_f.add(f)
            out.append([s, stop_distance(L, k), f])
        return out

    # Nothing to play for BOW_REST_GAP s or longer: the bow comes down to the player's side BOW_AFTER s
    # after the last note (taking BOW_MOVE s) and is back on the string BOW_BEFORE s before the next.
    BOW_AFTER, BOW_MOVE, BOW_BEFORE = 0.9, 1.3, 0.7

    def bow_rest(self, t):
        if BOW_REST_GAP <= 0:
            return 0.0
        if not hasattr(self, "_spans"):
            self._spans = []
            for n in sorted(self.notes, key=lambda n: n["t0"]):
                if self._spans and n["t0"] - self._spans[-1][1] < BOW_REST_GAP:
                    self._spans[-1][1] = max(self._spans[-1][1], n["t1"])
                else:
                    self._spans.append([n["t0"], n["t1"]])
            self._starts = [s[0] for s in self._spans]
        ss = lambda x: 0.0 if x <= 0 else 1.0 if x >= 1 else x * x * (3 - 2 * x)
        i = bisect.bisect_right(self._starts, t) - 1
        if i >= 0 and t < self._spans[i][1]:
            return 0.0
        down = 1.0 if i < 0 else ss((t - self._spans[i][1] - self.BOW_AFTER) / self.BOW_MOVE)
        nxt = self._starts[i + 1] if i + 1 < len(self._starts) else None
        up = 1.0 if nxt is None else ss((nxt - self.BOW_BEFORE - t) / self.BOW_MOVE)
        return min(down, up)

    def state(self, t):
        cur = [p for p in self.plan if p[0]["t0"] <= t < p[0]["t1"] + 0.05]
        st = {"bow_rest": self.bow_rest(t)}
        if cur:
            n, a, b = cur[-1]
            u = min(1.0, (t - n["t0"]) / max(n["dur"], 1e-3))
            st["frog_dist"] = a + (b - a) * u
            fing = self._fingering([p[0] for p in cur])
            st["bow_string"] = sum(o[0] for o in fing) / len(fing)
        else:
            prev = last_onset([p[0] for p in self.plan], t)
            if prev is not None:
                pl = [p for p in self.plan if p[0] is prev][0]
                st["frog_dist"] = pl[2]
        # The left hand sits over its four spots in the planned position (of the sounding note, or the last
        # one through a rest) and stays there: a finger presses for each note, the others hover over their
        # own spots, and the hand moves along the neck only when the position changes.
        ref = [p[0] for p in cur] if cur else [n for n in [last_onset([p[0] for p in self.plan], t)] if n]
        a = self.assign.get(id(max(ref, key=lambda n: n["midi"]))) if ref else None
        if a is not None:
            L = SCALE_LEN[self.key]
            fb = 0.270 * L / 0.328 if cp.kind(self.key) != "Cello" else 0.58
            spots = [min(fb, stop_distance(L, a[3] + o)) for o in HAND_SPOTS["cello" if cp.kind(self.key) == "Cello" else "violin"]]
            st["hand_d"] = sum(spots) / 4
            st["shift"] = max(0.0, spots[0] - stop_distance(L, FIRST_POS))
            stops = [(spots[i], a[0], 0.012) for i in range(4)]
            if cur:
                for s, d, fi in fing:
                    if d > 0 and fi is not None:
                        stops[fi] = (d, s, 0.0)                    # a finger ON the string for each note
            st["stops"] = stops
        # the string that is sounding (or ringing on after its note): stopped where the finger is, vibrating
        notes = [p[0] for p in cur] if cur else [n for n in [last_onset([p[0] for p in self.plan], t)] if n]
        if notes:
            fing = self._fingering(notes)
            strings = {}
            for n in sorted(notes, key=lambda n: -n["midi"])[:2]:
                match = [o for o in fing if abs(stop_distance(SCALE_LEN[self.key], n["midi"] - self.opens[o[0]]) - o[1]) < 1e-9]
                if not match:
                    continue
                s, d, _f = match[0]
                u = t - n["t0"]
                A = STRING_AMP[self.key] * (0.4 + 0.6 * n["lvl"])
                if n["art"] == "pizz":
                    amp = 1.3 * A * math.exp(-u / 0.35)
                elif n["art"] == "martele":
                    amp = A * (0.7 + 0.6 * math.exp(-u / 0.12)) * min(1.0, u / 0.03)
                else:
                    amp = A * min(1.0, u / 0.06)
                if t > n["t1"] and n["art"] != "pizz":           # bow lifted: the string rings down quickly
                    amp *= math.exp(-(t - n["t1"]) / 0.10)
                d = d if cur else 0.0
                if amp > 1e-5 or d > 0:
                    strings[s] = {"d": d, "disp": string_disp(self.key, s, amp, t) if amp > 1e-5 else 0.0}
            if strings:
                st["strings"] = strings
        return st


class GuitarPlayer:
    tempo = None                      # set by Performance: beats per minute of the piece

    def __init__(self, notes):
        self.notes = notes
        self.onsets = [n["t0"] for n in notes]

    def groove(self, t):
        """Carol Kaye in the pocket: a sway from the hips across each two beats and a nod on every beat,
        while he is playing; still when he is not."""
        if not self.tempo:
            return (0.0, 0.0)
        import bisect
        i = bisect.bisect_right(self.onsets, t + 0.3)
        recent = [n for n in self.notes[max(0, i - 40):i] if n["t0"] <= t + 0.3]
        last_end = max((n["t1"] for n in recent), default=-9.0)
        nxt = self.onsets[i] if i < len(self.onsets) else 1e9
        e_out = max(0.0, min(1.0, 1.0 - (t - last_end - 0.4) / 1.2)) if t > last_end else 1.0
        e_in = max(0.0, min(1.0, 1.0 - (nxt - t - 0.3) / 0.6)) if not recent else 1.0
        e = min(1.0, max(e_out if recent else 0.0, e_in))
        e = e * e * (3 - 2 * e)
        beat = t * self.tempo / 60.0
        roll = math.radians(3.0) * math.sin(math.pi * beat)
        nod = math.radians(2.5) * max(0.0, math.cos(2 * math.pi * beat)) ** 3
        return (roll * e, nod * e)

    # The fretting hand, planned over the whole part (2026-12-15, at the user's request). Every note is
    # STOPPED: it goes on the highest string that can stop it (the lowest fret that plays it; a note that
    # is an open string's own pitch goes at the 4th or 5th fret of the string below), so the hand stays
    # low on the neck. The hand sits in a POSITION - the fret under the index finger - with a finger over
    # each of four frets, and the finger over the note's fret presses its string (the little finger also
    # stretches one fret further); the hand moves along the neck only when a note lies outside that reach. A chord has a finger on each of its strings.
    # Only the lowest string's own open pitch has no stop, and notes below it are fingered an octave up.
    KEY = "Baritone Flying V"
    FRETS = 22
    REACH = 4                         # frets above the index finger the little finger reaches (a stretch of one)
    HOVER = 0.005                     # a finger waiting over its fret: this far off the string (m)
    WAIT_STRING = 3.5                 # the highest string a waiting finger hovers over (5 = the top string)
    MOVE, LAND = 0.16, 0.03           # a finger sets off this long before its note and is down this long before it (s)

    def _place(self, midi, used=()):
        """(string, fret) for a note: the highest free string that stops it; (0, 0) = the lowest string, open."""
        opens = OPEN[self.KEY]
        while midi < opens[0]:
            midi += 12
        while midi > opens[-1] + self.FRETS:
            midi -= 12
        for s in range(len(opens) - 1, -1, -1):
            k = midi - opens[s]
            if 1 <= k <= self.FRETS and s not in used:
                return s, k
        return (0, 0) if midi == opens[0] and 0 not in used else None

    def _plan(self):
        """self.groups: one per onset (notes starting together), each a dict with the hand's position P,
        the string the waiting fingers hover over, and press = {finger: (string, fret, note)}."""
        groups = []
        for n in sorted(self.notes, key=lambda n: (n["t0"], -n["midi"])):
            if groups and n["t0"] - groups[-1]["t0"] < 0.03:
                groups[-1]["notes"].append(n)
            else:
                groups.append(dict(t0=n["t0"], notes=[n]))
        P, ref = 1, 3
        for g in groups:
            placed, used, seen = [], set(), set()
            for n in g["notes"]:                               # highest note first: it gets its own best string
                if n["midi"] in seen:
                    continue
                seen.add(n["midi"])
                sk_ = self._place(n["midi"], used)
                if sk_ is not None:
                    used.add(sk_[0]); placed.append((sk_[0], sk_[1], n))
            stopped = [x for x in placed if x[1] > 0]
            if stopped:
                lo, hi = min(x[1] for x in stopped), max(x[1] for x in stopped)
                reach = self.REACH if len(stopped) == 1 else 3    # the stretch is for a single note, not a chord
                P = max(max(1, hi - reach), min(lo, P))        # stay put while the frets are within the hand
            press = {}
            for s, k, n in sorted(stopped, key=lambda x: (x[1], -x[0])):
                want = max(0, min(3, k - P))
                f = next((c for c in [want] + list(range(want + 1, 4)) + list(range(want - 1, -1, -1)) if c not in press), None)
                if f is not None:
                    press[f] = (s, k, n)
            if press:
                ref = sum(v[0] for v in press.values()) / len(press)
            g.update(P=P, ref=ref, press=press, open=[x for x in placed if x[1] == 0],
                     t1=max(n["t1"] for n in g["notes"]))
        self.groups = groups
        self.gstarts = [g["t0"] for g in groups]
        self.where = {id(n): (s, k) for g in groups for s, k, n in list(g["press"].values()) + g["open"]}

    def _fingers(self, g, t=None):
        """[(fret, string, lift)] for index..little finger in group g: pressing fingers on their notes (let
        go once the note has ended, when t is given), the others waiting over their own frets."""
        out = []
        for f in range(4):
            if f in g["press"]:
                s, k, n = g["press"][f]
                up = 0.0 if t is None or t < n["t1"] else self.HOVER * 0.5 * min(1.0, (t - n["t1"]) / 0.10)
                out.append((float(k), float(s), up))
            else:
                near = min(g["press"], key=lambda c: abs(c - f)) if g["press"] else None
                s = g["press"][near][0] if near is not None else g["ref"]
                # over the board, not out at its treble edge: a finger waiting beside one on the top string
                # hovers over the third and fourth strings (off the edge it read as a hand beside the neck)
                # ... and a fret apiece away from the pressing finger, so the hand closes up behind a stretch
                k = g["press"][near][1] + (f - near) if near is not None else g["P"] + f
                out.append((float(max(1, k)), min(float(s), self.WAIT_STRING), self.HOVER))
        return out

    def state(self, t):
        st = {"sway": self.groove(t)}
        if not hasattr(self, "groups"):
            self._plan()
        if not self.groups:
            return st
        i = bisect.bisect_right(self.gstarts, t) - 1
        if i < 0:                                              # before the first note: waiting over it
            cur = [(k, min(s, self.WAIT_STRING), self.HOVER) for k, s, _l in self._fingers(self.groups[0])]
            nxt, i_next = self._fingers(self.groups[0]), 0
        else:
            cur = self._fingers(self.groups[i], t)
            i_next = i + 1
            nxt = self._fingers(self.groups[i_next]) if i_next < len(self.groups) else None
        if nxt is not None:                                    # on the way to the next note, down just before it
            tn = self.gstarts[i_next]
            a = max(self.gstarts[i] + 0.02 if i >= 0 else -1e9, tn - self.MOVE)
            b = max(a + 1e-3, tn - self.LAND)
            w = max(0.0, min(1.0, (t - a) / (b - a))); w = w * w * (3 - 2 * w)
            if w > 0.0:
                mixed = []
                for (k0, s0, l0), (k1, s1, l1) in zip(cur, nxt):
                    moves = abs(k0 - k1) > 1e-6 or abs(s0 - s1) > 1e-6
                    hop = self.HOVER * math.sin(math.pi * w) if moves else 0.0     # lifted while it travels
                    mixed.append((k0 + (k1 - k0) * w, s0 + (s1 - s0) * w, l0 + (l1 - l0) * w + hop))
                cur = mixed
        st["stops"] = [(k, s) for k, s, _l in cur]
        st["lifts"] = [l for _k, _s, l in cur]
        if i >= 0:
            g = self.groups[i]
            u = min(1.0, (t - g["t0"]) / 0.09)
            a, b = (0.012, -0.012) if i % 2 == 0 else (-0.012, 0.012)
            st["pick_dy"] = a + (b - a) * u
            # Each picked string rings from its fret to the saddle, dying away (quickly once released): the
            # notes of this onset, and earlier ones still sounding on strings this onset does not use. Only
            # the length from the stop to the saddle vibrates - also while the note dies away after the
            # finger lets go (the stop stays the end of the vibrating length, just no longer held down).
            strings = {}
            for j in range(i, max(-1, i - 6), -1):
                for n in self.groups[j]["notes"]:
                    if id(n) not in self.where:
                        continue
                    s, k = self.where[id(n)]
                    if s in strings or (j < i and t >= n["t1"]):
                        continue
                    amp = STRING_AMP[self.KEY] * (0.4 + 0.6 * n["lvl"]) * math.exp(-(t - n["t0"]) / 0.9)
                    if t > n["t1"]:
                        amp *= math.exp(-(t - n["t1"]) / 0.12)
                    held = j == i and t < n["t1"] and any(v[2] is n for v in g["press"].values())
                    d = stop_distance(0.686, k) if k > 0 else 0.0
                    if amp > 1e-5 or (held and d > 0):
                        strings[s] = {"d": d, "press": held,
                                      "disp": string_disp(self.KEY, s, amp, t) if amp > 1e-5 else 0.0}
            if strings:
                st["strings"] = strings
        return st


# ─────────────────────────────── winds and brass ───────────────────────────────
# fingers down (0-6: LH index, middle, ring, RH index, middle, ring) for each semitone above the instrument's
# lowest all-fingers-down note, repeating each octave - a simplified chromatic chart
_WIND_DOWN = [6, 6, 5, 5, 4, 3, 3, 2, 2, 1, 1, 0]
_WIND_BASE = {"Flute": 62, "Clarinet": 55, "Oboe": 62, "Bassoon": 46}


class Breathing:
    """Wind and brass breathing: notes closer than PHRASE_GAP form a phrase; the player inhales just
    before it (up to half a second, less if the rest is short) and exhales steadily through it, then
    relaxes back to a resting breath. 0 = empty, 1 = full (the body's "Breath" shape key)."""
    PHRASE_GAP, REST, FULL, EMPTY = 0.35, cp.BREATH_REST, 1.0, 0.10

    def _phrases(self, notes):
        ph = []
        for n in sorted(notes, key=lambda n: n["t0"]):
            if ph and n["t0"] - ph[-1][1] < self.PHRASE_GAP:
                ph[-1][1] = max(ph[-1][1], n["t1"])
            else:
                ph.append([n["t0"], n["t1"]])
        return ph

    def _relaxed(self, t, prev_end):
        if prev_end is None:
            return self.REST
        return self.EMPTY + (self.REST - self.EMPTY) * min(1.0, max(0.0, t - prev_end) / 1.0)

    def breath(self, t):
        if not hasattr(self, "ph"):
            self.ph = self._phrases(self.notes)
        prev_end = None
        for s, e in self.ph:
            gap = s - (prev_end if prev_end is not None else -9.0)
            w = min(0.5, max(0.15, 0.8 * gap))
            if t < s - w:
                return self._relaxed(t, prev_end)
            if t < s:                                   # inhale
                base = self._relaxed(s - w, prev_end)
                u = (t - (s - w)) / w
                return base + (self.FULL - base) * u * u * (3 - 2 * u)
            if t < e:                                   # exhale through the phrase
                return self.FULL + (self.EMPTY - self.FULL) * (t - s) / max(e - s, 1e-3)
            prev_end = e
        return self._relaxed(t, prev_end)

    # Off the lips in a rest of at least LOWER_GAP s: down LOWER_AFTER s after the phrase ends (taking
    # LOWER_MOVE s), back up so it arrives LOWER_BEFORE s before the next phrase, ahead of the inhale.
    LOWER_GAP, LOWER_AFTER, LOWER_MOVE, LOWER_BEFORE = 1.6, 0.25, 0.6, 0.45

    def lowered(self, t):
        if not hasattr(self, "ph"):
            self.ph = self._phrases(self.notes)
        ss = lambda x: 0.0 if x <= 0 else 1.0 if x >= 1 else x * x * (3 - 2 * x)
        prev_end = None
        for s, e in self.ph + [[None, None]]:
            if s is None or t < s:
                if s is not None and prev_end is not None and s - prev_end < self.LOWER_GAP:
                    return 0.0
                down = 1.0 if prev_end is None else ss((t - prev_end - self.LOWER_AFTER) / self.LOWER_MOVE)
                up = 1.0 if s is None else ss((s - self.LOWER_BEFORE - t) / self.LOWER_MOVE)
                return min(down, up)
            if t < e:
                return 0.0
            prev_end = e
        return 0.0


class WindPlayer(Breathing):
    # A brief accented note shows: the bell swings up for it (the flute's foot), cp.BELL_LIFT degrees at
    # full strength. Brief: no longer than ACCENT_BRIEF s. Accented: at least ACCENT_LEVEL of the loudest
    # note the player has within ACCENT_NEAR s of it (the level follows the piece's dynamics, so a share
    # of the whole piece's loudest would leave the quiet passages without a gesture). At most one every
    # ACCENT_EVERY s, so a run of short notes is one gesture, not a tremor. The swing starts ACCENT_LEAD s
    # before the note, peaks on it and settles over ACCENT_FALL s.
    ACCENT_BRIEF, ACCENT_LEVEL, ACCENT_NEAR, ACCENT_EVERY, ACCENT_LEAD, ACCENT_FALL = 0.40, 0.6, 5.0, 1.5, 0.14, 0.50

    def __init__(self, key, notes):
        self.key = key; self.notes = notes
        self.accents, last = [], -9.0
        ns = sorted(notes, key=lambda n: n["t0"])
        for n in ns:
            if n["dur"] > self.ACCENT_BRIEF or n["t0"] - last < self.ACCENT_EVERY:
                continue
            top = max(m["lvl"] for m in ns if abs(m["t0"] - n["t0"]) <= self.ACCENT_NEAR)
            rel = n["lvl"] / top if top > 0 else 1.0
            if rel >= self.ACCENT_LEVEL:
                self.accents.append((n["t0"], 0.6 + 0.4 * (rel - self.ACCENT_LEVEL) / (1 - self.ACCENT_LEVEL)))
                last = n["t0"]
        self._at = [a[0] for a in self.accents]

    def bell(self, t):
        i = bisect.bisect_right(self._at, t + self.ACCENT_LEAD) - 1
        if i < 0:
            return 0.0
        t0, strength = self.accents[i]
        ss = lambda x: 0.0 if x <= 0 else 1.0 if x >= 1 else x * x * (3 - 2 * x)
        up = ss((t - (t0 - self.ACCENT_LEAD)) / (self.ACCENT_LEAD + 0.03))
        down = ss((t - (t0 + 0.06)) / self.ACCENT_FALL)
        return strength * up * (1.0 - down)

    def state(self, t):
        cur = sounding(self.notes, t)
        if not cur:
            return {"lifts": {"L": [0.004] * 4, "R": [0.004] * 4}}
        n = max(cur, key=lambda n: n["midi"])              # one note at a time: the top voice
        down = _WIND_DOWN[(n["midi"] - _WIND_BASE[self.key]) % 12]
        fl = [0.0 if i < down else 0.013 for i in range(6)]
        return {"lifts": {"L": fl[0:3] + [0.006], "R": fl[3:6] + [0.006]}}


# valve combinations for 0..6 semitones below an open partial
_VALVES3 = [(0, 0, 0), (0, 1, 0), (1, 0, 0), (1, 1, 0), (0, 1, 1), (1, 0, 1), (1, 1, 1)]
_VALVES4 = [(0, 0, 0, 0), (0, 1, 0, 0), (1, 0, 0, 0), (1, 1, 0, 0), (0, 1, 1, 0), (0, 0, 0, 1), (0, 1, 0, 1)]
_PARTIALS = {  # concert MIDI of the open-horn partials
    "Trumpet": [58, 65, 70, 74, 77, 80, 82, 84, 86, 87, 89],
    "Tuba": [34, 41, 46, 50, 53, 56, 58, 60, 62],
    "French Horn": [41, 48, 53, 57, 60, 63, 65, 67, 69, 70, 72, 74, 76, 77],
    "Trombone": [46, 53, 58, 62, 65, 68, 70, 72, 74],
}


def semis_below_partial(key, midi):
    parts = _PARTIALS[key]
    for p in parts:
        if 0 <= p - midi <= 6:
            return p - midi
    return 0


class BrassPlayer(Breathing):
    def __init__(self, key, notes):
        self.key = key; self.notes = notes

    def state(self, t):
        cur = sounding(self.notes, t)
        n = max(cur, key=lambda n: n["midi"]) if cur else last_onset(self.notes, t)
        if n is None:
            return {}
        s = semis_below_partial(self.key, n["midi"])
        if self.key == "Trombone":
            # 1st..7th position. A real slide moves ~8.5 cm per position; the puppet's arm cannot follow
            # that past 3rd, so the positions are drawn 3 cm apart and the hand stays on the brace.
            return {"slide": 0.03 * s}
        if self.key == "Tuba":
            return {"valves": list(_VALVES4[s]) if cur else [0, 0, 0, 0]}
        v = list(_VALVES3[s]) if cur else [0, 0, 0]
        if self.key == "French Horn":
            return {"valves": v + [0]}
        return {"valves": v}


def make_player(key, notes):
    return _make_player(cp.kind(key), key, notes)


def _make_player(kind, key, notes):
    if kind == "Piano":
        return PianoPlayer(key, notes)
    if kind in ("Marimba", "Marimba 2", "Vibraphone"):
        return MalletPlayer(key, notes)
    if kind in ("Finger Piano", "Finger Piano 2", "Bass Finger Piano"):
        return FingerPianoPlayer(key, notes)
    if kind in ("Violin", "Viola", "Cello"):
        return BowedPlayer(key, notes)
    if kind == "Baritone Flying V":
        return GuitarPlayer(notes)
    if kind in ("Flute", "Clarinet", "Oboe", "Bassoon"):
        return WindPlayer(key, notes)
    return BrassPlayer(key, notes)


# ─────────────────────────────── heads ───────────────────────────────
# Where each player looks: (yaw, pitch) of the head, + yaw toward the player's left, + pitch looking down.
# Reworked 2026-10-09 at the user's request - much more looking down and around, fewer nods, and blinks:
# - the finger pianists look down at their (tiny, devilishly hard) instruments most of the time they
#   play, glancing up at someone else playing every so often;
# - the mallet players mostly watch their bars; the guitarist and the cellist look down at the
#   fingerboard now and then;
# - the string players glance at another string player just before an entrance, as if for a cue;
# - everyone fills every rest with a chain of looks: at someone playing, down (the music, the
#   instrument, the floor) or around the stage - with a nod only now and then;
# - everyone blinks, every 2 to 5.5 s, now and then twice;
# - otherwise a slight idle drift, so nobody is frozen.
# A wind or brass player's head only moves with the instrument away from the lips (Breathing.lowered);
# the violin and viola have the chin on the instrument, so their heads turn only a little.
FINGER_PIANOS = ("Finger Piano", "Finger Piano 2", "Bass Finger Piano")
MALLETS = ("Marimba", "Marimba 2", "Vibraphone")
BOWED_KEYS = ("Violin", "Viola", "Cello")
STRUCK = FINGER_PIANOS + MALLETS + ("Baritone Flying V", "Piano")
HEAD_LIMIT = {"Violin": (0.45, 0.16), "Viola": (0.45, 0.16)}      # (yaw, pitch) radians
HEAD_LIMIT_ALL = (0.85, 0.42)
LOOK_DOWN = 0.40             # radians (23 deg): a finger pianist looking at the tines
WATCH_DOWN = {"Marimba": 0.34, "Marimba 2": 0.34, "Vibraphone": 0.30,        # looking down while playing:
              "Baritone Flying V": 0.30, "Cello": 0.22, "Piano": 0.30}       # pitch
WATCH_SHARE = {"Marimba": 0.75, "Marimba 2": 0.75, "Vibraphone": 0.70,       # ... and how much of the time
               "Baritone Flying V": 0.40, "Cello": 0.30, "Piano": 0.70}
NECK_YAW = {"Baritone Flying V": 0.35, "Cello": 0.20}                       # toward the fretting hand
REST_MIN = 1.3               # a rest this long or longer (a gap between strokes for struck players) gets looks
NOD = 0.06                   # radians (3.4 deg): a nod just big enough to signal someone (was 0.17)
LOOK_SCALE = (0.1, 1.0)      # each look aside turns this share of the way to its target, smaller ones more
                             # often (2026-10-09: the full turn on every look was too much movement)
NOD_CHANCE = 0.08            # share of looks at someone that end in a nod (was every other look)
CUE_EVERY = 11.0             # a string player's cue glance at most this often (seconds)
BLINK_GAP = (2.0, 5.5)       # seconds between blinks
BLINK_TWICE = 0.12           # share of blinks that come as a quick double


def _smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


class HeadPlanner:
    def __init__(self, per, duration, seed=11):
        rng = random.Random(seed)
        self.events = {k: [] for k in cp.PLAYERS}                # (t0, t1, yaw, pitch, nods)
        self.phase = {k: (rng.uniform(0, 6.3), rng.uniform(0, 6.3)) for k in cp.PLAYERS}
        heads = {}
        for k in cp.PLAYERS:
            hob = bpy.data.objects.get(cp.body_name(k) + " Head")
            heads[k] = Vector(hob["centre"]) if hob is not None and "centre" in hob else \
                Vector(sk_pos(k)) + Vector((0, 0, 1.55))
        self.heads = heads
        self.aim = lambda a, b: self._aim(a, heads[a], heads[b])
        playing = lambda k, t0, t1: sum(1 for n in per.get(k, []) if n["t0"] < t1 and n["t1"] > t0)
        busiest = lambda k, t0, t1: max((o for o in cp.PLAYERS if o != k),
                                        key=lambda o: (playing(o, t0, t1), rng.random()))

        def amount():
            lo, hi = LOOK_SCALE
            return lo + (hi - lo) * rng.random() ** 1.5

        def watch(k, t0, t1):
            """A look at someone playing in [t0, t1] (the busiest, ties at random), part of the way. A player
            alone on the stage (the pianist) looks out into the house instead, a little to one side."""
            if len(cp.PLAYERS) > 1:
                yaw, pitch = self.aim(k, busiest(k, t0, t1))
            else:
                yaw, pitch = rng.choice((-1, 1)) * rng.uniform(0.25, 0.6), rng.uniform(-0.10, 0.05)
            a = amount()
            return (t0, t1, yaw * a, pitch * a, 1 if rng.random() < NOD_CHANCE and t1 - t0 >= 1.6 else 0)

        def segments(k):
            """(playing spans, rests) for player k, each a list of (start, end)."""
            ns = per.get(k, [])
            if not ns:
                return [], [(0.0, duration)]
            stop = (lambda n: n["t0"] + min(n["dur"], 0.4)) if k in STRUCK else (lambda n: n["t1"])
            spans, rests = [], []
            a, e = ns[0]["t0"], stop(ns[0])
            if a >= REST_MIN:
                rests.append((0.0, a))
            for n in ns[1:]:
                if n["t0"] - e >= REST_MIN:
                    spans.append((a, e)); rests.append((e, n["t0"])); a = n["t0"]
                e = max(e, stop(n))
            spans.append((a, e))
            if duration - e >= REST_MIN:
                rests.append((e, duration))
            return spans, rests

        def fill_rest(k, a, b):
            """A rest: one look after another - at someone playing, down, or around."""
            t = a + rng.uniform(0.2, 0.5)
            while t + 0.9 < b - 0.3:
                hold = min(rng.uniform(1.2, 3.2), b - 0.3 - t)
                if hold < 0.8:
                    break
                r = rng.random()
                if r < 0.50:
                    self.events[k].append(watch(k, t, t + hold))
                elif r < 0.78:
                    a = amount()
                    self.events[k].append((t, t + hold, a * rng.uniform(-0.15, 0.15), a * rng.uniform(0.22, 0.38), 0))
                else:
                    a = amount()
                    self.events[k].append((t, t + hold, a * rng.choice((-1, 1)) * rng.uniform(0.3, 0.7),
                                           a * rng.uniform(-0.12, 0.08), 0))
                t += hold + rng.uniform(0.3, 0.8)

        def fill_play(k, a, b, down, share, yaw_down=0.0):
            """Playing: looking down at the instrument for `share` of the time, glancing up at the others."""
            t = a - 0.4
            while t < b:
                if rng.random() < share:
                    hold = rng.uniform(2.5, 7.0)
                    self.events[k].append((t, min(b, t + hold), yaw_down + rng.uniform(-0.08, 0.08),
                                           down + rng.uniform(-0.04, 0.04), 0))
                else:
                    hold = rng.uniform(0.9, 1.8)
                    self.events[k].append(watch(k, t, min(b, t + hold)))
                t += hold + rng.uniform(0.2, 0.5)

        for k in cp.PLAYERS:
            spans, rests = segments(k)
            for a, b in rests:
                fill_rest(k, a, b)
            if k in FINGER_PIANOS:
                for a, b in spans:
                    fill_play(k, a, b, LOOK_DOWN, 0.85)
            elif k in WATCH_DOWN:
                for a, b in spans:
                    if b - a >= 2.0:
                        fill_play(k, a, b, WATCH_DOWN[k], WATCH_SHARE[k], NECK_YAW.get(k, 0.0))
        # strings: a glance at another string player, as if for a cue - just before a phrase starts (after a
        # gap of half a second) or while holding a long note; one every CUE_EVERY seconds at most
        for k in BOWED_KEYS:
            ns = per.get(k, [])
            others = [o for o in BOWED_KEYS if o != k and o in per]
            if not others:
                continue
            last, end = -99.0, -99.0
            for n in ns:
                window = None
                if n["t0"] - end >= 0.5:
                    window = (n["t0"] - 1.4, n["t0"] - 0.1)                # before the entrance
                elif n["dur"] >= 1.2:
                    window = (n["t0"] + 0.3, n["t0"] + min(1.6, n["dur"] - 0.3))   # through a held note
                end = max(end, n["t1"])
                if window is None or window[0] - last < CUE_EVERY:
                    continue
                if any(e0 < window[1] and e1 > window[0] for e0, e1, *_ in self.events[k]):
                    continue                                                # already looking somewhere
                who = max(others, key=lambda o: (playing(o, window[0] - 1, window[1] + 1), -(heads[o] - heads[k]).length))
                yaw, pitch = self.aim(k, who)
                self.events[k].append((window[0], window[1], yaw, pitch, 0))
                last = window[0]
        for k in self.events:
            self.events[k].sort()
        # blinks: start times, each player on their own rhythm
        self.blinks = {}
        for k in cp.PLAYERS:
            t, bl = rng.uniform(0.0, BLINK_GAP[1]), []
            while t < duration + 30.0:
                bl.append(t)
                if rng.random() < BLINK_TWICE:
                    bl.append(t + 0.42)
                t += rng.uniform(*BLINK_GAP)
            self.blinks[k] = bl

    @staticmethod
    def _aim(key, me, target):
        p, f, l, up = cp.frame(key)
        d = target - me
        yaw = math.atan2(d.dot(l), d.dot(f))
        horiz = math.hypot(d.dot(l), d.dot(f))
        pitch = math.atan2(-d.dot(up), max(horiz, 1e-6))
        return yaw, pitch

    def blink(self, key, t):
        """0..1 how closed the eyes are at time t: shut in 2 frames, open again over 3."""
        bl = self.blinks.get(key)
        if not bl:
            return 0.0
        i = bisect.bisect_right(bl, t) - 1
        if i < 0:
            return 0.0
        u = t - bl[i]                                    # 2026-12-13: a third of a second, was a fifth (hard to see)
        if u < 0.08:
            return u / 0.08
        if u < 0.16:
            return 1.0
        if u < 0.33:
            return 1.0 - (u - 0.16) / 0.17
        return 0.0

    def angles(self, key, t, free=1.0):
        """(yaw, pitch) at music time t; `free` (0..1) scales everything (a wind player's head is held by
        the instrument at the lips)."""
        a, b = self.phase[key]
        yaw = 0.035 * math.sin(2 * math.pi * t / 7.3 + a)                  # idle drift
        pitch = 0.025 * math.sin(2 * math.pi * t / 5.1 + b)
        for t0, t1, ey, ep, nods in self.events[key]:
            if t < t0 - 0.01:
                break
            w = min(_smooth((t - t0) / 0.5), 1.0 - _smooth((t - t1) / 0.6))
            if w <= 0:
                continue
            ey += 0.05 * math.sin(2 * math.pi * t / 2.3 + a)                # never quite still while looking
            ep += 0.03 * math.sin(2 * math.pi * t / 1.7 + b)
            yaw += (ey - yaw) * w
            pitch += (ep - pitch) * w
            if nods:                                                       # nods once the head has turned
                u = (t - t0 - 0.6) / 0.5
                if 0 <= u < nods:
                    pitch += NOD * 0.5 * (1 - math.cos(2 * math.pi * (u % 1.0)))
        ly, lp = HEAD_LIMIT.get(key, HEAD_LIMIT_ALL)
        return (max(-ly, min(ly, yaw)) * free, max(-lp, min(lp, pitch)) * free)


def sk_pos(key):
    return cp.sk.LAYOUT[key]["pos"]


# ─────────────────────────────── camera ───────────────────────────────
# Hand-authored cue sheets: --cues NAME, or inline --cues "0:00=Cam 1 Audience Wide;0:04.5=Cam 29 ..."
# Times are "m:ss" (or seconds); every camera must exist in the .blend (checked before rendering).
CUE_SHEETS = {
    # b421g (tempo 92, 21.4 s): both finger pianos play 0-15.5 s, then the piece rings out
    "finger_pianos": [
        ("0:00",   "Cam 6 Finger Pianos"),                       # both instruments, establishing
        ("0:02.5", "Cam 30 Bass Finger Piano Hands (front)"),    # bass busy at 1-3 s
        ("0:05",   "Cam 29 Finger Piano Hands (front)"),
        ("0:07.5", "Cam 19 Bass Finger Piano Overhead"),         # bass busy at 6-8 s
        ("0:09",   "Cam 10 Finger Piano (player view)"),         # treble's busiest second (11 notes)
        ("0:11.5", "Cam 16 Bass Finger Piano (player view)"),
        ("0:13.5", "Cam 29 Finger Piano Hands (front)"),
        ("0:15.5", "Cam 6 Finger Pianos"),                       # last plucks ringing out
        ("0:17.5", "Cam 1 Audience Wide"),
    ],
    # b421g: the marimba player's two steps (0.8 s, 1.5 s), leaning through the middle, step back at 11.7 s
    "marimba": [
        ("0:00",  "Cam 33 Marimba Player (side, full figure)"),
        ("0:04",  "Cam 4 Marimba Player POV"),
        ("0:08",  "Cam 1 Audience Wide"),
        ("0:10.5", "Cam 33 Marimba Player (side, full figure)"),
        ("0:15",  "Cam 4 Marimba Player POV"),
        ("0:18",  "Cam 1 Audience Wide"),
    ],
    # b421g_df4 (tempo 106, 56.2 s). Authored from each player's sounding time x level per 2 s:
    # strings open, horn and bassoon 10-22 s, tuba 24-30 s, marimba and finger pianos build from 24 s,
    # vibraphone and trumpet 34-50 s, flute and clarinet in the last bars.
    "b421g_56": [
        ("0:00",   "Cam 1 Audience Wide"),
        ("0:02",   "Cam 18 Flying V & Amp"),                     # guitar 0-4 s
        ("0:05",   "Cam 21 Viola & Violin"),
        ("0:08",   "Cam 32 Bass Section (guitar & bass finger piano)"),
        ("0:10.5", "Cam 26 French Horn"),                        # horn 10-16 s
        ("0:13.5", "Cam 13 Cello Close"),
        ("0:16",   "Cam 23 Bassoon Close"),                      # bassoon 12-22 s
        ("0:19",   "Cam 12 Violin Close"),
        ("0:22",   "Cam 19 Bass Finger Piano Overhead"),
        ("0:25",   "Cam 14 Tuba Close"),                         # tuba 24-30 s
        ("0:27.5", "Cam 33 Marimba Player (side, full figure)"), # marimba enters and builds
        ("0:30.5", "Cam 28 Flute (second row)"),                 # flute 30-34 s
        ("0:33",   "Cam 29 Finger Piano Hands (front)"),
        ("0:35.5", "Cam 25 Vibraphone Player View"),             # vibes 34-48 s
        ("0:38",   "Cam 1 Audience Wide"),
        ("0:40.5", "Cam 4 Marimba Player POV"),                  # marimba's loudest stretch
        ("0:43",   "Cam 12 Violin Close"),                       # violin's loudest stretch
        ("0:45",   "Cam 22 Trumpet Hands"),                      # trumpet 44-50 s
        ("0:47.5", "Cam 10 Finger Piano (player view)"),
        ("0:49.5", "Cam 34 Oboe Player"),                        # oboe's last phrase, then off the lips at 51.5 s
        ("0:52.5", "Cam 15 Bassoon & Clarinet (riser)"),         # clarinet 52-54 s
        ("0:54",   "Cam 1 Audience Wide"),
    ],
    # a tour of the players, for checking poses (b421g length; works for any piece of 20 s or more)
    "details": [
        ("0:00",  "Cam 32 Bass Section (guitar & bass finger piano)"),
        ("0:02.5", "Cam 29 Finger Piano Hands (front)"),
        ("0:05",  "Cam 28 Flute (second row)"),
        ("0:07",  "Cam 15 Bassoon & Clarinet (riser)"),
        ("0:09",  "Cam 7 Oboe Keys"),
        ("0:11",  "Cam 26 French Horn"),
        ("0:13",  "Cam 31 Trombone Hands"),
        ("0:15",  "Cam 18 Flying V & Amp"),
        ("0:17",  "Cam 21 Viola & Violin"),
        ("0:19",  "Cam 1 Audience Wide"),
    ],
}


def cue_seconds(s):
    s = str(s).strip()
    if ":" in s:
        m, sec = s.split(":", 1)
        return int(m) * 60 + float(sec)
    return float(s)


def parse_cues(spec):
    """A named sheet or an inline 'time=camera;time=camera' list -> [(seconds, camera)], checked."""
    if spec in CUE_SHEETS:
        cues = CUE_SHEETS[spec]
    else:
        cues = [tuple(x.split("=", 1)) for x in spec.split(";") if x.strip()]
    shots = sorted((cue_seconds(t), cam.strip()) for t, cam in cues)
    missing = [c for _, c in shots if c not in bpy.data.objects or bpy.data.objects[c].type != 'CAMERA']
    if missing:
        raise SystemExit(f"[concert] cue sheet names cameras not in the .blend: {missing}")
    return shots
CLOSE_SHARE = 0.18       # share of the generated shots that feature one player (the rest: groups and wides)
WIDE_SHARE = 0.17
DOLLY_FIRST = 40.0       # first dolly shot after this many seconds, then one every DOLLY_EVERY after the last
DOLLY_EVERY = 75.0


def _energy(ns, t, hold):
    return sum(n["lvl"] * max(0.0, min(n["t1"], t + hold) - max(n["t0"], t)) for n in ns)


def build_shots(per, duration, seed, fixed=None, lead=0.0, card=None, cue=None):
    """[(t_start, camera name)] in video time; the music (`duration` long, note times in `per`) starts at
    `lead`. Mostly group shots of the busiest 3-5 players, some wides, a few close-ups of one player, and
    now and then a 30 s dolly along one row (front, second, riser in turn). With a title card (`lead` > 0)
    the title camera holds for the `lead` seconds before the music and from the moment it stops.
    card: how much of `lead` is the title card (default all of it); the rest is the count-in, a wide shot
    and then, from cue = (time before the music, camera), the player who gives the cue."""
    if fixed:
        return [(0.0, fixed)]
    rng = random.Random(seed)
    card = lead if card is None else card
    if lead:                                                  # the opening card, then the whole band
        shots = [(0.0, cc.TITLE_CAM)] if card > 0 else []
        if lead > card:
            shots.append((card, WIDE_CAMS[0]))
            if cue and lead - cue[0] > card + 0.5:
                shots.append((lead - cue[0], cue[1]))
        shots.append((lead, WIDE_CAMS[0]))
        t = lead + min(4.0, duration / 4)
    else:
        shots, t = [(0.0, WIDE_CAMS[0])], min(3.5, duration / 4)
    end = lead + duration                                     # the music stops
    dollies = list(cc.DOLLY_CAMS)
    next_dolly, n_dolly = lead + DOLLY_FIRST, 0
    recent = []                                               # groups and players featured lately
    while t < end - 1.5:
        last = shots[-1][1]
        if t >= next_dolly and t + cc.DOLLY_SECONDS <= end - 1.0:
            cam, hold = dollies[n_dolly % len(dollies)], cc.DOLLY_SECONDS
            n_dolly += 1
            next_dolly = t + hold + DOLLY_EVERY
            shots.append((t, cam)); t += hold
            continue
        r = rng.random()
        cam = None
        solo = set(SOLOISTS)
        if r < (SOLO_CLOSE_SHARE if solo else CLOSE_SHARE):   # one player: the loudest few, spread around
            hold = rng.uniform(3.0, 5.0) if not solo else rng.uniform(4.0, 6.5)
            loud = sorted(((_energy(ns, t - lead, hold) * (SOLO_WEIGHT if p in solo else 1.0), p) for p, ns in per.items()
                           if p in PLAYER_CAMS and (p not in recent[-(1 if p in solo else 3):] or len(per) == 1)), reverse=True)   # a soloist may come back
            loud = [p for e, p in loud[:3] if e > 0.25 * hold]   # sounding for a real share of the shot
            if loud:
                player = rng.choice(loud)
                recent.append(player)
                cam = rng.choice([c for c in PLAYER_CAMS[player] if c != last] or PLAYER_CAMS[player])
        elif r < (SOLO_CLOSE_SHARE if solo else CLOSE_SHARE) + (0.10 if solo else WIDE_SHARE):
            hold = rng.uniform(4.0, 6.0)
        else:                                                 # a group: the busiest few groups
            hold = rng.uniform(4.5, 7.0)
            busy = sorted(((sum(_energy(per[p], t - lead, hold) for p in players if p in per)
                            * (SOLO_WEIGHT if solo and set(players) <= solo else 1.0), name)
                           for name, (players, *_rest) in cc.GROUP_CAMS.items()
                           if name != last and name not in recent[-2:]), reverse=True)
            busy = [name for e, name in busy[:3] if e > 0.25 * hold]
            if busy:
                cam = rng.choice(busy)
                recent.append(cam)
        if cam is None:                                       # nothing busy enough: a wide shot
            cam = rng.choice([c for c in WIDE_CAMS[:3] if c != last])
        shots.append((t, cam)); t += hold
    if card > 0:                                              # the closing card
        shots = [s for s in shots if s[0] < end] + [(end, cc.TITLE_CAM)]
    return shots


def shot_at(shots, t):
    cur = shots[0][1]
    for t0, cam in shots:
        if t0 <= t:
            cur = cam
    return cur


# ─────────────────────────────── main ───────────────────────────────
def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--npy", required=True)
    p.add_argument("--tempo", type=float, required=True)
    p.add_argument("--duration", type=float, required=True,
                   help="the music's length; with a title card the video is 16 s longer (render_farm.sh adds it too)")
    p.add_argument("--out", default="frames_concert")
    p.add_argument("--res-x", type=int, default=1280)
    p.add_argument("--res-y", type=int, default=720)
    p.add_argument("--engine", choices=("eevee", "cycles"), default="eevee")
    p.add_argument("--samples", type=int, default=256,
                   help="Cycles samples per pixel (default 256: at 64 the denoiser re-guesses the brass "
                        "highlights every frame and they shimmer when the camera moves; see tame_cycles)")
    p.add_argument("--cycles-hw-rt", action="store_true")
    p.add_argument("--emitters-light", action="store_true",
                   help="Cycles: let the backdrop, fixture lenses and tines light the stage (the 8 Oct look)")
    p.add_argument("--clamp-indirect", type=float, default=3.0, help="Cycles indirect clamp (0 = off; the .blend has 10)")
    p.add_argument("--blur-glossy", type=float, default=1.0, help="Cycles Filter Glossy (at least this)")
    p.add_argument("--diffuse-bounces", type=int, default=None, help="Cycles diffuse bounces (default: the .blend's)")
    p.add_argument("--motion-blur", type=float, default=0.0,
                   help="Cycles: camera motion blur, shutter in frames (0.5 = a film camera's 180 degrees; 0 = off)")
    p.add_argument("--special-attack", type=float, default=0.0,
                   help="seconds for a player's special to rise on a note (0: in one frame, as before)")
    p.add_argument("--cycles-exposure", type=float, default=0.0, help="Cycles: added to the scene's exposure (stops)")
    p.add_argument("--render-device", choices=sorted(CYCLES_BACKENDS) + ["cpu"], default="oneapi",
                   help="Cycles backend: oneapi (the Arc farm; the default), optix or cuda (an NVIDIA card, "
                        "as render_cloud.sh rents them), cpu")
    p.add_argument("--gpu-name", default=None,
                   help="use the GPUs whose name contains this, or 'any' (default: Arc on oneapi, any otherwise)")
    p.add_argument("--frame-start", type=int, default=0)
    p.add_argument("--frame-end", type=int, default=None)
    p.add_argument("--claim-block", type=int, default=0,
                   help="share --frame-start..--frame-end with other processes rendering into the same --out: "
                        "the frames go in blocks of this many, each to whichever process claims it first "
                        "(0 = off: this process renders the whole range, as render_farm.sh's slices do)")
    p.add_argument("--camera", default=None, help="hold one camera for the whole render")
    p.add_argument("--cues", default=None, help=f"cue sheet: one of {sorted(CUE_SHEETS)} or 'm:ss=Camera;m:ss=Camera'")
    p.add_argument("--seed", type=int, default=7, help="camera generator seed")
    p.add_argument("--title", default=None,
                   help="title card text file (concert_title.py); default Uploads/<piece>.title.txt if it exists; 'none' for no card")
    p.add_argument("--count-in", type=float, default=0.0,
                   help="seconds of stillness before the music; in its last beat a wind player in front gives the cue "
                        "(the bell up, then down onto the first note). The audio is delayed by as much when muxed")
    p.add_argument("--autogen", action="append", default=None, help="accepted for render_farm.sh compatibility; start:end:seed")
    p.add_argument("--list-voices", action="store_true", help="print the voice map and exit")
    args, unknown = p.parse_known_args(argv)
    if unknown:
        print(f"[concert] ignoring blender_stage.py-only options: {' '.join(unknown)}")
    if args.autogen:
        args.seed = int(args.autogen[0].split(":")[2])
    return args


# --render-device -> (Cycles' name for the backend, how the log calls it). The Arc cards render through
# oneAPI; a rented NVIDIA card through OptiX (CUDA is the fallback if a driver is too old for OptiX).
# Not called --cycles-device: Cycles itself reads that name from the arguments after "--" and exits on a
# value it does not know.
CYCLES_BACKENDS = {"oneapi": ("ONEAPI", "oneAPI"), "optix": ("OPTIX", "OptiX"), "cuda": ("CUDA", "CUDA")}


def configure_engine(scene, args):
    if args.engine != "cycles":
        for name in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"):
            try:
                scene.render.engine = name
                return
            except TypeError:
                continue
        return
    scene.render.engine = "CYCLES"
    scene.cycles.samples = args.samples
    # Open Image Denoise on every backend, an NVIDIA card included (not OptiX's own denoiser): the Arc
    # farm's renders and a rented card's then differ only in noise, and the brass was tuned against it.
    scene.cycles.use_denoising = True; scene.cycles.denoiser = "OPENIMAGEDENOISE"
    # ... and on the GPU. The .blend had "Use GPU" off, so OIDN ran on the CPU at HIGH quality: on a rented
    # RTX PRO 5000 (17 Nov 2026) the card sat idle 2-3 s a frame while 24 threads were saturated, and two
    # processes or four made the same 0.33-0.35 frames/s. The same denoiser on the card gives the same image.
    if hasattr(scene.cycles, "denoising_use_gpu"):
        scene.cycles.denoising_use_gpu = args.render_device != "cpu"
    if args.render_device == "cpu":
        scene.cycles.device = "CPU"
        print(f"[concert] Cycles on the CPU, {args.samples} samples")
    else:
        backend, label = CYCLES_BACKENDS[args.render_device]
        gpu_name = args.gpu_name or ("Arc" if backend == "ONEAPI" else "any")
        prefs = bpy.context.preferences.addons["cycles"].preferences
        try:
            prefs.compute_device_type = backend
        except TypeError:                                     # the enum only lists what this build has
            raise SystemExit(f"[concert] this Blender build has no {label} backend for Cycles")
        prefs.refresh_devices()
        if hasattr(prefs, "use_oneapirt"):
            prefs.use_oneapirt = bool(args.cycles_hw_rt)      # oneAPI only; OptiX always traces in hardware
        chosen = []
        for d in prefs.devices:
            d.use = d.type == backend and (gpu_name == "any" or gpu_name in d.name)
            if d.use:
                chosen.append(d.name)
        if not chosen:
            seen = [d.name for d in prefs.devices if d.type == backend]
            raise SystemExit(f"[concert] no {label} GPU matching {gpu_name!r} (this machine's: {seen or 'none'})")
        scene.cycles.device = "GPU"
        print(f"[concert] Cycles on {chosen}, {args.samples} samples")
    tame_cycles(scene, args)


# Glowing meshes: under EEVEE they only glow, under Cycles they are lights. The backdrop (19 x 8.5 m)
# then floods the stage from behind and flattens the looks the lighting plan was tuned for under EEVEE
# (b394g on Cycles, 8 Oct 2026, read as the washed-out look of 10/2); the 27 fixture lenses and 147
# tines are tiny, bright and hard to sample, and their reflections in the brass were part of the
# frame-to-frame shimmer once the camera moved. So under Cycles they light nothing: still seen by the
# camera, and the backdrop still reflected in the brass (big and smooth, so cheap to sample).
REFLECTED_EMITTERS = ("Backdrop Cyclorama",)


def _emitters():
    glow = set()
    for m in bpy.data.materials:
        if not m.use_nodes:
            continue
        for n in m.node_tree.nodes:
            if n.type == "EMISSION" or (n.type == "BSDF_PRINCIPLED" and (
                    n.inputs["Emission Strength"].is_linked or n.inputs["Emission Strength"].default_value > 0)):
                glow.add(m)
    return [o for o in bpy.data.objects if o.type == "MESH" and any(s.material in glow for s in o.material_slots)]


def tame_cycles(scene, args):
    """Cycles-only settings that keep it close to the EEVEE look and steady from frame to frame."""
    cy = scene.cycles
    if not args.emitters_light:
        objs = _emitters()
        for o in objs:
            o.visible_diffuse = False
            o.visible_transmission = False
            o.visible_volume_scatter = False
            o.visible_glossy = o.name in REFLECTED_EMITTERS
        print(f"[concert] {len(objs)} glowing meshes light nothing under Cycles")
    # The highlights on the brass jumped about once the camera moved: at 64 samples the denoiser guesses
    # them afresh on every frame. No caustics and a low clamp on indirect light remove the rare bright
    # paths behind that; blur_glossy (1.0 in the .blend) softens what is left. The real cure is samples:
    # the brightest brass pixels' frame-to-frame wobble measured 2.3-3.0 at 64, 1.5-1.9 at 128, 1.3 at
    # 256 (EEVEE ~1.0; b394g, 9 Oct 2026). --samples 256 was a flag to remember until b406 (20 Oct)
    # went out at 64 and shimmered again; it has been the default since.
    cy.caustics_reflective = cy.caustics_refractive = False
    cy.sample_clamp_indirect = args.clamp_indirect
    cy.blur_glossy = max(cy.blur_glossy, args.blur_glossy)
    if args.diffuse_bounces is not None:
        cy.diffuse_bounces = args.diffuse_bounces
    scene.view_settings.exposure += args.cycles_exposure
    print(f"[concert] Cycles: clamp indirect {args.clamp_indirect:g}, diffuse bounces {cy.diffuse_bounces}, "
          f"exposure {scene.view_settings.exposure:+.2f}")


def camera_motion_blur(scene, perf, shutter):
    """Blur only what the camera's own movement smears. The cameras are moved from Python (the dollies), not
    keyframed, so Cycles sees their motion only if the dollies are placed again at the shutter's subframes;
    it calls frame_set(frame, subframe) for those, which runs this handler. The players and instruments
    keep no motion blur: posing them at subframes would cost the per-frame Python three times over."""
    for o in bpy.data.objects:
        if o.type != "CAMERA" and hasattr(o, "cycles"):
            o.cycles.use_motion_blur = False
    scene.render.use_motion_blur = True
    scene.render.motion_blur_shutter = shutter

    def place(sc, *_):
        cc.place_dollies(perf.shots, perf.dolly_dirs, (sc.frame_current + sc.frame_subframe) / FPS)
    bpy.app.handlers.frame_change_pre.append(place)
    print(f"[concert] camera motion blur, shutter {shutter:g} frame")


def apply_ensemble():
    """A small-ensemble stage (concert_duo.py) names its cast and cameras in "Stage Controls" ensemble_json:
    only those players are posed, looked at and filmed (the rest are hidden in that .blend). The full
    stage has no ensemble_json and is left as it is."""
    global PLAYER_CAMS, WIDE_CAMS, VOICE_MAP, ACCENT_LIFT, SOLOISTS, BOW_REST_GAP
    raw = bpy.data.objects["Stage Controls"].get("ensemble_json")
    if not raw:
        return
    ens = json.loads(raw)
    VOICE_MAP = [tuple(x) for x in ens.get("voice_map", [])]
    opt = ens.get("options", {})
    ACCENT_LIFT = float(opt.get("accent_lift", 1.0))
    cast = ens["players"]
    SOLOISTS = [p for p in opt.get("soloists", []) if p in cast]
    BOW_REST_GAP = float(opt.get("bow_rest", 0.0))
    if opt:
        print(f"[concert] options: {opt}")
    for k in [k for k in cp.PLAYERS if k not in cast]:
        del cp.PLAYERS[k]
    PLAYER_CAMS = {k: v for k, v in ens["player_cams"].items()}
    WIDE_CAMS = list(ens["wide_cams"])
    cc.GROUP_CAMS = {name: (tuple(pl), az, el, lens) for name, (pl, az, el, lens) in ens["group_cams"].items()}
    dol = ens["dolly_cams"]                               # names (full-stage run) or {name: bracketed run}
    cc.DOLLY_CAMS = {k: tuple(dol[k]) if isinstance(dol, dict) else v for k, v in cc.DOLLY_CAMS.items() if k in dol}
    print(f"[concert] ensemble stage: {', '.join(cast)}; cameras {sorted(cc.GROUP_CAMS)}")


cp.alias_tables(globals())


class BodyLife:
    """What a person does besides play: now and then a smile, a foot moved, a foot tapping.

      * smiles: every SMILE_EVERY s or so, for a few seconds. A wind player smiles only with the
        instrument down (Performance.apply scales it by how far lowered it is).
      * legs: every SHIFT_EVERY s or so one foot is moved a few centimetres, and stays there.
      * taps: for a few bars at a time, TAP_SHARE of the time, one foot taps with the baritone guitar's
        notes (those at least TAP_GAP s after the one before): the toe comes up before each and is down on it.
    """
    SMILE_EVERY, SMILE_LEN, SMILE_EASE = (22.0, 55.0), (2.5, 5.5), 0.7
    SHIFT_EVERY, SHIFT_MOVE = (9.0, 26.0), 1.4
    SHIFT_FWD, SHIFT_OUT = (-0.05, 0.07), (-0.015, 0.04)
    TAP_EVERY, TAP_LEN, TAP_GAP, TAP_UP = (18.0, 50.0), (4.0, 9.0), 0.33, 0.20
    TAP_BEAT = "Baritone Flying V"

    def __init__(self, per, duration, seed=7):
        self.smiles, self.shifts, self.taps = {}, {}, {}
        beats, last = [], -9.0
        for n in sorted(per.get(self.TAP_BEAT, []), key=lambda n: n["t0"]):
            if n["t0"] - last >= self.TAP_GAP:
                beats.append(n["t0"]); last = n["t0"]
        self.beats = beats
        for i, key in enumerate(cp.PLAYERS):
            rng = random.Random(seed * 1009 + i * 31 + 5)
            ev, t = [], rng.uniform(4.0, self.SMILE_EVERY[1])
            while t < duration:
                ln = rng.uniform(*self.SMILE_LEN)
                ev.append((t, t + ln, rng.uniform(0.45, 1.0)))
                t += ln + rng.uniform(*self.SMILE_EVERY)
            self.smiles[key] = ev
            sh, t, cur = [], rng.uniform(2.0, self.SHIFT_EVERY[1]), {"L": (0.0, 0.0), "R": (0.0, 0.0)}
            while t < duration:
                side = rng.choice("LR")
                new = (rng.uniform(*self.SHIFT_FWD), rng.uniform(*self.SHIFT_OUT))
                sh.append((t, side, cur[side], new)); cur[side] = new
                t += rng.uniform(*self.SHIFT_EVERY)
            self.shifts[key] = sh
            tp, t = [], rng.uniform(6.0, self.TAP_EVERY[1])
            while t < duration:
                ln = rng.uniform(*self.TAP_LEN)
                tp.append((t, t + ln, rng.choice("LR")))
                t += ln + rng.uniform(*self.TAP_EVERY)
            self.taps[key] = tp

    @staticmethod
    def _ss(x):
        return 0.0 if x <= 0 else 1.0 if x >= 1 else x * x * (3 - 2 * x)

    def smile(self, key, t):
        for t0, t1, a in self.smiles.get(key, ()):
            if t0 <= t <= t1:
                return a * self._ss((t - t0) / self.SMILE_EASE) * self._ss((t1 - t) / self.SMILE_EASE)
        return 0.0

    def legs(self, key, t):
        """{"L"/"R": (forward, outward, tap)}"""
        pos = {"L": (0.0, 0.0), "R": (0.0, 0.0)}
        for t0, side, a, b in self.shifts.get(key, ()):
            if t0 > t:
                break
            u = self._ss((t - t0) / self.SHIFT_MOVE)
            pos[side] = (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u)
        tap = {"L": 0.0, "R": 0.0}
        for t0, t1, side in self.taps.get(key, ()):
            if t0 <= t <= t1 and self.beats:
                i = bisect.bisect_left(self.beats, t)
                since = t - self.beats[i - 1] if i > 0 else 9.0
                until = self.beats[i] - t if i < len(self.beats) else 9.0
                up = self._ss(1.0 - until / self.TAP_UP) if until < self.TAP_UP and self.beats[i] <= t1 else 0.0
                down = 1.0 - self._ss(since / 0.05) if since < 0.05 else 0.0
                tap[side] = max(up, down) * self._ss((t - t0) / 0.3)
        return {s: (pos[s][0], pos[s][1], tap[s]) for s in "LR"}


class Performance:
    """Everything needed to put the stage into the state of one moment of a piece. Used by the farm render
    (main, below) and by concert_preview.py, so the Blender viewport shows exactly what gets rendered."""

    # The count-in: `count_in` seconds of stillness before the music, the last beat of which is the cue -
    # the first of CUE_PLAYERS on the stage brings the instrument to the lips, swings the bell up through
    # the beat before the music and down onto its first note, with a nod, and the others watch.
    CUE_PLAYERS = ("Oboe", "Flute", "Clarinet")
    CUE_LIFT, CUE_NOD = 1.9, math.radians(13.0)             # of cp.BELL_LIFT; the head back, then down

    def __init__(self, npy, tempo, duration, cues=None, seed=7, camera=None, title=None, count_in=0.0):
        cp.load_layout()
        apply_ensemble()
        for key in [k for k in cp.PLAYERS if bpy.data.objects.get(cp.body_name(k)) is None]:
            print(f"[concert] {key}: not on this stage")        # e.g. the pianist on the full stage
            del cp.PLAYERS[key]
        self.per = load_notes(npy, tempo)
        self.players = {key: make_player(key, ns) for key, ns in self.per.items() if key in cp.PLAYERS}
        for pl in self.players.values():
            if isinstance(pl, GuitarPlayer):
                pl.tempo = tempo
        self.puppets = {key: cp.get_puppet(key) for key in cp.PLAYERS}
        # Title card on the backdrop (the title camera holds unless --camera is fixed): for `lead` seconds
        # before the music and `tail` seconds after it, while the players rest. All times past this point
        # are video times; the music, and every note time in self.per, starts at self.lead.
        # A recital (Uploads/<piece>.recital.json, make_recital.py, on Alcorcon_Recital.blend): the mp3 is the
        # whole soundtrack and --duration the whole video; the music runs from the timeline's music_start
        # (note times count from there) to music_end, with the curtain, applause and title around it.
        self.recital = cr.Recital.for_piece(npy)
        if self.recital:
            rc = self.recital
            self.title, self.lead, self.tail = None, rc.music_start, rc.end - rc.music_end
            duration = rc.music_end - rc.music_start
        else:
            self.title = cc.TitleCard.for_piece(npy, duration, title)
            self.lead = (self.title.lead if self.title else 0.0) + count_in
            self.tail = self.title.tail if self.title else 0.0
        self.count_in = count_in if not self.recital else 0.0
        self.beat = 60.0 / tempo
        self.cue_player = next((k for k in self.CUE_PLAYERS if isinstance(self.players.get(k), WindPlayer)), None) \
            if self.count_in > 0 else None
        self.duration = duration                              # the music; the video is lead + duration + tail
        self.fixed_camera = camera
        if self.recital and not camera:
            self.shots = self.recital.shots(build_shots(self.per, duration, seed, None, self.lead), seed)
        elif cues:                                            # cue sheets are written in music time
            self.shots = [(t0 + self.lead, c) for t0, c in parse_cues(cues)]
            if self.title:
                self.shots = [(0.0, cc.TITLE_CAM)] + self.shots + [(self.lead + duration, cc.TITLE_CAM)]
        else:
            cue_cam = next((c for c in PLAYER_CAMS.get(self.cue_player, []) if c in bpy.data.objects), None)
            self.shots = build_shots(self.per, duration, seed, camera, self.lead, self.lead - self.count_in,
                                     (2.4 * self.beat, cue_cam) if cue_cam else None)
        self.dolly_dirs = cc.dolly_directions(self.shots)
        self.special_attack = 0.0
        self.lighting = cl.LightingPlan(duration, self.lead, self.tail)
        self.lighting.count_in = self.count_in
        self.heads = HeadPlanner(self.per, duration, seed)
        self.life = BodyLife(self.per, duration, seed)
        self.lights = {k: bpy.data.objects.get(v) for k, v in SPECIAL_LIGHT.items()}
        # over-the-shoulder cameras ride along with a player who steps sideways
        self.follow = {PLAYER_CAMS[k][0]: k for k in ("Marimba", "Marimba 2", "Vibraphone") if k in cp.PLAYERS}
        self.follow_base = {c: bpy.data.objects[c].location.copy() for c in self.follow}

    def apply(self, scene, t, set_camera=True):
        """t is video time. Before the music starts and after it stops (the title cards) every player rests."""
        tm = t - self.lead                                    # music time
        playing = -self.count_in <= tm < self.duration or not self.title
        cue = None
        if self.cue_player and -self.count_in <= tm < 0.25:
            ss = BodyLife._ss
            b = self.beat
            swing = math.sin(math.pi * min(1.0, max(0.0, (tm + b) / b))) ** 2 if tm < 0 else 0.0
            cue = dict(ready=ss((tm + min(self.count_in, 2.2 * b)) / (0.8 * b)), swing=swing,
                       watch=ss((tm + min(self.count_in, 2.6 * b)) / 0.6) * (1.0 - ss(tm / 0.25)))
        for key in cp.PLAYERS:
            pl = self.players.get(key) if playing else None
            st = pl.state(tm) if pl else None
            if isinstance(pl, Breathing):
                st = dict(st or {}); st["breath"] = pl.breath(tm); st["lower"] = pl.lowered(tm)
                if isinstance(pl, WindPlayer):
                    st["bell"] = pl.bell(tm) * ACCENT_LIFT
            if 0 <= tm < self.duration:                       # heads still during the title cards
                st = dict(st or {})
                st["head"] = self.heads.angles(key, tm, st.get("lower", 1.0) if isinstance(pl, Breathing) else 1.0)
            st = dict(st or {}); st["blink"] = self.heads.blink(key, tm)
            if cue:
                if key == self.cue_player:
                    st["lower"] = min(st.get("lower", 1.0), 1.0 - cue["ready"])
                    st["bell"] = max(st.get("bell", 0.0), self.CUE_LIFT * cue["swing"])
                    st["head"] = (0.0, -self.CUE_NOD * cue["swing"] + 0.5 * self.CUE_NOD * (1.0 - cue["swing"]) * cue["ready"] * (tm > -self.beat / 2))
                elif "head" not in st and len(cp.PLAYERS) > 1:
                    yaw, pitch = self.heads.aim(key, self.cue_player)
                    st["head"] = (0.7 * yaw * cue["watch"], 0.7 * pitch * cue["watch"])
            if 0 <= tm < self.duration:
                st["smile"] = self.life.smile(key, tm) * (st.get("lower", 0.0) if isinstance(pl, Breathing) else 1.0)
                st["legs"] = self.life.legs(key, tm)
            cp.pose(key, st, self.puppets[key])
            for cam, who in self.follow.items():
                if who == key:
                    bpy.data.objects[cam].location = self.follow_base[cam] + Vector((st or {}).get("body_shift", (0, 0, 0)))
            lt = self.lights.get(key)
            if lt:
                lt["level"] = 0.45 + 1.1 * (envelope(self.per[key], tm, attack=self.special_attack)
                                            if key in self.per else 0.0)
        cc.place_dollies(self.shots, self.dolly_dirs, t)
        self.lighting.apply(t)
        if self.title:
            self.title.apply(t)
        if self.recital:
            self.recital.apply(t, self.shots)
        if set_camera:
            cam = shot_at(self.shots, t)
            if self.title and self.title.showing(t) and not self.fixed_camera:
                cam = cc.TITLE_CAM
            scene.camera = bpy.data.objects[cam]
        if not self.recital and scene.camera is not None:     # a camera that stands where the audience's picture
            import concert_audience as ca                     # was taken sees the picture itself (as in a recital)
            ca.show(scene.camera.name, bpy.data.objects["Stage Controls"].get("house", 1.0))

    def restore(self):
        """Back to the rest pose, lights at level 1, cameras home, title hidden (for saving the .blend)."""
        cc.home_dollies()
        self.lighting.restore()
        if self.title:
            self.title.hide()
        if self.recital:
            self.recital.restore()
        for key in cp.PLAYERS:
            cp.pose(key, None, self.puppets[key])
        for k in ("Finger Piano", "Finger Piano 2", "Bass Finger Piano"):
            cp.set_tine_bends(k, {})
        if "Piano" in cp.PLAYERS:
            cp.set_key_dips("Piano", {})
        for cam, loc in self.follow_base.items():
            bpy.data.objects[cam].location = loc
        for lt in self.lights.values():
            if lt:
                lt["level"] = 1.0


def frame_done(out, fi):
    f = out / f"frame_{fi:06d}.png"
    return f.is_file() and f.stat().st_size > 0


def claimed_frames(out, f0, f1, block):
    """--claim-block: the frames of f0..f1 this process is to render, a block at a time. A block goes to
    whichever process creates its claim file first (O_EXCL: one winner, on CephFS and NFS too), so any
    number of processes given the same range share it out and a faster card simply takes more blocks;
    nobody waits on a slow slice. Blocks are counted from frame 0, so every process cuts the range at the
    same frames. A block with nothing left to render is not claimed."""
    claims = out / ".claims"
    claims.mkdir(exist_ok=True)
    for b in range(f0 // block, f1 // block + 1):
        todo = [fi for fi in range(max(f0, b * block), min(f1, (b + 1) * block - 1) + 1) if not frame_done(out, fi)]
        if not todo:
            continue
        try:
            os.close(os.open(claims / f"block_{b:06d}", os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        except FileExistsError:
            continue
        yield from todo


def main():
    sys.stdout.reconfigure(line_buffering=True)               # so the pod log shows progress as it happens
    args = parse_args()
    t_start = time.time()
    if args.list_voices:
        for v, (pl, art) in sorted(VOICES.items()):
            print(f"  voice {v:3d} -> {pl} ({art})")
        return
    scene = bpy.data.scenes["Concert Stage"]
    if bpy.context.window_manager.windows:                    # interactive session; --background has none
        bpy.context.window_manager.windows[0].scene = scene
    scene.render.use_sequencer = False                        # a preview's sound strip must never replace the 3D render
    perf = Performance(args.npy, args.tempo, args.duration, args.cues, args.seed, args.camera, args.title,
                       args.count_in)
    print("[concert] lighting: " + perf.lighting.describe())
    if perf.recital:
        print("[concert] recital: " + perf.recital.describe())
        if abs(args.duration - perf.recital.end) > 0.05:
            raise SystemExit(f"[concert] --duration {args.duration:g} is not the recital's length "
                             f"{perf.recital.end:g} (its mp3); the frame slices would not match")
    print("[concert] title card: " + (f"{perf.lead:g} s before the music (audio delayed {perf.lead:g} s when muxed) "
                                      f"and {perf.tail:g} s after it" if perf.title else "none"))
    print("[concert] camera shots: " + ", ".join(f"{int(t0 // 60)}:{t0 % 60:04.1f} {c}" for t0, c in perf.shots))

    perf.special_attack = args.special_attack
    import concert_human
    if concert_human.hair_quality(full=True):                # full strand hair, whatever a preview left saved
        print("[concert] strand hair: full")
    configure_engine(scene, args)
    if args.engine == "cycles" and args.motion_blur > 0:
        camera_motion_blur(scene, perf, args.motion_blur)
    scene.render.resolution_x, scene.render.resolution_y = args.res_x, args.res_y
    scene.render.resolution_percentage = 100
    scene.render.fps = FPS
    scene.render.image_settings.file_format = 'PNG'
    video = perf.recital.end if perf.recital else args.duration + perf.lead + perf.tail
    n_frames = int(math.ceil(video * FPS - 1e-9))             # as render_farm.sh counts them
    f0 = max(0, args.frame_start)
    f1 = n_frames - 1 if args.frame_end is None else min(args.frame_end, n_frames - 1)
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    print(f"[concert] animating frames {f0}..{f1} of {n_frames} ({video:.1f}s @ {FPS}fps) -> {out}/")
    r0 = time.time()
    if args.claim_block > 0:
        # Shared range (render_cloud.sh): every process is given the same range and takes blocks from it.
        # A frame is written under another name and renamed, so one in --out is whole: a rerun after a
        # crash (with the claims cleared, as render_cloud.sh does) renders exactly what is missing.
        print(f"[concert] sharing the range in blocks of {args.claim_block} frames (claims in {out}/.claims/)")
        n = 0
        for fi in claimed_frames(out, f0, f1, args.claim_block):
            t = fi / FPS
            scene.frame_set(fi)                               # backdrop colour runs off the frame number
            perf.apply(scene, t)
            part = out / f".part_{os.getpid()}_{fi:06d}.png"
            scene.render.filepath = str(part)
            bpy.ops.render.render(write_still=True, scene=scene.name)
            os.replace(part, out / f"frame_{fi:06d}.png")
            n += 1
            print(f"  frame {fi}/{n_frames}  t={t:.2f}s  mine={n}  elapsed={time.time() - r0:.1f}s")
    else:
        # Resume: frames already in --out are kept (a relaunched slice after a crash only renders what is
        # missing). The newest one in the range is redone, in case the crash cut its write short.
        have = {fi for fi in range(f0, f1 + 1) if frame_done(out, fi)}
        have.discard(max(have, default=-1))
        if have:
            print(f"[concert] {len(have)} frames already rendered in {f0}..{f1}: skipping them")
        for fi in range(f0, f1 + 1):
            if fi in have:
                continue
            t = fi / FPS
            scene.frame_set(fi)                               # backdrop colour runs off the frame number
            perf.apply(scene, t)
            scene.render.filepath = str(out / f"frame_{fi:06d}.png")
            bpy.ops.render.render(write_still=True, scene=scene.name)
            if fi % 30 == 0:
                print(f"  frame {fi}/{n_frames}  t={t:.2f}s  elapsed={time.time() - r0:.1f}s")
        n = f1 - f0 + 1
    total = time.time() - r0
    print(f"[stage] done: {n} frames in {total:.1f}s ({total / max(n, 1):.3f}s/frame), total {time.time() - t_start:.1f}s")


if __name__ == "__main__":
    main()
