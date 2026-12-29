#!/usr/bin/env python3
"""
plush_coaster.py - a ride video for a quartet piece: the two plush friends ride the middle track of a
three-track roller coaster, and the sixteen plush players ride beside them, four to a car, one car for
each section of the quartet, two cars on each outer track.

Same contract as plush_walk.py (whose animals, instruments and helpers it uses: keep the two files
together): the animation is procedural (frame N is at t = N/FPS whoever renders it), frames land in
--out as frame_%06d.png, and the mp3 is muxed afterwards (concert_mux.sh).  The scene is built from
nothing each run; nothing is kept between runs, so every process of a farm render builds the same ride.

    blender --background --python plush_coaster.py -- --npy Uploads/b334x_....npy \
        --tempo-map "0 100 379.5 100 470.58 70 531.3 130 607.2 100 736.5 100 759 50" --duration 478 \
        --out frames_coaster_b334x [--res-x 640 --res-y 360] [--frames 0,900,4000] [--check]

--tempo-map is the t statement of the piece (WreckingCrew_quartet.py prints it, ready to paste, when
--tempo_curve is given).  The ride is made from it, so the music comes first and the track is built to
fit (Ride):
  where the tempo holds   the cars cruise over small hills (the kiddie part); about TURNS_AT of the way through
                          the piece come the turns: S-bends left and right, a banked helix that climbs round
                          and passes over itself, and S-bends the other way
  where it slows          the big climb: a slow lift, CLIMB_DEG steep, HT high, the top where the tempo is lowest
  where it speeds up      the plunge, then fast over camelback hills that get smaller, to where the tempo is highest
  where it eases back     the cars slow again and the track comes up out of the dip
  after that              a long glide down to the station it left from; the piece's ritard slows the cars
                          into it, and they stop where they started
A piece with one tempo all through has the small hills and the glide and no big hill.

The players' cars (Cars): a car runs beside the friends when its section has as many players in as
any section has, and drifts away, the front car of a track ahead and the rear one behind, as its
section thins or falls silent.  So the sections come alongside one at a time as they join and peel
away as they leave.

The track leans into its turns (BANK), more the faster the cars are going, each of the three tracks
about its own middle.

The camera (Camera) goes round the cars all through the ride: a list of views (from ahead, the outside,
behind, the inside, high and low) held for a while each, with a sweep from one to the next, laid out
against the ride's landmarks: head on through the S-bends, from the middle of the helix, from below and
then from ahead on the climb, round behind and above at the top for the plunge.  Trees that would stand
where it goes, or between it and the friends, are left out.

--check prints the ride (times, lengths, slopes, heights, how far the cars move, where the camera goes)
without rendering.

Blender 5.x, EEVEE.  On fs1 run it under a memory cap:
    systemd-run --user --scope -q -p MemoryMax=14G -p MemorySwapMax=0 blender --background --python plush_coaster.py -- ...
"""
import argparse
import math
import os
import sys
import time
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plush_walk as pw                                    # noqa: E402  (the animals, the instruments, Mesh and Scatter)

FPS = pw.FPS
V0 = 6.0                    # the cruising speed, units a second (an animal is about 1.5 units tall)
FAST = 3.0                  # the speed over the camelbacks, as a multiple of V0
HS, HB = 1.0, 3.2           # the height of the rails at the station, and of the kiddie part
AK, WK = 1.3, 42.0          # the small hills: how high above and below HB, and how long each is
HT = 40.0                   # the big hill, above HB
HLOW = 0.8                  # the bottom of the plunge and of the dips between the camelbacks
HG = 6.5                    # where the long glide starts from
CLIMB_DEG, DROP_DEG, CAMEL_DEG = 26.0, 45.0, 28.0          # the steepest of the climb, the plunge and the camelbacks
CAMEL_FIRST, CAMEL_RATIO = 150.0, 0.8                      # the first camelback's length; each next one is this much of the one before
W = 3.6                     # from the middle of one track to the middle of the next
GAUGE = 0.8                 # a rail is this far from the middle of its track
CAR = (5.0, 3.2)            # a players' car: long, wide
SLOT = 2.9                  # the middle of a players' car that is alongside is this far ahead of, or behind, the friends
AWAY = 9.0                  # and this much further when its section is silent
FOLLOW = 0.8                # how quickly a car takes up its place (1/s)
FLOOR = 0.50                # a car's floor above the rails
TURNS_AT = 0.25             # the middle of the turns, as a part of the piece's length
BEND = (24.0, 54.0)         # one bend of the S-bends: how long, and the degrees it turns through
HELIX_R, HELIX_RAMP = 15.0, 0.30                           # the helix at its tightest; the part of its length spent turning in, and out
HELIX_UP, HELIX_DOWN = 6.5, 50.0                           # it climbs this much to pass over itself, and comes down over this length after
GAP = 14.0                  # straight track between the S-bends and the helix
BANK, BANK_MAX = 9.0, 0.55  # the lean into a turn: radians for each 1/unit of curvature at cruising speed; the most
LOOK = 14.0                 # the camera's 'ahead' is the line from this far behind the friends to this far in front
OVER, UNDER = 3.0, 2.6      # the camera stays this far above any rails it is over, and this far below any it goes under
BENCH = 0.40                # the friends stand on a bench this high in their car

# pan (column 7 of the notes) -> the section.  A car: its section, its track (+1 the inside of the loop,
# to the friends' left; -1 the outside, where the camera is), whether it is the front car of its track
# (+1) or the rear (-1), the pans of its players (front left, front right, back left, back right) and its paint.
CARS = [
    dict(section='percussion', side=+1, end=+1, pans=(2, 8, 11, 13), paint=(0.10, 0.45, 0.85)),
    dict(section='bass',       side=+1, end=-1, pans=(9, 3, 5, 15),  paint=(0.45, 0.20, 0.60)),
    dict(section='sustained',  side=-1, end=+1, pans=(6, 10, 4, 12), paint=(0.95, 0.70, 0.10)),
    dict(section='martele',    side=-1, end=-1, pans=(1, 14, 7, 16), paint=(0.15, 0.62, 0.30)),
]
SEATS = [(1.15, 0.78), (1.15, -0.78), (-1.25, 0.78), (-1.25, -0.78)]      # in the car: ahead of its middle, to the left


def ss(x):
    """0 to 1 smoothly as x goes from 0 to 1 (numbers or arrays)."""
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def ramp(x, e=0.15):
    """0 to 1 in a straight line with rounded ends."""
    x = np.clip(x, 0.0, 1.0)
    return np.where(x < e, x * x / (2 * e * (1 - e)), np.where(x > 1 - e, 1 - (1 - x) ** 2 / (2 * e * (1 - e)), (x - e / 2) / (1 - e)))


def glide(t, kt, kv):
    """Through the points (kt, kv) smoothly and never past them (a monotone cubic), level at both ends."""
    kt, kv = np.asarray(kt, float), np.asarray(kv, float)
    h = np.diff(kt)
    dl = np.diff(kv) / h
    m = np.zeros(len(kt))
    for i in range(1, len(kt) - 1):
        if dl[i - 1] * dl[i] > 0.0:
            w1, w2 = 2.0 * h[i] + h[i - 1], h[i] + 2.0 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / dl[i - 1] + w2 / dl[i])
    i = np.clip(np.searchsorted(kt, t, side='right') - 1, 0, len(kt) - 2)
    x = np.clip((t - kt[i]) / h[i], 0.0, 1.0)
    return ((2 * x ** 3 - 3 * x ** 2 + 1) * kv[i] + (x ** 3 - 2 * x ** 2 + x) * h[i] * m[i]
            + (-2 * x ** 3 + 3 * x ** 2) * kv[i + 1] + (x ** 3 - x ** 2) * h[i] * m[i + 1])


def hann(a, n):
    """The rows of a, each averaged over n of them (a Hann window)."""
    ker = np.hanning(int(n) | 1)
    pad = len(ker) // 2
    a = np.asarray(a, float)
    one = lambda c: np.convolve(np.pad(c, pad, mode='edge'), ker / ker.sum(), mode='valid')
    return one(a) if a.ndim == 1 else np.stack([one(a[:, j]) for j in range(a.shape[1])], 1)


# ------------------------------------------------------------------------------------------ the ride
class Ride:
    """The friends' car along the track at every moment, and the track: its plan (a closed loop that is
    as long as the ride, so the cars stop where they started) and the height of its rails."""

    def __init__(self, tempo_map, music_end, total):
        sec = pw.seconds_of(tempo_map)
        b, m = np.array([x for x, _ in tempo_map], float), np.array([y for _, y in tempo_map], float)
        tb = np.array([sec(x) for x in b])
        self.total, self.end = total, music_end
        self.ts = ts = np.arange(0.0, total + 1.0, 1.0 / 60.0)
        # the tempo at every moment, as a part of the tempo the piece starts at
        grid = np.linspace(0.0, max(b[-1], 1.0) * 1.2 + 40.0, 6000)
        beat = np.interp(ts, [sec(x) for x in grid], grid)
        f = (60.0 / np.interp(beat, b, 60.0 / m)) / m[0] if len(b) > 1 else np.ones_like(ts)
        slowing = len(m) > 1 and m[-1] < 0.98 * m[-2]         # the piece's ritard: its last point
        body = len(m) - 1 if slowing else len(m)
        self.hill = None
        if body > 2:
            lo = int(np.argmin(m[:body]))
            hi = lo + int(np.argmax(m[lo:body]))
            if m[lo] < 0.97 * m[0] and m[hi] > 1.03 * m[0] and hi > lo:
                c, e = lo, hi
                while c > 0 and m[c - 1] > m[c]:
                    c -= 1
                while e < body - 1 and m[e + 1] < m[e]:
                    e += 1
                self.hill = dict(c=tb[c], t=tb[lo], b=tb[hi], e=tb[e])
        k = np.ones_like(ts)
        if self.hill:
            H = self.hill
            span = H['t'] - H['c']
            ease = min(6.0, span / 4.0)
            # the lift's speed: what makes the climb CLIMB_DEG at its steepest (ramp() is 1 / 0.85 as steep as its average),
            # allowing for what the car covers as it slows to that speed
            need = HT / (0.85 * math.tan(math.radians(CLIMB_DEG)))
            lift = float(np.clip((need / V0 - ease / 2.0) / (span - ease / 2.0), 0.08, 0.8))
            plunge = (math.pi / 2.0) * (HB + HT - HLOW) / math.tan(math.radians(DROP_DEG))
            H['d'] = H['t'] + min(plunge / (V0 * (lift + FAST) / 2.0), 0.5 * (H['b'] - H['t']))
            H['lift'] = lift
            k = np.where(ts >= H['c'], 1.0 + (lift - 1.0) * ss((ts - H['c']) / ease), k)
            k = np.where(ts >= H['t'], lift + (FAST - lift) * ss((ts - H['t']) / (H['d'] - H['t'])), k)
            k = np.where(ts >= H['b'], FAST + (1.0 - FAST) * ss((ts - H['b']) / (H['e'] - H['b'])), k)
        if slowing:                                           # the ritard: the cars slow with it, and more
            k = k * np.where(ts >= tb[-2], f / np.interp(tb[-2], ts, f), 1.0) ** 1.5
        self.stop = min(total - 1.0, music_end + 3.0)
        k = k * ss(ts / 5.0) * (1.0 - ss((ts - (music_end - 2.0)) / max(1.0, self.stop - (music_end - 2.0))))
        self.v = V0 * k
        self.dist = np.concatenate(([0.0], np.cumsum((self.v[1:] + self.v[:-1]) / 2.0) / 60.0))
        self.L = L = float(self.dist[-1])
        at = lambda t: float(np.interp(t, ts, self.dist))

        self.sg = sg = np.linspace(0.0, L, int(L / 0.5) + 1)      # every half unit along the track
        ds = sg[1] - sg[0]
        if self.hill:
            sC, sT, sD, sB, sE = (at(H[x]) for x in 'ctdbe')
            kid_end, glide_from = sC, sE
        else:
            kid_end = glide_from = 0.8 * L

        # ---- the plan: a closed loop L round, the station where it starts and ends.  It is drawn by its
        # curvature: a wavering circle, and in the kiddie part the turns
        u = 2 * np.pi * sg / L
        kap = (2 * np.pi / L) * (1.0 + 0.45 * np.cos(2 * u + 0.4) + 0.40 * np.cos(3 * u + 1.1) + 0.30 * np.cos(5 * u + 2.0))
        self.turns = None
        lb, lh = BEND[0], 2 * np.pi * HELIX_R / (1.0 - HELIX_RAMP)
        zone = 5 * lb + GAP + lh + GAP + 3 * lb
        if kid_end - 130.0 > zone:
            z0 = float(np.clip(at(TURNS_AT * music_end) - zone / 2.0, 70.0, kid_end - 60.0 - zone))
            amp = 2.0 * math.radians(BEND[1]) / lb

            def bends(x, parts):                              # each bend the other way from the one before; the half ones keep the line
                for part in parts:
                    kap[:] += part * amp * np.where((sg >= x) & (sg < x + lb), np.sin(np.pi * (sg - x) / lb) ** 2, 0.0)
                    x += lb
                return x
            b0 = bends(z0, (0.5, -1.0, 1.0, -1.0, 0.5))
            h0 = b0 + GAP
            bump = np.sin(np.pi / 2.0 * np.clip(np.minimum(sg - h0, h0 + lh - sg) / (HELIX_RAMP * lh), 0.0, 1.0)) ** 2
            kap += bump * 2 * np.pi / (bump.sum() * ds)       # the helix: once round, to the left as the loop goes
            c0 = h0 + lh + GAP
            self.turns = dict(a=z0, b=b0, h0=h0, h1=h0 + lh, c=c0, d=bends(c0, (-0.5, 1.0, -0.5)))

        def run(k):
            th = np.concatenate(([0.0], np.cumsum((k[1:] + k[:-1]) / 2.0) * ds)) + np.pi / 2.0
            mid = (th[1:] + th[:-1]) / 2.0
            return th, np.concatenate(([0.0], np.cumsum(np.cos(mid)) * ds)), np.concatenate(([0.0], np.cumsum(np.sin(mid)) * ds))
        th = run(kap)[0]
        kap -= (th[-1] - th[0] - 2 * np.pi * (2 if self.turns else 1)) / L          # it comes back pointing the way it left
        c1, s1 = np.cos(u), np.sin(u)
        ab = np.zeros(2)
        miss = lambda ab: np.array([a[-1] for a in run(kap + ab[0] * c1 + ab[1] * s1)[1:]])
        for _ in range(8):                                    # and to where it left from: Newton, on a slow lean of the whole loop
            m0 = miss(ab)
            J = np.stack([(miss(ab + e) - m0) / 1e-7 for e in (np.array([1e-7, 0.0]), np.array([0.0, 1e-7]))], 1)
            ab = ab - np.linalg.solve(J, m0)
        self.kap = kap = kap + ab[0] * c1 + ab[1] * s1
        th, x, y = run(kap)
        self.open = float(np.hypot(x[-1], y[-1]))
        self.R = L / (2 * np.pi)
        self.px, self.py = x - x[:-1].mean(), y - y[:-1].mean()
        self.tx, self.ty = np.cos(th), np.sin(th)
        cross = None
        if self.turns:                                        # where the helix passes over itself: the track under, and the track over
            Z = self.turns
            idx = np.arange(*np.searchsorted(sg, (Z['h0'] - 12.0, Z['h1'] + 12.0)))
            d = np.hypot(self.px[idx][:, None] - self.px[idx][None, :], self.py[idx][:, None] - self.py[idx][None, :])
            near = (d < 2.0 * (W + GAUGE) + 1.0) & ((idx[None, :] - idx[:, None]) * ds > 30.0)
            if near.any():
                under, over = idx[near.any(axis=1)], idx[near.any(axis=0)]
                cross = tuple(float(sg[k]) for k in (under.min(), under.max(), over.min(), over.max()))
                Z['under'], Z['over'] = cross[:2], cross[2:]

        # ---- the height of the rails
        h = HS + (HB - HS) * ss((sg - 8.0) / 24.0)
        env = ss((sg - 30.0) / 25.0) * (1.0 - ss((sg - (kid_end - 30.0)) / 25.0))
        if cross:                                             # level under the crossing, and up round the helix to pass over it
            ua, ub, oa, ob = cross
            env = env * (1.0 - ss((sg - (ua - 30.0)) / 20.0) * (1.0 - ss((sg - (ob + HELIX_DOWN - 12.0)) / 20.0)))
        h = h + AK * (0.75 + 0.25 * np.sin(2 * np.pi * sg / 230.0)) * np.sin(2 * np.pi * (sg - 30.0) / WK) * env
        if cross:
            h = h + HELIX_UP * (ss((sg - (ub + 1.0)) / (oa - ub - 2.0)) - ss((sg - (ob + 1.0)) / HELIX_DOWN))
        self.camel = []
        if self.hill:
            h = np.where(sg >= sC, HB + HT * ramp((sg - sC) / (sT - sC)), h)
            h = np.where(sg >= sT, HLOW + (HB + HT - HLOW) * (1.0 + np.cos(np.pi * np.clip((sg - sT) / (sD - sT), 0, 1))) / 2.0, h)
            room = sB - sD
            if room > 60.0:                                   # camelbacks, each CAMEL_RATIO of the one before, that fill the room exactly
                n = min(range(2, 8), key=lambda n: abs(room * (1 - CAMEL_RATIO) / (1 - CAMEL_RATIO ** n) - CAMEL_FIRST))
                first = room * (1 - CAMEL_RATIO) / (1 - CAMEL_RATIO ** n)
                x0 = sD
                for i in range(n):
                    ln = first * CAMEL_RATIO ** i
                    top = min(ln * math.tan(math.radians(CAMEL_DEG)) / math.pi, 0.6 * HT * CAMEL_RATIO ** i)
                    h = np.where((sg >= x0) & (sg < x0 + ln), HLOW + top * np.sin(np.pi * (sg - x0) / ln) ** 2, h)
                    self.camel.append((x0, ln, top))
                    x0 += ln
            h = np.where(sg >= sB, HLOW + (HG - HLOW) * ss((sg - sB) / (sE - sB)), h)
        top = HG if self.hill else HB
        h = np.where(sg >= glide_from, top + (HS - top) * ss((sg - glide_from) / (L - 20.0 - glide_from)), h)
        self.h = h
        self.slope = np.gradient(h, sg)
        # ---- the lean into the turns: with the curvature, and with the square of the speed the cars pass at
        pace = np.interp(sg, self.dist, self.v) / V0
        self.bank = hann(np.clip(BANK * kap * pace ** 2, -BANK_MAX, BANK_MAX), 8.0 / ds)

    def s(self, t):
        return float(np.interp(t, self.ts, self.dist))

    def speed(self, t):
        return float(np.interp(t, self.ts, self.v))

    def frame(self, s, lat=0.0):
        """At s along the track and lat to its left: the place (on the rails), the way the track runs
        (level), the way to its left (level), and its slope."""
        s = s % self.L
        f = lambda a: float(np.interp(s, self.sg, a))
        T = Vector((f(self.tx), f(self.ty), 0.0)).normalized()
        N = Vector((-T.y, T.x, 0.0))
        return Vector((f(self.px), f(self.py), f(self.h))) + N * lat, T, N, f(self.slope)

    def pose(self, s, lat):
        """A car's matrix: on the rails at s, pointing along them and leaning with them."""
        P, T, N, slope = self.frame(s, lat)
        b = float(np.interp(s % self.L, self.sg, self.bank))
        X = (T + Vector((0.0, 0.0, slope))).normalized()
        Y = N * math.cos(b) - X.cross(N).normalized() * math.sin(b)
        Z = X.cross(Y).normalized()
        return Matrix(((X.x, Y.x, Z.x, P.x), (X.y, Y.y, Z.y, P.y), (X.z, Y.z, Z.z, P.z), (0.0, 0.0, 0.0, 1.0)))

    def points(self, s, lat=0.0):
        """frame() for many places at once: the places on the rails, as rows of x, y, z."""
        s = np.asarray(s, float) % self.L
        f = lambda a: np.interp(s, self.sg, a)
        tx, ty = f(self.tx), f(self.ty)
        n = np.hypot(tx, ty)
        return np.stack((f(self.px) - ty / n * lat, f(self.py) + tx / n * lat, f(self.h)), -1)

    def when(self, s):
        """The moment the friends are at s."""
        return float(np.interp(s, self.dist, self.ts))

    def crossings(self):
        """The least height between two parts of the track that run one over the other (None: none do)."""
        k = np.arange(0, len(self.sg), 4)
        d = np.hypot(self.px[k][:, None] - self.px[k][None, :], self.py[k][:, None] - self.py[k][None, :])
        gap = np.abs(self.sg[k][:, None] - self.sg[k][None, :])
        both = (d < 2.0 * (W + GAUGE) + 1.0) & (np.minimum(gap, self.L - gap) > 30.0)
        return float(np.abs(self.h[k][:, None] - self.h[k][None, :])[both].min()) if both.any() else None

    def check(self):
        deg = np.degrees(np.arctan(self.slope))
        print(f'[coaster] the track is {self.L:.0f} units round (a loop about {2 * self.R:.0f} across; its ends meet to {self.open:.4f}); '
              f'the cars stop at {self.stop:.1f} s; rails from {self.h.min():.1f} to {self.h.max():.1f} high')
        m = lambda t: f'{int(t // 60)}:{t % 60:04.1f}'
        if self.turns:
            Z, w = self.turns, self.when
            tight = 1.0 / np.abs(self.kap).max()
            print(f'  the turns  {m(w(Z["a"]))} to {m(w(Z["d"]))}: S-bends to {m(w(Z["b"]))}, the helix {m(w(Z["h0"]))} to {m(w(Z["h1"]))}, '
                  f'S-bends from {m(w(Z["c"]))}; the tightest turn {tight:.1f} units, the most lean {np.degrees(np.abs(self.bank).max()):.0f} degrees')
            if 'under' in Z:
                over = self.crossings()
                print(f'  the helix passes over itself: under at {m(w(Z["under"][0]))} to {m(w(Z["under"][1]))}, over at {m(w(Z["over"][0]))} to '
                      f'{m(w(Z["over"][1]))}; the least height between tracks that cross, anywhere, {over:.1f}')
            else:
                print('  the helix does not pass over itself')
        else:
            print('  no turns: the kiddie part is too short for them')
        if not self.hill:
            print('[coaster] the tempo map has no slowing followed by a speeding up: small hills and the glide, no big hill')
            return
        H = self.hill
        part = lambda a, b: (self.sg >= self.s(a)) & (self.sg <= self.s(b))
        print(f'  cruise     0:00.0 to {m(H["c"])}   {self.s(H["c"]):6.0f} units at {V0:.1f} a second; small hills to {deg[part(0, H["c"])].max():.0f} degrees')
        print(f'  climb      {m(H["c"])} to {m(H["t"])}   {self.s(H["t"]) - self.s(H["c"]):6.0f} units at {V0 * H["lift"]:.2f} a second; '
              f'{HT:.0f} up, {deg[part(H["c"], H["t"])].max():.0f} degrees at the steepest')
        print(f'  plunge     {m(H["t"])} to {m(H["d"])}   {self.s(H["d"]) - self.s(H["t"]):6.0f} units; {deg[part(H["t"], H["d"])].min():.0f} degrees at the steepest; '
              f'{V0 * FAST:.0f} a second at the bottom')
        print(f'  camelbacks {m(H["d"])} to {m(H["b"])}   {self.s(H["b"]) - self.s(H["d"]):6.0f} units; '
              + (', '.join(f'{top:.0f}' for _, _, top in self.camel) + ' high' if self.camel else 'none: no room'))
        print(f'  easing     {m(H["b"])} to {m(H["e"])}   {self.s(H["e"]) - self.s(H["b"]):6.0f} units')
        print(f'  glide      {m(H["e"])} to {m(self.stop)}   {self.L - self.s(H["e"]):6.0f} units, {HG:.1f} down to {HS:.1f}')


# ------------------------------------------------------------------------------------------ the cars
class Cars:
    """How far ahead of the friends (behind, if negative) each players' car is at every frame."""

    def __init__(self, ride, piece, n_frames):
        ft = np.arange(n_frames + 2) / FPS
        count = []
        for car in CARS:                                      # how many of the section's players are in, at every frame
            n = np.zeros(len(ft))
            for pan in car['pans']:
                for a, b in piece[pan]['spells'] if pan in piece else []:
                    n += (ft >= a - 1.0) & (ft <= b + 0.5)
            ker = np.hanning(int(8 * FPS) | 1)
            count.append(np.convolve(np.pad(n, len(ker) // 2, mode='edge'), ker / ker.sum(), mode='valid'))
        count = np.array(count)
        most = np.maximum(count.max(axis=0), 0.5)
        self.part = np.clip(count / most, 0.0, 1.0)           # 1: as many in as any section has
        self.off = np.zeros_like(count)
        speed = np.interp(ft, ride.ts, ride.v)
        for j, car in enumerate(CARS):
            goal = car['end'] * (SLOT + AWAY * (1.0 - self.part[j]))
            x, v, out = float(goal[0]), 0.0, self.off[j]
            for i in range(len(ft)):                          # it follows its place, and never faster than the friends are going
                out[i] = x
                v += (FOLLOW ** 2 * (goal[i] - x) - 2.0 * FOLLOW * v) / FPS
                lim = 0.6 * speed[i] + 0.05
                v = min(lim, max(-lim, v))
                x += v / FPS
        ker = np.hanning(int(6 * FPS) | 1)
        self.spread = np.convolve(np.pad(np.abs(self.off).max(axis=0), len(ker) // 2, mode='edge'), ker / ker.sum(), mode='valid')

    def at(self, t):
        f = min(max(t * FPS, 0.0), self.off.shape[1] - 1.001)
        k, u = int(f), f - int(f)
        return self.off[:, k] * (1 - u) + self.off[:, k + 1] * u, float(self.spread[k] * (1 - u) + self.spread[k + 1] * u)

    def check(self):
        for j, car in enumerate(CARS):
            x = np.abs(self.off[j])
            print(f'  {car["section"]:10s} car: alongside {np.mean(x < SLOT + 0.15 * AWAY):4.0%} of the ride, away {np.mean(x > SLOT + 0.85 * AWAY):4.0%}; '
                  f'{"ahead" if car["end"] > 0 else "behind"}, on the {"inside" if car["side"] > 0 else "outside"} track')


def build_car(name, length, width, paint, friends=False):
    """A car with its middle on the rails at the origin, pointing along +x."""
    m = pw.Mesh()
    body = pw.mat(name + ' paint', paint, rough=0.45, sheen=0.1)
    trim = pw.mat('car trim', (0.96, 0.94, 0.88), rough=0.5, sheen=0.1)
    dark = pw.mat('car wheel', (0.03, 0.03, 0.03), rough=0.5, sheen=0.0)
    wall = 0.42 if not friends else 0.30
    m.box((0, 0, FLOOR - 0.12), (length, width, 0.24), body)
    for sy in (-1, 1):
        m.box((0, sy * (width / 2 - 0.06), FLOOR + wall / 2), (length, 0.12, wall), body)
        m.box((0, sy * (width / 2 - 0.06), FLOOR + wall + 0.04), (length + 0.06, 0.18, 0.08), trim)
    for sx in (-1, 1):
        m.box((sx * (length / 2 - 0.06), 0, FLOOR + wall / 2), (0.12, width, wall), trim)
    m.ell((length / 2, 0, FLOOR + 0.12), (0.45, width * 0.46, 0.34), body)
    for x in (-0.32 * length, 0.32 * length):
        for sy in (-1, 1):
            m.cyl((x, sy * GAUGE - 0.07, 0.19), (x, sy * GAUGE + 0.07, 0.19), 0.19, dark, seg=14)
    if friends:                                               # a bench, so that they are seen over the side, and a bar to hold
        m.box((-0.15, 0, FLOOR + BENCH / 2), (1.0, width - 0.3, BENCH), trim)
        m.cyl((0.60, -width / 2 + 0.1, FLOOR + BENCH + 0.62), (0.60, width / 2 - 0.1, FLOOR + BENCH + 0.62), 0.04, trim, seg=8)
        for sy in (-1, 1):
            m.cyl((0.60, sy * (width / 2 - 0.1), FLOOR), (0.60, sy * (width / 2 - 0.1), FLOOR + BENCH + 0.62), 0.04, trim, seg=8)
    return m.obj(name)


class Musician:
    """One player in its car: it stands in its seat, turned a little towards the friends, and plays."""

    def __init__(self, pan, info, car, seat, turn):
        self.pan = pan
        self.__dict__.update(info)
        self.parts = pw.build_animal(self.animal, self.animal)
        self.prop, self.pose = pw.build_prop(self.name, self.parts)
        self.seat, self.turn = seat, turn
        self.parts['root'].parent = car

    def apply(self, t):
        P = self.parts
        i = int(np.searchsorted(self.att, t, side='right')) - 1
        since = t - self.att[i] if i >= 0 else 99.0
        hit = math.exp(-since / 0.09) if since < 0.7 else 0.0
        sounding = i >= 0 and t < self.end[max(0, i - 3):i + 1].max()
        wind = self.style == 'wind'
        sz, root = P['size'], P['root']
        root.location = (self.seat[0], self.seat[1], FLOOR)
        root.rotation_euler = (0.0, 0.10 * hit if wind else 0.0, self.turn)
        puff = 0.035 * (1.0 if sounding and wind else 0.0) + 0.012 * math.sin(t * 2.2 + self.pan)
        root.scale = (sz * (1.0 + puff), sz * (1.0 + puff), sz * (1.0 - 0.07 * hit - 0.5 * puff))
        aL, aR, move = self.pose
        dl = move * hit if i % 2 == 0 else 0.0
        dr = move * hit if i % 2 == 1 else 0.0
        if wind:
            dl = dr = move * (0.5 + 0.5 * math.sin(t * 9.0 + self.pan)) * (1.0 if sounding else 0.0)
        elif self.style == 'bow':
            dl, dr = 0.0, 0.0
        P['armL'].rotation_euler = (0.0, math.radians(aL + dl), 0.0)
        P['armR'].rotation_euler = (0.0, math.radians(aR + dr), 0.55 * hit * (1 if i % 2 else -1) if self.style == 'bow' else 0.0)


# ---------------------------------------------------------------------------------------- the camera
class Camera:
    """Where the camera is and where it looks, at every frame.  A view is given from the friends: az degrees
    round from dead ahead of them (90 the outside of the loop, 180 behind, 270 the inside), how far away,
    and how far above them.  'Ahead' is the line of the track over LOOK each way, so the camera does not
    swing with every bend."""

    def __init__(self, ride, cars, n_frames):
        ft = np.arange(n_frames + 2) / FPS
        s, v = np.interp(ft, ride.ts, ride.dist), np.interp(ft, ride.ts, ride.v)
        P = ride.points(s)
        T = (ride.points(s + LOOK) - ride.points(s - LOOK))[:, :2]
        T /= np.hypot(T[:, 0], T[:, 1])[:, None]
        self.keys = K = np.array(self.plan(ride))
        az = np.radians(glide(ft, K[:, 0], K[:, 1]))
        d = glide(ft, K[:, 0], K[:, 2]) + 6.0 * np.minimum(1.0, cars.spread[:len(ft)] / (SLOT + AWAY)) + 4.0 * ss((v / V0 - 1.2) / 1.5)
        eye = np.empty_like(P)
        eye[:, 0] = P[:, 0] + d * (np.cos(az) * T[:, 0] + np.sin(az) * T[:, 1])
        eye[:, 1] = P[:, 1] + d * (np.cos(az) * T[:, 1] - np.sin(az) * T[:, 0])
        # 'up' is above the friends, or above the track abreast of the camera where that is higher (the hill behind them on the plunge)
        level = hann(ride.h, 20.0 / (ride.sg[1] - ride.sg[0]))
        rise = np.interp((s + d * np.cos(az)) % ride.L, ride.sg, level) - np.interp(s % ride.L, ride.sg, level)
        eye[:, 2] = P[:, 2] + glide(ft, K[:, 0], K[:, 3]) + 0.5 * (rise + np.sqrt(rise ** 2 + 1.0)) - 0.5
        # over the track it stays OVER above the rails, and under track that is well above it (the helix's upper
        # level) UNDER below them; less so the further to the side of that track it is
        k = np.arange(0, len(ride.sg), 4)
        hk = ride.h[k][None, :]
        upper = np.zeros(len(k), bool)                        # the only track it may go under
        if ride.turns and 'over' in ride.turns:
            upper = (ride.sg[k] > ride.turns['over'][0] - 12.0) & (ride.sg[k] < ride.turns['over'][1] + 12.0)
        self.upper = upper
        need, cap = np.zeros(len(ft)), np.zeros(len(ft))
        for a in range(0, len(ft), 800):
            e = eye[a:a + 800]
            soft = 8.0 * np.maximum(0.0, np.hypot(e[:, None, 0] - ride.px[k][None, :], e[:, None, 1] - ride.py[k][None, :]) - (W + GAUGE + 1.2))
            above = upper[None, :] & (hk - 2.0 > e[:, None, 2])
            need[a:a + 800] = np.where(above, -1e9, hk + OVER - soft).max(axis=1)
            cap[a:a + 800] = np.where(above, hk - UNDER + soft, 1e9).min(axis=1)
        need = np.maximum(need, 1.2)
        cap = np.maximum(cap, need)
        self.pushed = np.maximum(0.0, need - eye[:, 2]) + np.maximum(0.0, eye[:, 2] - cap)
        z = need + 0.5 * np.logaddexp(0.0, (eye[:, 2] - need) / 0.5)                # the higher of the two, without a corner
        eye[:, 2] = np.clip(hann(np.minimum(z, cap), 0.5 * FPS), need - 0.5, cap + 0.3)
        aim = P + np.concatenate((T * 1.5, np.full((len(ft), 1), 1.3)), 1)
        self.eye, self.aim = eye, hann(aim, 0.4 * FPS)
        self.ft, self.az = ft, az

    def plan(self, ride):
        """The views, as (time, az, away, up) points for glide(): each view is held from one point to the
        next, and the camera sweeps from a view to the one after."""
        K = []

        def hold(t0, t1, az, d, up, drift=8.0):
            """The view (az, d, up) from t0 to t1, turning by drift degrees meanwhile; it goes there the short way round."""
            if K:
                t0 = max(t0, K[-1][0] + 2.0)
                az += 360.0 * round((K[-1][1] - az) / 360.0)
            K.append((t0, az, d, up))
            K.append((max(t1, t0 + 1.0), az + drift, d, up))

        def tour(t0, t1, views):
            slot = (t1 - t0) / len(views)
            for i, view in enumerate(views):
                hold(t0 + i * slot + min(6.0, 0.4 * slot), t0 + (i + 1) * slot, *view)
        side, behind, inside, quarter, front, out_quarter = (95, 14, 3.4), (175, 11, 6.5), (275, 13, 4.2), (320, 14, 3.8), (358, 15, 4.8), (40, 15, 4.2)
        H, Z, w, stop = ride.hill, ride.turns, ride.when, ride.stop
        cruise = H['c'] if H else stop - 0.25 * stop
        hold(0.0, 9.0, 55, 20, 6.0, 6)                        # the station, from the outside and a little ahead
        if Z:
            ta, tb, th0, th1, td = (w(Z[x]) for x in ('a', 'b', 'h0', 'h1', 'd'))
            tour(9.0, ta - 1.0, [side, behind, inside, quarter][:max(1, int((ta - 10.0) / 12.0))])
            tu = w(Z['under'][1]) if 'under' in Z else th0 + 6.0
            hold(ta + 3.0, tb - 5.0, 358, 16, 5.0)            # head on through the S-bends
            hold(th0 - 4.0, tu - 1.0, 0, 15, 3.2, 0)          # lower, and so ahead of them under the helix's way out, where it passes over
            hold(tu + 7.0, th1 - 2.0, 275, 13, 6.0, -12)      # then into the middle of the helix as they go round it
            hold(th1 + 5.0, td + 3.0, 25, 24, 14.0, 14)       # high and ahead: the S-bends, the helix behind them
            rest = [(95, 14, 3.2), front, (275, 12, 4.0), (175, 11, 6.0)]     # behind them last: the climb is next, and it is watched from the side
            tour(td + 3.0, cruise - 2.0, rest[:max(1, int((cruise - td - 5.0) / 12.0))])
        else:
            n = max(1, int((cruise - 11.0) / 18.0))
            tour(9.0, cruise - 2.0, [(side, behind, inside, quarter, front, out_quarter)[i % 6] for i in range(n)])
        if H:
            c, t, d, b, e = (H[x] for x in 'ctdbe')
            if t - c > 55.0:
                hold(c + 8.0, c + 0.33 * (t - c), 98, 25, 1.8, 6)                 # the climb: from far out and level with them, the trestle below
                hold(c + 0.45 * (t - c), t - 22.0, 10, 18, 5.5, -8)               # from up the lift, above its rails there, looking back down it
                hold(t - 14.0, t - 5.0, 95, 24, 2.0, 4)
            else:
                hold(c + 8.0, t - 5.0, 98, 25, 1.8, 6)
            hold(t, d + 2.0, 152, 14, 10.0, 0)                # the top: round behind and above them for the plunge (and clear of the hill behind)
            if b - d > 20.0:
                hold(d + 8.0, d + 0.5 * (b - d), 98, 22, 6.0, -8)                 # the camelbacks from the side, then from ahead
                hold(d + 0.5 * (b - d) + 6.0, b + 1.0, 50, 22, 9.0, -5)
            hold(b + 8.0, b + 0.42 * (e - b), 95, 16, 4.5)
            hold(b + 0.42 * (e - b) + 7.0, e - 4.0, 175, 12, 4.5)
            g0 = e
        else:
            g0 = cruise
        span = stop - g0                                      # the glide home
        hold(g0 + 4.0, g0 + 0.16 * span, 275, 13, 4.0)
        hold(g0 + 0.22 * span, g0 + 0.34 * span, 320, 14, 4.0)
        hold(g0 + 0.40 * span, g0 + 0.50 * span, 358, 15, 4.8, 4)
        hold(g0 + 0.56 * span, g0 + 0.64 * span, 95, 14, 3.4)
        hold(g0 + 0.71 * span, g0 + 0.82 * span, 155, 26, 15.0, -10)              # high behind them: the station ahead
        hold(stop - 5.0, ride.total + 5.0, 60, 23, 6.5, 0)    # and the stop, much as the start was
        return K

    def at(self, t):
        f = min(max(t * FPS, 0.0), len(self.ft) - 1.001)
        k, u = int(f), f - int(f)
        return Vector(self.eye[k] * (1 - u) + self.eye[k + 1] * u), Vector(self.aim[k] * (1 - u) + self.aim[k + 1] * u)

    def check(self, ride, cars):
        m = lambda t: f'{int(t // 60)}:{t % 60:04.1f}'
        n = len(self.ft) - 2
        eye = self.eye[:n]
        s = np.interp(self.ft[:n], ride.ts, ride.dist)
        near = np.linalg.norm(eye - (ride.points(s) + np.array([0.0, 0.0, 1.5])), axis=1)
        for j, car in enumerate(CARS):
            near = np.minimum(near, np.linalg.norm(eye - (ride.points(s + cars.off[j][:n], car['side'] * W) + np.array([0.0, 0.0, 1.5])), axis=1))
        pace = np.linalg.norm(np.diff(eye, axis=0), axis=1) * FPS
        k = np.arange(0, len(ride.sg), 4)
        low = under = np.inf
        for a in range(0, n, 800):                            # the least it is above rails it is over, and below rails it is under
            e = eye[a:a + 800]
            gap = np.hypot(e[:, None, 0] - ride.px[k][None, :], e[:, None, 1] - ride.py[k][None, :])
            dz = np.where(gap < W + GAUGE + 1.0, e[:, None, 2] - ride.h[k][None, :], np.nan)
            low = min(low, float(np.nanmin(np.where(dz >= 0.0, dz, np.inf))))
            under = min(under, float(np.nanmin(np.where(dz < 0.0, -dz, np.inf))))
        moved = self.pushed[:n] > 0.3
        edges = np.flatnonzero(np.diff(np.concatenate(([0], moved.astype(int), [0]))))
        spells = ', '.join(f'{m(self.ft[a])} to {m(self.ft[b - 1])}' for a, b in zip(edges[0::2], edges[1::2]))
        print(f'  the camera: {len(self.keys) // 2} views; never nearer than {near.min():.1f} to a car (at {m(self.ft[near.argmin()])}); '
              f'{eye[:, 2].min():.1f} to {eye[:, 2].max():.1f} above the ground; at most {pace.max():.0f} units a second '
              f'(at {m(self.ft[pace.argmax()])}); over track it is at least {low:.1f} above the rails'
              + (f', under track at least {under:.1f} below them' if np.isfinite(under) else ''))
        jolt = np.linalg.norm(np.diff(eye, 2, axis=0), axis=1) * FPS ** 2
        print(f'    its sharpest change of pace {jolt.max():.0f} units a second a second (at {m(self.ft[jolt.argmax()])}); '
              f'kept clear of track, by at most {self.pushed.max():.1f}, at: {spells or "never"}')
        names = ((337.5, 'ahead'), (22.5, 'ahead, outside'), (67.5, 'outside'), (112.5, 'behind, outside'), (157.5, 'behind'),
                 (202.5, 'behind, inside'), (247.5, 'inside'), (292.5, 'ahead, inside'))
        for i in range(0, len(self.keys), 2):
            (t0, az, d, up), t1 = self.keys[i], self.keys[i + 1][0]
            where = [name for lo, name in names if (az % 360.0 - lo) % 360.0 < 45.0][0]
            print(f'    {m(t0)} to {m(min(t1, ride.total))}  {where:16s} {d:4.0f} away, {up:4.1f} up')


# ----------------------------------------------------------------------------------------- the world
def build_world(ride, rng, camera):
    """The rails, ties and trestle of the three tracks, the station, the ground and what grows on it, the
    sky and the sun."""
    scene = bpy.context.scene
    S = pw.Scatter
    U = rng.uniform
    L, sg = ride.L, ride.sg
    C = np.stack((ride.px, ride.py), 1)
    N2 = np.stack((-ride.ty, ride.tx), 1)

    def xyz(idx, lat, dz=0.0, off=0.0):
        """Points by the track whose middle is lat to the left: off further left and dz up, both leaning with it."""
        c, s_ = np.cos(ride.bank[idx]), np.sin(ride.bank[idx])
        return np.concatenate((C[idx] + N2[idx] * (lat + off * c + dz * s_)[:, None], (ride.h[idx] + dz * c - off * s_)[:, None]), 1)

    def crowded(p, s_here, r, lower=None):
        """Which of the places p (rows of x, y), put there from s_here along the track, are within r of
        another part of it (with lower: of a part that much lower than the track at s_here)."""
        k = np.arange(0, len(sg), 2)
        out = np.zeros(len(p), bool)
        for a in range(0, len(p), 400):
            q, sh = p[a:a + 400], s_here[a:a + 400]
            gap = np.abs(sh[:, None] - sg[k][None, :])
            hit = (np.hypot(q[:, None, 0] - C[k][None, :, 0], q[:, None, 1] - C[k][None, :, 1]) < r) & (np.minimum(gap, L - gap) > 25.0)
            if lower is not None:
                hit &= ride.h[k][None, :] < np.interp(sh, sg, ride.h)[:, None] - lower
            out[a:a + 400] = hit.any(axis=1)
        return out

    # ---- rails and ties: a point every unit along the track
    step = max(1, int(round(1.0 / (sg[1] - sg[0]))))
    idx = np.arange(0, len(sg), step)
    idx[-1] = len(sg) - 1
    g = S()
    for lat0, col in ((0.0, (0.80, 0.10, 0.08)), (W, (0.10, 0.30, 0.75)), (-W, (0.95, 0.72, 0.10))):
        for side in (-GAUGE, GAUGE):
            p = xyz(idx, lat0, off=side)
            g.tubes(p[:-1], p[1:], 0.07, 0.07, col, seg=6, ends=False)
    g.obj('rails', pw.mat_vcol('rail paint', rough=0.4, sheen=0.1))
    g = S()
    for lat0 in (0.0, W, -W):
        g.tubes(xyz(idx, lat0, -0.13, -GAUGE - 0.25), xyz(idx, lat0, -0.13, GAUGE + 0.25), 0.09, 0.09, (0.36, 0.22, 0.10), seg=4)
    g.obj('ties', pw.mat_vcol('tie wood', rough=0.8, sheen=0.1), smooth=False)

    # ---- the trestle: a bent every 7 units (two posts and a beam under the three tracks), ledgers and
    # braces from bent to bent every 8 units of height
    g = S()
    white = (0.93, 0.92, 0.88)
    bi = np.arange(0, len(sg) - 1, int(round(7.0 / (sg[1] - sg[0]))))
    out = W + GAUGE + 0.9
    foot = lambda k, sy: C[k] + N2[k] * sy * out
    # no bent where its posts would stand in the way of track that passes underneath (the helix): the track spans it
    bi = bi[~(crowded(foot(bi, 1), sg[bi], W + CAR[1] / 2 + 0.8, lower=2.0) | crowded(foot(bi, -1), sg[bi], W + CAR[1] / 2 + 0.8, lower=2.0))]
    tops = ride.h[bi] - 0.30 - (GAUGE + 0.35) * np.abs(np.sin(ride.bank[bi]))          # under the low end of the leaning ties
    posts = {sy: np.concatenate((foot(bi, sy), tops[:, None]), 1) for sy in (-1, 1)}
    for sy in (-1, 1):
        foot = posts[sy].copy()
        foot[:, 2] = 0.0
        g.tubes(foot, posts[sy], 0.13, 0.11, white, seg=6)
    g.tubes(posts[-1], posts[1], 0.11, 0.11, white, seg=4)
    a0, a1, b0, b1 = [], [], [], []
    for i in range(len(bi)):
        j = (i + 1) % len(bi)
        for lev in np.arange(8.0, tops[i] - 2.0, 8.0):
            lo = lambda sy, k, z: np.array([posts[sy][k][0], posts[sy][k][1], z])
            a0.append(lo(-1, i, lev)), a1.append(lo(1, i, lev))                   # across the bent
            for sy in (-1, 1):
                if lev < tops[j] - 0.5:                                           # along to the next bent, and a brace up to it
                    a0.append(lo(sy, i, lev)), a1.append(lo(sy, j, lev))
                    b0.append(lo(sy, i, lev - 8.0 if lev > 8.0 else 0.0)), b1.append(lo(sy, j, lev))
    if a0:
        g.tubes(np.array(a0), np.array(a1), 0.07, 0.07, white, seg=4)
        g.tubes(np.array(b0), np.array(b1), 0.05, 0.05, white, seg=4)
    g.obj('trestle', pw.mat_vcol('trestle paint', rough=0.7, sheen=0.1), smooth=False)

    # ---- the station: a platform each side of the three tracks, and on the inside a striped canopy
    m = pw.Mesh()
    plank = pw.mat('platform', (0.62, 0.48, 0.30), rough=0.7, sheen=0.1)
    stripe = [pw.mat('canopy red', (0.85, 0.12, 0.10), rough=0.7, sheen=0.3), pw.mat('canopy white', (0.96, 0.95, 0.90), rough=0.7, sheen=0.3)]
    post = pw.mat('station post', (0.93, 0.92, 0.88), rough=0.6, sheen=0.1)
    for n, d in enumerate(np.arange(-19.0, 19.01, 2.0)):
        P, T, N, _ = ride.frame(d)
        rot = Matrix.Rotation(math.atan2(T.y, T.x), 4, 'Z')
        for sy, wide in ((1, 4.4), (-1, 2.4)):
            c = P + N * sy * (W + CAR[1] / 2 + 0.35 + wide / 2)
            m.box((c.x, c.y, (HS + FLOOR) / 2), (2.02, wide, HS + FLOOR), plank, rot=rot)
        c = P + N * (W + CAR[1] / 2 + 0.35 + 2.2)
        m.box((c.x, c.y, HS + 5.4), (2.02, 5.2, 0.14), stripe[n % 2], rot=rot)
        if n % 4 == 0:
            for dy in (-2.0, 2.0):
                q = c + N * dy
                m.cyl((q.x, q.y, HS + FLOOR), (q.x, q.y, HS + 5.4), 0.09, post, seg=8)
    m.obj('station')

    # ---- flags on poles along the inside of the track
    g = S()
    cone = S.shape('cone', 3, 0.02)
    fi = np.arange(int(40 / (sg[1] - sg[0])), len(sg) - int(40 / (sg[1] - sg[0])), int(55 / (sg[1] - sg[0])))
    fi = fi[~crowded(C[fi] + N2[fi] * (W + GAUGE + 2.2), sg[fi], W + CAR[1] / 2 + 3.0)]
    base = np.concatenate((C[fi] + N2[fi] * (W + GAUGE + 2.2), np.zeros((len(fi), 1))), 1)
    tip = base + np.stack((0 * fi, 0 * fi, ride.h[fi] + 4.6), 1)
    g.tubes(base, tip, 0.06, 0.05, (0.93, 0.92, 0.88), seg=5)
    bright = np.array([(0.9, 0.15, 0.12), (0.98, 0.78, 0.10), (0.12, 0.45, 0.85), (0.20, 0.65, 0.30), (0.85, 0.35, 0.75)])
    g.add(cone, tip + np.array([0.0, 0.0, -0.45]) + np.stack((ride.tx[fi], ride.ty[fi], 0 * fi), 1) * 0.55, np.tile([0.45, 0.06, 0.9], (len(fi), 1)),
          rotz=np.arctan2(ride.ty[fi], ride.tx[fi]) + np.pi / 2, col=bright[np.arange(len(fi)) % len(bright)])
    g.obj('flags', pw.mat_vcol('flag', rough=0.8, sheen=0.3), smooth=False)

    # ---- the ground, patches of meadow, trees (none where the camera goes, on the outside near the track)
    g = S()
    far = ride.R * 1.6 + 700.0
    a = np.linspace(0.0, 2 * np.pi, 65)[:-1]
    g.raw(np.stack((far * np.cos(a), far * np.sin(a), np.zeros(64)), 1), np.arange(64), np.array([64]), np.tile((0.27, 0.50, 0.19), (64, 1)))
    g.obj('ground', pw.mat_vcol('ground', rough=1.0, sheen=0.1), shadow=False)
    ico1, ico2 = S.shape('ico', 1), S.shape('ico', 2)

    def beside(n, near_in, far_in, near_out, far_out):
        """n places beside the track: at random along it, between near and far to the inside or the outside."""
        k = rng.integers(0, len(sg), n)
        inside = rng.random(n) < 0.5
        lat = np.where(inside, U(near_in, far_in, n), -U(near_out, far_out, n))
        return C[k] + N2[k] * lat[:, None]

    g = S()
    n = int(L * 2.2)
    p = beside(n, -40.0, 120.0, -40.0, 130.0)
    tint = np.array([(0.33, 0.58, 0.22), (0.22, 0.44, 0.16), (0.42, 0.62, 0.24), (0.80, 0.74, 0.25), (0.78, 0.50, 0.62)])
    big = U(1.5, 5.0, n)
    g.add(ico1, np.concatenate((p, np.full((n, 1), 0.02)), 1), np.stack((big, big * U(0.6, 1.0, n), np.full(n, 0.10)), 1), rotz=U(0, 6.28, n),
          col=tint[rng.choice(len(tint), n, p=[0.36, 0.30, 0.22, 0.07, 0.05])])
    g.obj('meadow', pw.mat_vcol('meadow', rough=1.0, sheen=0.2), shadow=False)
    g = S()
    n = int(L * 0.9)
    p = beside(n, 13.0, 110.0, 26.0, 130.0)
    tall = U(3.5, 9.0, n)
    conifer = rng.random(n) < 0.35
    green = np.array([0.16, 0.42, 0.14]) + U(-0.05, 0.10, (n, 1)) * np.array([1.0, 1.2, 0.5])
    # none on or over the track, none where the camera goes, none between the camera and the friends
    crown = 0.36 * tall
    keep = np.ones(n, bool)
    k = np.arange(0, len(sg), 2)
    look = np.concatenate([camera.eye[::2] + (camera.aim[::2] - camera.eye[::2]) * f for f in (0.0, 0.2, 0.4, 0.6, 0.8)])
    for a in range(0, n, 100):
        q = p[a:a + 100]
        on = (np.hypot(q[:, None, 0] - C[k][None, :, 0], q[:, None, 1] - C[k][None, :, 1]) < (W + GAUGE + 2.5 + crown[a:a + 100])[:, None]).any(axis=1)
        seen = ((np.hypot(q[:, None, 0] - look[None, :, 0], q[:, None, 1] - look[None, :, 1]) < (crown[a:a + 100] + 1.5)[:, None])
                & (look[None, :, 2] < (tall[a:a + 100] + 1.0)[:, None])).any(axis=1)
        keep[a:a + 100] = ~(on | seen)
    print(f'[coaster] {n} trees, less {n - keep.sum()} that would be on the track or in the camera\'s way')
    p, tall, conifer, green, n = p[keep], tall[keep], conifer[keep], green[keep], int(keep.sum())
    base = np.concatenate((p, np.zeros((n, 1))), 1)
    g.tubes(base, base + np.stack((0 * tall, 0 * tall, tall * 0.45), 1), tall * 0.05, tall * 0.035, (0.30, 0.19, 0.10), seg=5)
    q = ~conifer
    g.add(ico2, base[q] + np.stack((0 * tall[q], 0 * tall[q], tall[q] * 0.68), 1), np.stack((tall[q] * 0.36, tall[q] * 0.36, tall[q] * 0.34), 1),
          col=green[q], shade=0.78 + 0.22 * (ico2[0][:, 2] + 1.0) / 2.0)
    fir = S.shape('cone', 8, 0.02)
    g.add(fir, base[conifer] + np.stack((0 * tall[conifer], 0 * tall[conifer], tall[conifer] * 0.62), 1),
          np.stack((tall[conifer] * 0.26, tall[conifer] * 0.26, tall[conifer] * 0.85), 1), col=green[conifer] * 0.8,
          shade=0.75 + 0.25 * (fir[0][:, 2] + 0.5))
    g.obj('trees', pw.mat_vcol('tree', rough=0.95, sheen=0.3))

    # ---- far hills, clouds, the sky and the sun
    g = S()
    n = 46
    ang, rad = np.arange(n) * 6.283 / n + U(-0.05, 0.05, n), ride.R * 1.6 + U(260.0, 520.0, n)
    g.add(ico2, np.stack((rad * np.cos(ang), rad * np.sin(ang), np.full(n, -12.0)), 1), np.stack((U(150, 260, n), U(150, 260, n), U(45, 110, n)), 1),
          col=np.array([0.26, 0.50, 0.24]) + U(0.0, 1.0, (n, 1)) * np.array([0.14, 0.10, 0.28]))
    g.obj('hills', pw.mat_vcol('hill', rough=1.0, sheen=0.0), shadow=False)
    g = S()
    n = 70
    ang, rad, high = U(0, 6.28, n), U(0.3, 2.6, n) * ride.R + 300.0, U(140.0, 300.0, n)
    c = np.stack((rad * np.cos(ang), rad * np.sin(ang), high), 1)
    for k in range(5):
        big = U(40.0, 70.0, n) * (1.0 if k == 0 else U(0.55, 0.8, n))
        g.add(ico2, c + (0 if k == 0 else 1) * np.stack((U(-50, 50, n), U(-50, 50, n), U(-5, 10, n)), 1), np.stack((big, big, 0.42 * big), 1),
              col=(1.0, 1.0, 1.0), shade=0.84 + 0.08 * (ico2[0][:, 2] + 1.0))
    g.obj('clouds', pw.mat_vcol('cloud', rough=1.0, sheen=0.0, emit=0.55), shadow=False)
    world = bpy.data.worlds.new('sky')
    if world.node_tree is None:
        world.use_nodes = True
    nt = world.node_tree
    tc, sep, lift, day = (nt.nodes.new(k) for k in ('ShaderNodeTexCoord', 'ShaderNodeSeparateXYZ', 'ShaderNodeMath', 'ShaderNodeValToRGB'))
    lift.operation = 'MULTIPLY_ADD'
    lift.inputs[1].default_value = lift.inputs[2].default_value = 0.5
    day.color_ramp.elements[0].position, day.color_ramp.elements[1].position = 0.47, 0.8
    day.color_ramp.elements[0].color, day.color_ramp.elements[1].color = (0.80, 0.88, 0.97, 1.0), (0.25, 0.50, 0.98, 1.0)
    bg = nt.nodes.get('Background')
    nt.links.new(tc.outputs['Generated'], sep.inputs[0])
    nt.links.new(sep.outputs['Z'], lift.inputs[0])
    nt.links.new(lift.outputs[0], day.inputs[0])
    nt.links.new(day.outputs['Color'], bg.inputs['Color'])
    bg.inputs['Strength'].default_value = 0.95
    scene.world = world
    sun = bpy.data.objects.new('sun', bpy.data.lights.new('sun', 'SUN'))
    sun.data.energy, sun.data.angle = 4.0, 0.035
    sun.rotation_euler = (math.radians(38), math.radians(12), math.radians(40))
    scene.collection.objects.link(sun)


# ------------------------------------------------------------------------------------- the performance
class Coaster:
    def __init__(self, args, piece, music_end, n_frames):
        self.end = music_end
        self.ride = Ride(args.tempo_points, music_end, max(args.duration, music_end) + 1.0)
        self.cars = Cars(self.ride, piece, n_frames)
        self.camera = Camera(self.ride, self.cars, n_frames)
        if args.check:
            return
        build_world(self.ride, np.random.default_rng(args.seed), self.camera)
        self.wagons, self.players = [], []
        for car in CARS:
            ob = build_car(car['section'] + ' car', CAR[0], CAR[1], car['paint'])
            self.wagons.append(ob)
            for pan, seat in zip(car['pans'], SEATS):
                if pan in piece:
                    self.players.append(Musician(pan, piece[pan], ob, seat, -0.3 * car['side']))
        self.car = build_car('friends car', 2.6, 2.1, (0.85, 0.12, 0.10), friends=True)
        self.friends = [pw.build_animal('Koala', 'Koala'), pw.build_animal('Wombat', 'Wombat')]
        for f in self.friends:
            f['root'].parent = self.car
        cam = bpy.data.objects.new('camera', bpy.data.cameras.new('camera'))
        cam.data.lens, cam.data.clip_end = 30.0, 6000.0
        bpy.context.scene.collection.objects.link(cam)
        bpy.context.scene.camera = self.cam = cam
        print(f'[coaster] {len(self.players)} players in {len(self.wagons)} cars; music ends {music_end:.1f} s')

    def check(self):
        self.ride.check()
        self.cars.check()
        self.camera.check(self.ride, self.cars)

    def apply(self, t):
        r = self.ride
        s, v = r.s(t), r.speed(t)
        off, spread = self.cars.at(t)
        self.car.matrix_world = r.pose(s, 0.0)
        for ob, car, x in zip(self.wagons, CARS, off):
            ob.matrix_world = r.pose(s + float(x), car['side'] * W)
        for p in self.players:
            p.apply(t)
        fast = float(ss((v / V0 - 1.5) / 1.0))                # the friends' arms go up when the car is going fast
        for j, f in enumerate(self.friends):
            f['root'].location = (-0.15, (0.48, -0.48)[j], FLOOR + BENCH + 0.03 * abs(math.sin(t * 6.0 + j)) * min(1.0, v / V0))
            f['root'].rotation_euler = (0.0, 0.0, 0.22 * math.sin(t * 0.9 + j * 2.0) * (1.0 - fast))
            up = -65.0 - 85.0 * fast + (12.0 * math.sin(t * 11.0 + j) if fast > 0.2 else 0.0)
            f['armL'].rotation_euler = f['armR'].rotation_euler = (0.0, math.radians(up), 0.0)
        eye, aim = self.camera.at(t)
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
    p.add_argument('--out', default='frames_coaster')
    p.add_argument('--res-x', type=int, default=640)
    p.add_argument('--res-y', type=int, default=360)
    p.add_argument('--samples', type=int, default=16)
    p.add_argument('--frame-start', type=int, default=0)
    p.add_argument('--frame-end', type=int, default=None)
    p.add_argument('--frames', default=None, help='only these frames: 0,900,4000')
    p.add_argument('--seed', type=int, default=3, help='for the trees and the meadow')
    p.add_argument('--check', action='store_true', help='print the ride and how the cars move, and stop')
    p.add_argument('--save-blend', default=None, help='save the scene as built (at --frame-start) and stop')
    p.add_argument('--claim-block', type=int, default=0, help='share --frame-start..--frame-end with other processes given the same range: the frames '
                                                              'go in blocks of this many, each to whichever process claims it first (render_farm.sh SHARE=1)')
    p.add_argument('--gpu-name', default=None, help='accepted for render_farm.sh; not used')
    args = p.parse_args(argv)
    if not (args.tempo or args.tempo_map):
        p.error('give --tempo or --tempo-map')
    nums = [float(x) for x in (args.tempo_map or f'0 {args.tempo}').replace(':', ' ').replace(',', ' ').split()]
    args.tempo_points = list(zip(nums[0::2], nums[1::2]))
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
    piece, music_end = pw.load_piece(args.npy, args.tempo_points)
    n_frames = int(math.ceil(args.duration * FPS - 1e-9))                   # as render_farm.sh counts them
    coaster = Coaster(args, piece, music_end, n_frames)
    f1 = n_frames - 1 if args.frame_end is None else min(args.frame_end, n_frames - 1)
    frames = [int(x) for x in args.frames.split(',')] if args.frames else list(range(max(0, args.frame_start), f1 + 1))
    if args.check:
        coaster.check()
        return coaster
    if args.save_blend:
        coaster.apply(frames[0] / FPS)
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(args.save_blend).resolve()))
        print(f'[coaster] saved {args.save_blend}')
        return
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    whole = lambda fi: (out / f'frame_{fi:06d}.png').exists() and (out / f'frame_{fi:06d}.png').stat().st_size > 0

    def claimed(block):
        """The frames this process is to render, a block at a time: a block goes to whichever process makes
        its claim file first (as plush_walk.py does).  Blocks are counted from frame 0."""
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
        print(f'[coaster] sharing frames {frames[0]}..{frames[-1]} in blocks of {args.claim_block} (claims in {out}/.claims/)')
    t0, done = time.time(), 0
    for fi in (claimed(args.claim_block) if args.claim_block > 0 else frames):
        if whole(fi):                                         # there already: a render taken up again does only what is missing
            continue
        coaster.apply(fi / FPS)
        part = out / f'.part_{os.getpid()}_{fi:06d}.png'      # under another name until it is whole
        scene.render.filepath = str(part)
        bpy.ops.render.render(write_still=True, scene=scene.name)
        os.replace(part, out / f'frame_{fi:06d}.png')
        done += 1
        print(f'  frame {fi}/{n_frames}  t={fi / FPS:.2f}s  mine={done}  elapsed={time.time() - t0:.1f}s')      # the line render_farm.sh --progress reads
    print(f'[coaster] {done} frames in {time.time() - t0:.0f} s -> {out}')


if __name__ == '__main__':
    main()
