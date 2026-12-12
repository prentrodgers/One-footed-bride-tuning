#!/usr/bin/env python
"""
WreckingCrew_v2.py - play a tuned score note for note.

Each note Bach wrote is played once, at his rhythm, by the instrument of its
part, at the pitch the tuner gave it.  Nothing is added: no doubling, no
arpeggios but the ones he marked, no chord masking, no repeats, no octave drop, no random timbre
or stereo.  WreckingCrew.py is untouched and still does all of that for the
chorale arrangements.  The one exception is a part the ensemble file gives two
or more players: every player after the first starts each note 0 to
--double_delay_ms (20) late, a new random delay for every note.  Two real players
never strike together, and without the delay the two sound as one.
--rubato_ms MAX (off by default) does the same for one player: each onset a
random 0 to MAX ms late, every note of a chord by the same amount.

    score  (music21 corpus or Scores/<name>.*)  -> notes: onset, length, MIDI number, row
    tuning (<numpy_dir>/<name>-opt.npy, voices x slots, cents per pitch class;
            slots are sixteenths unless the score has shorter notes: atu.slots_per_quarter)
                                                 -> each note's pitch, to 0.01 cent
    ensemble (ensembles/<name>.yaml, optional)   -> each part's instrument, seat, level

Notes come from the score's spans (atu.score_rows), not from runs of equal
cells in the tuning, so a note struck again at the same pitch is struck again
(8-28% of the notes in the chorales and bwv846), a rest is silent, and a tie
is one note.

A note held while the harmony moves under it can be given a different value in
the next chord.  It glides there at the chord change (over --glide_slots
sixteenths) through a GEN -7 table of frequency multipliers read across the
note, numbered from 5000 as in WreckingCrew.py.

Ornaments (bwv846f has two trills and a mordent) ride on the same table as
pitch steps, so the note is struck once and its pitch alternates with the
neighbour's: a trill starts on the upper note, --trill_rate (8) notes a beat,
and ends on the written note; a mordent is the written note, its neighbour,
the written note, each a half step of the trill rate.  The pitch jumps between
the two as on a keyboard, or slides with --trill_glide F (1: a continuous sweep).  The neighbour is the
score's (music21 reads the key signature and accidentals), a just interval from
the tuned main note: 16/15 for a semitone, 9/8 for a whole tone, or the
temperament's own interval under --temperament.  --no-ornaments plays the
written note plain.  A turn is upper neighbour, note, lower neighbour, note, the first three each a
trill note long (or a quarter of the written note if that is shorter); an inverted turn starts below.
Grace notes (20 Nov) are taken on the beat at their written value, out of the main note's time, as
appoggiaturas: the Aria's bar 2 plays A5 G5 F#5 E5 D5 in sixteenths.  They are pitch steps on the main
note's strike too, tuned like a neighbour (16/15, 9/8, else the temperament's or 12-TET's interval),
and graces that would take more than half the main note are shortened to fit in half.

Arpeggio signs (the wavy line before a chord; 20 Nov) roll the chord: every note of that staff struck
on that beat, a separate strike each, --arpeggio_ms (50) apart, top to bottom by default as Glenn Gould
plays the Aria's bar 11 (--arpeggio up: bottom to top; rand: each chord one way or the other at
random, from --seed; rdown_lup: chords whose sign is on the right hand's (upper) staff top to bottom,
the left hand's bottom to top; off: struck together; --arp_dir is the same argument).  A sign the
score marks up or down keeps its own direction.  Each note still ends where it would have.

Legato: ball9.csd's envelopes scale with the note (p3) and fade over its last
part (f293, e5, the last 12.5%), so a note played at its written length fades
out before the next one starts.  Each note is lengthened so that the fade
begins --overlap_ms after the written end, and the notes cross-fade.  Piano,
harpsichord and harp (f298, which fades over only its last 3%) instead get a
damper release of --release_ms (100) after that point, from a table of their own.

Sustain pedal (off unless asked for: --pedal for every piano part, or a part's
`pedal: true` in the ensemble file; --no-pedal overrides the file): the pedal goes
down at each barline and comes up 1 ms before the next one, so a note sounds
until the barline after its written end.  A key struck again in the same
measure stops the earlier sound, as the hammer does on a real piano.

--merge_adjacent puts back one thing WreckingCrew.py does: a note that starts
where the one before it in its voice ends, at the same pitch, is joined to it,
tied or not, and glides to its own tuned value at the chord change instead of
being struck again.  Everything else stays note for note.

Pitch is sent to Csound in hundredths of a cent (p5 1199.99 at most).
ball9.csd reads p5 with tablei, which interpolates its line f3 exactly.

Output: Uploads/b<number><letter>_t<tol>_d<mm_ss>_t<tempo>_lm<n>_r<ratio>.mp3
(b244.10a_..., b1048a_...; the full BWV number, so decimal chorales no longer
collide) and the same stem .npy: the 15 Csound p-fields of every note, the
array make_score_videos.sh and the Blender stage read.

    .venv/bin/python WreckingCrew_v2.py --chorale bwv262 --numpy_dir Archive/straw-man/t2_r1.50_lm19
    .venv/bin/python WreckingCrew_v2.py --chorale bwv846 --tempo 66 --instrument "Piano=harpsichord"
    .venv/bin/python WreckingCrew_v2.py --chorale bwv846 --tempo 66 --pedal       # Bosendorfer, pedalled
    .venv/bin/python WreckingCrew_v2.py --chorale bwv262 --merge_adjacent --letter m   # repeats held and glided
    .venv/bin/python WreckingCrew_v2.py --chorale bwv262 --list     # show the part -> instrument table only
"""
import argparse
import collections
import copy
import glob
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
from fractions import Fraction

import numpy as np

REPO = os.path.dirname(os.path.abspath(__file__))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import adaptive_tuning_util as atu  # noqa: E402
import music21 as m21  # noqa: E402

CSD_FILE = os.path.join(REPO, 'ball9.csd')
CSD_C_FILE = os.path.join(REPO, 'ball9c.csd')
TRIM_SCRIPT = os.path.join(REPO, 'trim.sh')
REVERB = 0.009       # --reverb: the convolution mix in ball9c.csd (@reverb@)
REVERB_MAX = 0.09
UPLOADS_DIR = os.path.join(REPO, 'Uploads')
ENSEMBLE_DIR = os.path.join(REPO, 'ensembles')
WAVE_DIR = os.environ.get('OFB_WAVE_DIR') or os.path.expanduser(os.path.join('~', 'Music', 'sflib'))  # Csound SFDIR
OUTPUT_CSD = 'new_output_v2.csd'      # in REPO; WreckingCrew.py writes new_output.csd
CSOUND_LOG = 'csound_v2.log'

# ball9.csd numbers notes an octave below standard MIDI: its sample tables call the
# Bosendorfer's A0 9 (MIDI 21) and the violin's G3 43 (MIDI 55), and it plays p6 octave
# and p5 cents as that note.  So a note's p6 is midi // 12 - 1.  WreckingCrew.py gets
# the same octave by taking one off in each part ("take down the octave by one").
CSD_OCTAVE_OFFSET = 1

# ball9.csd voices (table f1) used here: number -> (samples, lowest and highest recorded note,
# in ball9.csd's numbering: add 12 for MIDI).
# A note outside the range still plays, from the nearest sample, transposed; v2 reports it.
VOICES = {
    1: ('finger piano', 12, 72),
    4: ('cello pizzicato', 36, 74),
    8: ('harp', 13, 83),
    12: ('bassoon', 22, 52),
    13: ('Bb clarinet', 38, 74),
    14: ('flute, no vibrato', 48, 84),
    15: ('oboe', 46, 76),
    16: ('French horn', 26, 62),
    17: ('violin, vibrato', 44, 81),
    18: ('viola, vibrato', 37, 73),
    19: ('cello, vibrato', 25, 63),
    20: ('baritone guitar', 23, 71),
    23: ('string ensemble', 39, 75),
    24: ('bass finger piano', 7, 62),
    25: ('trumpet in C', 42, 74),
    26: ('tenor trombone', 28, 58),
    27: ('tuba', 24, 55),
    29: ('Bosendorfer', 9, 96),     # 29-38 are velocity layers: ball9.csd picks the layer from p4
    39: ('Bach trumpet', 49, 77),
    41: ('soprano baroque recorder', 60, 83),   # McGill SOP.BRQ.RDRQ: 7 samples, C5 to B6
    42: ('alto recorder', 41, 83),              # McGill BASSINETT F3 to B4 + SOP.BRQ.RDRQ C5 to B6: 14 samples
    40: ('double bass', 12, 50),    # McGill DOUBLE BASS, bowed; not looped, 1.1-2.3 s a sample
}

# Instruments a part can be given: name -> (csound voice, envelope p9, octave shift, stand-in note).
# Envelope 5 (f293) holds the sample to the end of the note with a short release; 0 (f298)
# is the same with the sharpest attack, for samples that decay by themselves.
INSTRUMENTS = {
    'violin': (17, 5, 0, None),
    'violino piccolo': (17, 5, 0, 'violin samples'),
    'viola': (18, 5, 0, None),
    'cello': (19, 5, 0, None),
    'gamba': (19, 5, 0, 'no viola da gamba samples: cello'),
    'double bass': (40, 5, 0, None),         # at written pitch; octave: -1 in the ensemble file for 16-foot
    'violone': (40, 5, 0, None),
    'oboe': (15, 5, 0, None),
    'flute': (14, 5, 0, None),
    'recorder': (42, 5, 0, None),            # alto recorder: bassinett samples below C5, soprano baroque from C5 up
    'alto recorder': (42, 5, 0, None),
    'soprano recorder': (41, 5, 0, None),    # soprano baroque recorder alone; below C5 it is the C5 sample slowed
    'baritone guitar': (20, 0, 0, None),     # plucked: decays by itself
    'clarinet': (13, 5, 0, None),
    'bassoon': (12, 5, 0, None),
    'horn': (16, 5, 0, None),
    'trumpet': (39, 5, 0, None),            # the Bach trumpet samples
    'bach trumpet': (39, 5, 0, None),
    'trumpet in c': (25, 5, 0, None),
    'trombone': (26, 5, 0, None),
    'tuba': (27, 5, 0, None),
    'strings': (23, 5, 0, None),
    'organ': (23, 5, 0, 'no organ samples: string ensemble'),
    'piano': (29, 0, 0, None),
    'harpsichord': (29, 0, 0, 'no harpsichord samples: Bosendorfer'),
    'harp': (8, 0, 0, None),
    'finger piano': (1, 0, 0, None),        # the tines decay by themselves, as the harp's strings do
    'bass finger piano': (24, 0, 0, None),
    'timpani': (4, 0, 0, 'no timpani samples: cello pizzicato'),
}
# What a part named this plays, first match wins (part name, then the score's instrument name).
# Continuo is two players, as Bach scored it: a keyboard and a bass string on the same line.
PART_KEYWORDS = [
    ('violino piccolo', ['violino piccolo']), ('violin', ['violin']), ('violino', ['violin']),
    ('viola da gamba', ['gamba']), ('gamba', ['gamba']), ('viola', ['viola']),
    ('violoncell', ['cello']), ('cello', ['cello']),
    ('violone', ['violone']), ('contrabass', ['double bass']), ('double bass', ['double bass']),
    ('continuo', ['harpsichord', 'gamba']), ('cembalo', ['harpsichord']), ('harpsichord', ['harpsichord']),
    ('piano', ['piano']), ('organ', ['organ']), ('oboe', ['oboe']), ('hautbois', ['oboe']),
    ('flauto dolce', ['recorder']), ('recorder', ['recorder']), ('flute', ['flute']), ('traverso', ['flute']),
    ('clarinet', ['clarinet']), ('bassoon', ['bassoon']), ('fagott', ['bassoon']),
    ('horn', ['horn']), ('corno', ['horn']), ('trumpet', ['trumpet']), ('tromba', ['trumpet']),
    ('trombone', ['trombone']), ('tuba', ['tuba']), ('timpani', ['timpani']), ('harp', ['harp']),
    # Voices: the chorales' default ensemble is a string quartet.
    ('soprano', ['violin']), ('alto', ['violin']), ('tenor', ['viola']), ('bass', ['cello']),
]
DEFAULT_INSTRUMENT = 'strings'

TEMPOS = {                      # quarter notes per minute, when neither --tempo nor the ensemble file says
    'bwv846': 66,
}
DEFAULT_TEMPO = 60
VELOCITY = 70                   # ball9.csd works best at 60-80
# --level_by_velocity: trim.sh normalises every render's peak to -1 dB, so --velocity alone changes
# only the Bosendorfer layer (the timbre), not the loudness. With the flag the peak follows the
# velocity instead: 78 and up (the top layer) at -1 dB, 6 dB (half the amplitude) less for every 14
# below, so 64 peaks at -7 dB and 50 at -13; never below LEVEL_FLOOR_DB. To be tuned by ear.
LEVEL_FULL_VELOCITY = 78
LEVEL_FULL_DB = -1.0
LEVEL_DB_PER_VELOCITY = 6.0 / 14
LEVEL_FLOOR_DB = -24.0
LOUDNESS_BUDGET = 20.0          # sum of p15 over all players; trim.sh normalises the mix afterwards
GLIDE_TABLE_START = 5000        # above every sample table in ball9.csd, as in WreckingCrew.py
GLIDE_TABLE_SIZE = 1024         # GEN -7 points (+1 guard point)
JUST_STEPS = {1: 16 / 15, 2: 9 / 8}  # an ornament's neighbour, by semitones, as a ratio to the main note
ORNAMENTS = {'Trill': 'trill', 'Mordent': 'mordent', 'InvertedMordent': 'inverted mordent',
             'Turn': 'turn', 'InvertedTurn': 'inverted turn'}
GRACE_SHARE = 0.5               # grace notes take at most this share of the main note
TAIL_SECONDS = 4.0              # room for the last note's release and the reverb
# Where each envelope (p9) starts to fade, as a fraction of p3, from its ball9.csd table:
# f298 (e0) is 1 1 496 496 of 1024, then the release; f293 (e5) is 1 1 447 447.
RELEASE_AT = {0: 994 / 1024, 5: 896 / 1024}
OVERLAP_MS = 30.0               # a note sustains this far past the next note's start
# Struck instruments (envelope 0: piano, harpsichord, harp) fade like a damper falling:
# full level to the fade point, then down over RELEASE_MS, whatever the note's length.
# f298 itself fades over its last 3% of p3, 8 ms for a sixteenth at 66 BPM, while the
# Bosendorfer samples take 13-30 ms to speak, so the old note was cut off as the new one
# was still arriving.  Each such note gets its own table, numbered from ENV_TABLE_START
# by its fade point in 1024ths of p3; p9 = 298 - table, as ball9.csd reads p9.
RELEASE_MS = 100.0
FERMATA = 1.5                   # a final chord under a fermata is held this many times its written length
FINAL_RELEASE_MS = 1500.0       # the last notes die away over this, not the damper's RELEASE_MS
ENV_TABLE_START = 9000
ENV_TABLE_SIZE = 1024
PEDAL_LIFT_MS = 1.0             # the pedal comes up this long before the barline
CENT_PLACES = 2                 # p5 precision: hundredths of a cent


# --------------------------------------------------------------------------- score and tuning

def load_score(version):
    return atu.parse_score(atu.score_name(version))


def parse_measures(spec):
    """--measures '1-16,33-48' -> [1, 2, ..., 16, 33, ..., 48]: bar numbers in the order given."""
    out = []
    for item in spec.replace(' ', '').split(','):
        m = re.fullmatch(r'(\d+)(?:-(\d+))?', item)
        if not m:
            raise SystemExit(f'--measures: {item!r} is not a bar number or a range like 1-16')
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if b < a:
            raise SystemExit(f'--measures: {item!r} runs backwards')
        out += range(a, b + 1)
    if not out:
        raise SystemExit('--measures: no bars given')
    return out


def select_measures(stream, numbers):
    """A new score of only these bars (by the score's own bar numbers), one after another with nothing
    between them: the Aria's written-out repeats left out with --measures 1-16,33-48.  The first bar of
    each range gets the clef, key and time signature in force at that point in the full score, so a
    range that starts after a change the cut left out still reads it.  A tie into a bar that was left
    out simply ends."""
    out = m21.stream.Score()
    out.metadata = stream.metadata
    # Each bar takes the time of its longest part, as in the full score: a hand whose notes cross onto
    # the other staff has a short bar of its own (Goldberg Var. 1, bar 36: the right hand's last six
    # sixteenths sit in the left hand's staff), and laying its bars end to end would let it run ahead.
    span = {}
    for part in stream.parts:
        for m in part.getElementsByClass(m21.stream.Measure):
            span[m.number] = max(span.get(m.number, 0), m.duration.quarterLength)
    for part in stream.parts:
        bars = {m.number: m for m in part.getElementsByClass(m21.stream.Measure)}
        missing = [n for n in numbers if n not in bars]
        if missing:
            have = sorted(bars)
            raise SystemExit(f'--measures: {part.partName or "a part"} has no bar {missing[0]} '
                             f'(its bars are {have[0]}-{have[-1]})')
        new = m21.stream.Part()
        new.id, new.partName = part.id, part.partName
        for inst in part.getElementsByClass(m21.instrument.Instrument):
            new.insert(0, copy.deepcopy(inst))
        prev, at = None, 0
        for k, n in enumerate(numbers):
            m = copy.deepcopy(bars[n])
            if prev is None or n != prev + 1:
                for cls in (m21.clef.Clef, m21.key.KeySignature, m21.meter.TimeSignature):
                    if not m.getElementsByClass(cls):
                        ctx = bars[n].getContextByClass(cls)
                        if ctx is not None:
                            m.insert(0, copy.deepcopy(ctx))
            m.number = k + 1
            new.insert(at, m)
            at += span[n]
            prev = n
        out.insert(0, new)
    return out


def temperament_rows(name, rows, first):
    """temperament_tuning for a score read from rows rather than from the file (--measures): every cell
    of every note at its pitch class's value. Only the cells under a note are read (build_notes)."""
    last = max(b for spans, _p, _i in rows for _a, b, _m in spans)
    table = np.asarray(TEMPERAMENTS[name], dtype=float)
    out = np.zeros((len(rows), last - first))
    for v, (spans, _p, _i) in enumerate(rows):
        for a, b, midi in spans:
            out[v, a - first:b - first] = table[midi % 12]
    return out


def _slot(t, spq=4):
    """atu.score_rows's grid: spq slots per quarter (atu.slots_per_quarter, 4 = sixteenths)."""
    return atu.grid_slot(t, spq)


def tie_continuations(part, spq=4):
    """{(slot, midi)} of the notes in a part that continue a tie (tie 'stop' or 'continue').

    Read from each note's own tie mark (per chord note).  music21's stripTies
    is not used: in bwv846's last bars it ends the tied pedal C early and joins
    the C above it across a bar instead.
    """
    out = set()
    for n in part.recurse().notes:
        a = _slot(n.getOffsetInHierarchy(part), spq)
        for note in (n.notes if n.isChord else [n]):
            if note.tie is not None and note.tie.type in ('stop', 'continue'):
                out.add((a, note.pitch.midi))
    return out


def ornaments(stream, spq=4):
    """{(part index, slot, midi): (kind, semitones, graces)} for each ornamented single note.

    kind is 'trill', 'mordent' (lower neighbour), 'inverted mordent' (upper neighbour, the one written
    without a slash), 'turn', 'inverted turn', or None for a note with grace notes only.  semitones is
    the signed interval to the neighbour, or (upper, lower) for a turn, which music21 reads from the key
    signature and the measure's accidentals (bwv846f: B4 trills with C5, E5 with F5, G5's mordent goes
    to A5).  graces: ((semitones from the main note, written length in beats), ...), in playing order.
    Ornaments on chords are left out; grace notes before a chord go to the chord note nearest them.
    """
    out = {}
    for i, part in enumerate(stream.parts):
        pending = []
        for n in part.recurse().notes:
            if n.duration.isGrace:
                if not n.isChord:
                    pending.append(n)
                continue
            at = n.getOffsetInHierarchy(part)
            graces = [g for g in pending if g.activeSite is n.activeSite
                      and abs(g.getOffsetInHierarchy(part) - at) < 1e-6]
            pending = []
            main = n
            if n.isChord:
                if not graces:
                    continue
                main = min(n.notes, key=lambda x: abs(x.pitch.midi - graces[-1].pitch.midi))
            kind, semitones = None, 0
            for e in ([] if n.isChord else n.expressions):
                kind = ORNAMENTS.get(type(e).__name__)
                if kind is None:
                    continue
                try:
                    e.resolveOrnamentalPitches(n, keySig=n.getContextByClass(m21.key.KeySignature))
                    aux = [p.midi - n.pitch.midi for p in e.ornamentalPitches]
                except Exception:                 # music21 could not read it: a whole step up or down
                    aux = [2, -2] if 'turn' in kind else [-2 if kind == 'mordent' else 2]
                semitones = tuple(aux[:2]) if 'turn' in kind else aux[0]
                break
            g = tuple((x.pitch.midi - main.pitch.midi,
                       float(m21.duration.Duration(type=x.duration.type, dots=x.duration.dots).quarterLength))
                      for x in graces)
            if kind or g:
                out[(i, _slot(at, spq), main.pitch.midi)] = (kind, semitones, g)
    return out


ARP_DIRS = ['down', 'up', 'rand', 'rdown_lup', 'off']
ARP_WAYS = {'down': 'top to bottom', 'up': 'bottom to top', 'rand': 'each chord up or down at random',
            'rdown_lup': 'right hand top to bottom, left hand bottom to top'}


def arpeggios(stream, spq=4, direction='down', seed=0):
    """{(part index, slot, midi): place in the roll, 0 first} for each chord under an arpeggio sign.

    A sign on a note (music21's ArpeggioMark) rolls every note of that part (staff) starting on that
    beat, whichever voice it is in; a sign across staves (ArpeggioMarkSpanner) rolls the notes it spans.
    direction 'down' rolls from the top, 'up' from the bottom, 'rand' picks one of the two for each chord
    (from seed), 'rdown_lup' rolls from the top when the sign is on the right hand's staff (the upper
    half of the parts; for a sign across staves, the staff of its first note) and from the bottom on the
    left hand's.  A sign marked up or down overrides it."""
    right = lambda i: i < len(stream.parts) / 2
    rng = np.random.default_rng([seed, 3])
    groups = []
    for i, part in enumerate(stream.parts):
        notes = [(n, n.getOffsetInHierarchy(part)) for n in part.recurse().notes if not n.duration.isGrace]
        for n, at in notes:
            for e in n.expressions:
                if type(e).__name__ == 'ArpeggioMark' and e.type != 'non-arpeggio':
                    struck = {(i, _slot(at, spq), x.midi) for m, t in notes if abs(t - at) < 1e-6 for x in m.pitches}
                    groups.append((e.type, struck, i))
    for sp in stream.recurse().getElementsByClass('ArpeggioMarkSpanner'):
        if sp.type == 'non-arpeggio':
            continue
        struck, first = set(), None
        for n in sp.getSpannedElements():
            for i, part in enumerate(stream.parts):
                if n in part.recurse().notes:
                    first = i if first is None else first
                    struck |= {(i, _slot(n.getOffsetInHierarchy(part), spq), x.midi) for x in n.pitches}
        groups.append((sp.type, struck, first or 0))
    out = {}
    for kind, struck, staff in groups:
        if kind in ('up', 'down'):
            way = kind
        elif direction == 'rand':
            way = 'down' if rng.random() < 0.5 else 'up'
        elif direction == 'rdown_lup':
            way = 'down' if right(staff) else 'up'
        else:
            way = direction
        for k, key in enumerate(sorted(struck, key=lambda key: key[2], reverse=(way == 'down'))):
            out.setdefault(key, k)
    return out


def rows_by_part(stream, spq=None):
    """atu.score_rows, plus the part each row belongs to: [(spans, parent, part_index)].

    The rows are exactly the tuner's, on the same grid (the whole score's
    slots_per_quarter, not each part's).  score_rows reads each tied piece as a
    note of its own; here a span that continues the one before it at the same
    pitch, and that the score marks as the end of a tie, is joined to it, so a
    tie is one note.
    """
    spq = spq or atu.slots_per_quarter(stream)
    out = []
    for i, part in enumerate(stream.parts):
        base = len(out)
        tied = tie_continuations(part, spq)
        for spans, parent in atu.score_rows(types.SimpleNamespace(parts=[part]), spq):
            joined = []
            for a, b, midi in spans:
                if joined and joined[-1][1] == a and joined[-1][2] == midi and (a, midi) in tied:
                    joined[-1] = (joined[-1][0], b, midi)
                else:
                    joined.append((a, b, midi))
            out.append((joined, None if parent is None else parent + base, i))
    return out


def merge_adjacent(rows):
    """--merge_adjacent: join a note to the one before it in its row when it starts where
    that one ends at the same MIDI note, tied or not, as WreckingCrew.py does.

    The joined note is struck once and glides to each new tuned value at the chord
    change (build_notes reads the tuning across the whole span).  A different
    octave or a rest between them keeps them apart.
    """
    out = []
    for spans, parent, p in rows:
        joined = []
        for a, b, midi in spans:
            if joined and joined[-1][1] == a and joined[-1][2] == midi:
                joined[-1] = (joined[-1][0], b, midi)
            else:
                joined.append((a, b, midi))
        out.append((joined, parent, p))
    return out


def part_names(stream):
    names = []
    for i, part in enumerate(stream.parts):
        inst = part.getInstrument(returnDefault=False)
        names.append((part.partName or (inst.partName if inst else None) or f'Part {i + 1}',
                      (inst.instrumentName if inst else '') or ''))
    return names


def absolute_cents(tuned, midi):
    """Pitch in cents above MIDI 0 for a tuned pitch-class value and the score's MIDI note.

    The tuning holds cents within the octave (0-1200, 12-TET C = 0); the score
    says which octave.  The result is the tuned value nearest the written note.
    """
    return midi * 100.0 + ((np.asarray(tuned, dtype=float) - (midi % 12) * 100.0 + 600.0) % 1200.0 - 600.0)


def find_tuning(version, numpy_dir, partial):
    path = os.path.join(numpy_dir, f'{version}{partial}')
    if os.path.exists(path):
        return path
    for sfx in (partial, '-opt.npy', '-trans-sa-opt.npy'):
        hits = sorted(glob.glob(os.path.join(numpy_dir, f'{version}_t*_r*_lm*{sfx}')))
        if hits:
            return hits[0]
    raise FileNotFoundError(f'no tuning for {version} in {numpy_dir} ({partial})')


# Fixed temperaments, cents above C for C C# D Eb E F F# G G# A Bb B: every C# the same pitch
# wherever it falls, in every key, as on an organ tuned once.  Werckmeister's numbers as in
# WreckingCrew.txt (6/18/25), to the thousandth (Orgel-Probe, 1681/1698):
RUBATO_GAP = 0.4               # --rubato_ms: an onset moves at most this share of the way to the next one

TEMPERAMENTS = {
    '12-TET': [0, 100, 200, 300, 400, 500, 600, 700, 800, 900, 1000, 1100],
    # I (III), "correct temperament": C-G, G-D, D-A and B-F# narrowed by 1/4 Pythagorean comma
    'werckmeister_I': [0, 90.225, 192.180, 294.135, 390.225, 498.045, 588.270, 696.090,
                       792.180, 888.270, 996.090, 1092.180],
    # II (IV): fifths narrowed by 1/3 comma
    'werckmeister_II': [0, 82.405, 196.090, 294.135, 392.180, 498.045, 588.270, 694.135,
                        784.360, 890.225, 1003.910, 1086.315],
    # III (V): 1/4 comma, distributed differently from I
    'werckmeister_III': [0, 96.090, 203.910, 300.000, 396.090, 503.910, 600.000, 701.955,
                         792.180, 900.000, 1001.955, 1098.045],
    # IV (VI), Septenarius: string lengths in 196ths
    'werckmeister_IV': [0, 91.700, 196.300, 298.000, 395.100, 498.000, 595.000, 698.200,
                        793.700, 893.300, 1000.000, 1097.300],
    # George Secor's Victorian rational well-temperament (based on Ellis #2), from secor_vrwt.scl:
    # 1/1 545/516 6071/5418 707447/595980 755/602 30118/22575 30535/21672 451/301 34315/21672
    # 1514/903 2755/1548 20365/10836
    'vrwt': [0, 94.662, 197.009, 296.830, 392.056, 499.080, 593.558, 700.037,
             795.608, 894.681, 997.976, 1092.311],
    # Quarter-comma meantone: every fifth 696.578, a quarter of the syntonic comma (81/80) narrow, so
    # four fifths make a pure 5/4 third (C-E 386.314).  The chain runs F C G D A E B F# C# G# D# A#,
    # sharps rather than the usual Eb..G#, for pieces in sharp keys: the Goldberg Aria spells D#, never
    # Eb, and an Eb in its place would be 41 cents flat.  The wolf is A#-F (737.6, 35.6 wide); the
    # thirds that cross it (e.g. A#-D, F#-A#, D#-G) are 427 cents, 41 wide, and unusable.
    'meantone': [0, 76.049, 193.157, 269.206, 386.314, 503.422, 579.471, 696.578,
                 772.627, 889.735, 965.784, 1082.892],
}


# The temperament as the render's file name gives it: b846fa_werck3_d01_54_t060.mp3
TEMPERAMENT_TAGS = {'12-TET': '12tet', 'werckmeister_I': 'werck1', 'werckmeister_II': 'werck2',
                    'werckmeister_III': 'werck3', 'werckmeister_IV': 'werck4',
                    'vrwt': 'vrwt', 'meantone': 'mt4'}


def temperament_tuning(name, midi):
    """A (voices, slots) tuning that plays every note of `midi` at its pitch class's value in TEMPERAMENTS[name]."""
    return np.asarray(TEMPERAMENTS[name], dtype=float)[np.asarray(midi, dtype=int) % 12]


def tuning_params(path):
    """tolerance, ratio_factor, limit_max from the tuning's directory or file name, else None."""
    m = re.search(r'(?:^|[/_])t(\d+)_r([\d.]+)_lm(\d+)', path or '')
    return (int(m.group(1)), float(m.group(2)), int(m.group(3))) if m else None


# --------------------------------------------------------------------------- ensemble

def load_ensemble(version, path=None):
    """The piece's ensemble file (ensembles/<version>.yaml), or {} when there is none.

        tempo: 66
        pedal_last_bars: 2             # when the pedal is on, the final 2 measures share one pedal
        parts:
          Piano:                       # part name as the score gives it, or its number from 1
            instrument: harpsichord    # or a list: [harpsichord, gamba]
            seat: [-0.4, 0.3]          # x: -1 the audience's left .. +1 their right; y: depth
                                       # or one per player: [[-0.4, 0.0], [-0.4, 0.5]]
            velocity: 70
            volume: 1.0                # balance against the other parts; or one per player: [0.8, 0.4]
            octave: 0                  # shift, for a part written an octave from where it sounds
            pedal: true                # sustain pedal, down at each barline (default off; --pedal / --no-pedal)
            legato: 0.8                # this part's own articulation (see below)
        legato: 0.9                    # held length / written length (default 1.0); --legato overrides
        overlap_ms: 0                  # how far a note sustains past the next one's start (default 30)
        articulate_accent: 8@0.5       # accent envelopes and how often (--articulate_accent); a part may have its own
        long_notes:                    # notes written this long or longer swell and fade instead (never an accent)
          beats: 2                     # quarter notes
          envelope: 10                 # ball9.csd e10, one long hump (the default)
          volume: 1.2                  # and are this much louder (default 1.2)
        ritardando:                    # slow down into the final chord (not louder, just longer)
          bars: 2                      # over this many bars before the end (default 2)
          to: 0.6                      # reaching this much of the tempo at the final chord, which is held at it
        fermata: 3                     # a final chord under a fermata is held this many times its length (--fermata)
        slur_glide:                    # slurred steps are played as one note that slides to the next pitch
          slide: 0.1                   # the part of the first note spent sliding (0.1: 90% held, 10% slide)
          max_semitones: 2             # only steps this small or smaller (default 2: minor and major seconds)
          equal_lengths: true          # only between two notes of the same written length (default true)
          beats: 0.5                   # and only notes of this length (0.5: eighths); leave out for any length
          overlap_ms: 30               # every other slurred note is held this far into the next one, unaccented
        solos:                         # while one part has the tune the others play softer
          - part: Flauto               # part name as the score gives it
            bars: [17-18:4.5, 60-61]   # whole bars, or bar:beat (quarter notes from 1); an end with a beat stops before it
            others: 0.35               # the other parts' volume through those bars (default 0.35)
    """
    path = path or os.path.join(ENSEMBLE_DIR, f'{version}.yaml')
    if not os.path.exists(path):
        return {}
    import yaml
    with open(path) as f:
        return yaml.safe_load(f) or {}


def instruments_for(name, inst_name):
    text = f'{name} {inst_name}'.lower()
    for key, insts in PART_KEYWORDS:
        if key in text:
            return list(insts)
    return [DEFAULT_INSTRUMENT]


def player_volumes(name, volume, players):
    """volume: 0.8 for the whole part, or one per player in the order of `instrument:`: [0.8, 0.4]."""
    if isinstance(volume, (list, tuple)):
        if len(volume) != players:
            raise ValueError(f'part {name!r}: {len(volume)} volumes for {players} instruments')
        return [float(x) for x in volume]
    return [float(volume)] * players


def plan_parts(stream, ensemble, overrides, pedal=None):
    """One entry per part: name, the instruments that play it, seat, velocity, volume, octave, pedal.

    pedal (--pedal / --no-pedal): None leaves it to the ensemble file's `pedal:`
    (off when absent); True puts it down for every part played on piano; False
    keeps it up everywhere, whatever the file says.
    """
    names = part_names(stream)
    conf = ensemble.get('parts') or {}
    # Default seats: one per distinct part name (a keyboard's two staves sit together),
    # spread across the stage in score order, the audience's left to right.
    distinct = list(dict.fromkeys(name for name, _ in names))
    parts = []
    for i, (name, inst_name) in enumerate(names):
        c = dict(conf.get(name) or conf.get(str(i + 1)) or conf.get(i + 1) or {})
        if name in overrides:
            c['instrument'] = overrides[name]
        elif str(i + 1) in overrides:
            c['instrument'] = overrides[str(i + 1)]
        insts = c.get('instrument') or instruments_for(name, inst_name)
        insts = [insts] if isinstance(insts, str) else list(insts)
        for inst in insts:
            if inst not in INSTRUMENTS:
                raise ValueError(f'part {name!r}: unknown instrument {inst!r}; known: {", ".join(sorted(INSTRUMENTS))}')
        n, j = len(distinct), distinct.index(name)
        x = -0.8 + 1.6 * j / (n - 1) if n > 1 else 0.0
        seat = c.get('seat') or [x, 0.0]
        if seat and isinstance(seat[0], (list, tuple)):
            # One seat per player: [[x, y], [x, y], ...], in the order of `instrument:`.
            if len(seat) != len(insts):
                raise ValueError(f'part {name!r}: {len(seat)} seats for {len(insts)} instruments')
            seats = [[float(s[0]), float(s[1])] for s in seat]
            pans = [pan_for(s[0], 0, 1) for s in seats]
        else:
            # One seat for the part: its players sit side by side there.
            seats = [[float(seat[0]), float(seat[1])]] * len(insts)
            pans = [pan_for(seats[0][0], k, len(insts)) for k in range(len(insts))]
        if pedal is None:
            down = bool(c.get('pedal', False))
        else:
            down = pedal and 'piano' in insts
        parts.append(dict(name=name, instruments=insts, seat=seats[0], seats=seats, pans=pans,
                          velocity=int(c.get('velocity', VELOCITY)), volumes=player_volumes(name, c.get('volume', 1.0), len(insts)),
                          octave=int(c.get('octave', 0)), pedal=down,
                          **{k: float(c[k]) for k in ('legato', 'overlap_ms') if k in c},
                          **({'accent': parse_accent(c['articulate_accent'])} if 'articulate_accent' in c else {})))
    return parts


def slur_plan(ensemble):
    """The ensemble file's `slur_glide:` as a dict (slide, widest, equal, beats, overlap_ms), or None."""
    c = ensemble.get('slur_glide')
    if c is None or c is False:
        return None
    if not isinstance(c, dict):
        c = {'slide': c}
    return dict(slide=min(max(float(c.get('slide', 0.1)), 0.0), 1.0), widest=int(c.get('max_semitones', 2)),
                equal=bool(c.get('equal_lengths', True)), beats=float(c['beats']) if c.get('beats') else None,
                overlap_ms=float(c.get('overlap_ms', OVERLAP_MS)))


def slurred_into(stream, spq=4):
    """{(part index, slot, midi)} of the single notes a slur arrives at: every note under a slur
    but its first.  Chords and grace notes are left out."""
    out = set()
    for i, part in enumerate(stream.parts):
        notes = [(float(n.getOffsetInHierarchy(part)), n) for n in part.recurse().notes
                 if not n.duration.isGrace and not n.isChord]
        for slur in part.recurse().getElementsByClass(m21.spanner.Slur):
            try:
                a = float(slur.getFirst().getOffsetInHierarchy(part))
                b = float(slur.getLast().getOffsetInHierarchy(part))
            except Exception:
                continue
            for at, n in notes:
                if a + 1e-6 < at <= b + 1e-6 and (n.tie is None or n.tie.type == 'start'):
                    out.add((i, _slot(at, spq), n.pitch.midi))
    return out


def slur_chains(spans, p, slurs, spq=4, skip=()):
    """A row's notes grouped for playing: [[(a, b, midi), ...], ...], a group of more than one being
    notes joined by a slur that slide into each other: each starts where the last ends, within
    slurs['widest'] semitones of it, and (slurs['equal'], slurs['beats']) of the same written length.
    skip: (part, slot, midi) keys that stay on their own (ornamented notes)."""
    chains = []
    for a, b, midi in spans:
        last = chains[-1][-1] if chains else None
        if last and last[1] == a and 0 < abs(midi - last[2]) <= slurs['widest'] and (p, a, midi) in slurs['into'] \
                and (p, a, midi) not in skip and (p, last[0], last[2]) not in skip \
                and (not slurs['equal'] or b - a == last[1] - last[0]) \
                and (slurs['beats'] is None or all(abs(n / spq - slurs['beats']) < 1e-6 for n in (b - a, last[1] - last[0]))):
            chains[-1].append((a, b, midi))
        else:
            chains.append([(a, b, midi)])
    return chains


def ritardando_plan(ensemble, downbeats, ending, tempo, spq=4):
    """The ensemble file's `ritardando:` as (first beat, last beat, final tempo): the tempo falls in a
    straight line from the barline `bars` bars before the end to the start of the final chord, and
    stays there.  None without one."""
    c = ensemble.get('ritardando')
    if not c:
        return None
    if not isinstance(c, dict):
        c = {'to': c}
    bars = max(1, int(c.get('bars', 2)))
    to = min(max(float(c.get('to', 0.6)), 0.05), 1.0)
    before = [d / spq for d in downbeats if d / spq < ending['start'] - 1e-9]
    if not before or to >= 1.0:
        return None
    b0 = before[-bars] if len(before) >= bars else before[0]
    return b0, ending['start'], tempo * to


def seconds_at(beats, tempo, rit=None):
    """Clock time of a beat: beats * 60 / tempo, or through the ritardando's falling tempo."""
    if not rit or beats <= rit[0]:
        return beats * 60.0 / tempo
    b0, b1, t1 = rit
    slope = (t1 - tempo) / (b1 - b0)                    # tempo is a straight line in beats, as Csound's t statement
    upto = min(beats, b1)
    ramp = 60.0 / slope * math.log((tempo + slope * (upto - b0)) / tempo)
    return b0 * 60.0 / tempo + ramp + max(beats - b1, 0.0) * 60.0 / t1


def long_note_plan(ensemble):
    """The ensemble file's `long_notes:` as (beats, envelope, volume), or None."""
    c = ensemble.get('long_notes')
    if not c:
        return None
    if not isinstance(c, dict):
        c = {'beats': c}
    env = int(c.get('envelope', 10))
    if not 0 <= env <= 37:
        raise SystemExit(f'long_notes: ball9.csd has no envelope e{env}')
    return float(c.get('beats', 2)), env, float(c.get('volume', 1.2))


def solo_plan(stream, ensemble, first, spq=4):
    """The ensemble file's `solos:` as [(first slot, end slot, part name, others' volume)], slots
    counted from the first note as build_notes counts them."""
    solos = ensemble.get('solos') or []
    if not solos:
        return []
    names = {name for name, _ in part_names(stream)}
    measures = list(stream.parts[0].getElementsByClass('Measure'))
    at = {m.number: (float(m.getOffsetInHierarchy(stream.parts[0])), float(m.quarterLength)) for m in measures}

    def place(text, end):
        bar, _, beat = str(text).strip().partition(':')
        if int(bar) not in at:
            raise SystemExit(f'solos: the score has no bar {bar}')
        offset, length = at[int(bar)]
        if beat:
            offset += float(beat) - 1
        elif end:
            offset += length
        return _slot(offset, spq) - first

    plan = []
    for solo in solos:
        name = solo.get('part')
        if name not in names:
            raise SystemExit(f'solos: no part {name!r}; the score has {", ".join(sorted(names))}')
        bars = solo.get('bars') or []
        for span in ([bars] if isinstance(bars, (str, int)) else bars):
            a, _, b = str(span).partition('-')
            plan.append((place(a, False), place(b or a, True), name, float(solo.get('others', 0.35))))
    return plan


def barlines(stream, first, spq=4):
    """Slots (from the first note) where measures start, from the first part."""
    if not stream.parts:
        return []
    return sorted({_slot(m.getOffsetInHierarchy(stream.parts[0]), spq) - first
                   for m in stream.parts[0].getElementsByClass('Measure')})


def pedal_changes(bars, last_bars=1):
    """Where the pedal is changed: every barline, except that the final last_bars
    measures share one pedal (bwv846: the last two ring together over the held C).

    bars: barline slots with the piece's end appended, as build_notes takes them.
    """
    n = int(last_bars or 1)
    if n <= 1 or len(bars) < 2:
        return list(bars)
    return bars[:max(len(bars) - n, 1)] + [bars[-1]]


def final_chord(stream, rows, first, spq=4):
    """(start, end) in beats of the piece's last chord, and whether the score marks it with
    a fermata (bwv846's last C major chord, a chorale's last chord)."""
    end = max(b for spans, _p, _i in rows for _a, b, _m in spans)
    start = max(a for spans, _p, _i in rows for a, b, _m in spans if b == end)
    fermata = False
    for part in stream.parts:
        for n in part.recurse().notes:
            on = _slot(n.getOffsetInHierarchy(part), spq)
            if on == start and any(type(e).__name__ == 'Fermata' for e in n.expressions):
                fermata = True
    return (start - first) / spq, (end - first) / spq, fermata


def ending_for(stream, rows, first, args, spq=4):
    """build_notes' `ending`: notes still sounding at the piece's end hold to the end of the
    final chord, lengthened by --fermata when the score marks one, then die away over
    --final_release_ms instead of the damper."""
    start, end, fermata = final_chord(stream, rows, first, spq)
    factor = (getattr(args, 'fermata', None) or FERMATA) if fermata else 1.0
    return dict(start=start, end=end, extra=(factor - 1.0) * (end - start), fermata=fermata,
                release_ms=getattr(args, 'final_release_ms', FINAL_RELEASE_MS))


def pan_for(seat_x, k, of):
    """ball9.csd p8 (0 = left, 16 = right) for a seat; players sharing a seat sit side by side."""
    x = seat_x + (k - (of - 1) / 2) * 0.06
    return float(np.clip(8.0 + 8.0 * x, 0.0, 16.0))


# --------------------------------------------------------------------------- notes

class GlideTables:
    """GEN -7 frequency-multiplier tables, one per distinct glide shape, numbered from 5000."""

    def __init__(self, start=GLIDE_TABLE_START):
        self.start = start
        self.tables = {}                      # key -> (number, GEN -7 argument string)

    def table_for(self, points):
        """points: [(position 0..1 of the note, multiplier)], holding between them is the caller's job."""
        args, prev = [], 0
        for pos, ratio in points:
            idx = int(round(pos * GLIDE_TABLE_SIZE))
            idx = min(max(idx, prev), GLIDE_TABLE_SIZE)
            if args:
                args.append(str(idx - prev))
            args.append(f'{ratio:.7f}')
            prev = idx
        if prev < GLIDE_TABLE_SIZE:
            args += [str(GLIDE_TABLE_SIZE - prev), args[-1]]
        # GEN07 wants every segment length > 0: drop zero-length ones (they repeat a value).
        clean = [args[0]]
        for length, value in zip(args[1::2], args[2::2]):
            if int(length) > 0:
                clean += [length, value]
        key = ' '.join(clean)
        if key not in self.tables:
            self.tables[key] = (self.start + len(self.tables), key)
        return self.tables[key][0]

    def lines(self):
        return [f'f{num} 0 {GLIDE_TABLE_SIZE + 1} -7 {args}' for num, args in self.tables.values()]


def neighbour_ratio(midi, semitones, temperament=None):
    """Frequency ratio from an ornamented note to its neighbour `semitones` away.

    A just interval (JUST_STEPS) unless a fixed temperament names both pitches,
    in which case the temperament's own interval.
    """
    if temperament is not None:
        cents = temperament[(midi + semitones) % 12] - temperament[midi % 12]
        cents += 1200 * round((semitones * 100 - cents) / 1200)   # the octave nearest the written step
        return 2 ** (cents / 1200)
    ratio = JUST_STEPS.get(abs(semitones), 2 ** (abs(semitones) / 12))
    return ratio if semitones > 0 else 1 / ratio


def ornament_points(ornament, ratio, written, rate, dur, glide=0.0):
    """[(position 0..1 of the note, multiplier)]: the ornament as pitch steps across a note.

    ornament: (kind, semitones, graces) from ornaments(); ratio(semitones): the frequency ratio to a
    neighbour that far away.  written: the note's written length in beats; dur: its Csound length (p3),
    which the positions are fractions of; rate: trill notes per beat.  The grace notes come first, on
    the beat, at their written lengths (together at most GRACE_SHARE of the note).  Then a trill starts
    on the neighbour and alternates to the end of the written note, an even number of notes so it ends
    on the main note.  A mordent is main, neighbour, main, the first two each half a trill note long
    (or a third of what is left of the note if that is shorter).  A turn is upper, main, lower, main
    (inverted: lower first), the first three each a trill note long or a quarter of what is left.

    glide: the fraction of each ornament note spent sliding to the next pitch,
    centred on the change.  0 is a keyboard's step (one table point); 1 slides
    the whole time, the continuous sweep of the Goldberg Aria's trill tables.
    """
    kind, semitones, graces = ornament
    eps = 1.0 / GLIDE_TABLE_SIZE
    segments, t = [], 0.0
    total = sum(b for _s, b in graces)
    scale = min(1.0, GRACE_SHARE * written / total) if total else 1.0
    for st, beats in graces:
        segments.append((t, beats * scale, ratio(st)))
        t += beats * scale
    rest = written - t
    if kind == 'trill':
        n = max(2, int(rest * rate) - int(rest * rate) % 2)
        length = rest / n
        up = ratio(semitones)
        segments += [(t + k * length, length, up if k % 2 == 0 else 1.0) for k in range(n)]
    elif kind in ('mordent', 'inverted mordent'):
        step = min(0.5 / rate, rest / 3)
        segments += [(t, step, 1.0), (t + step, step, ratio(semitones)), (t + 2 * step, rest - 2 * step, 1.0)]
    elif kind in ('turn', 'inverted turn'):
        upper, lower = semitones
        first, second = (upper, lower) if kind == 'turn' else (lower, upper)
        step = min(1.0 / rate, rest / 4)
        segments += [(t, step, ratio(first)), (t + step, step, 1.0), (t + 2 * step, step, ratio(second)),
                     (t + 3 * step, rest - 3 * step, 1.0)]
    else:
        segments.append((t, rest, 1.0))
    pts = [(0.0, segments[0][2])]
    for (beat, length, _prev), (_b, nxt_len, mult) in zip(segments, segments[1:]):
        change = beat + length
        if glide > 0:
            hold = (change - glide * length / 2) / dur
            if hold > pts[-1][0]:
                pts.append((hold, pts[-1][1]))
            pts.append(((change + glide * nxt_len / 2) / dur, mult))
        else:
            pts.append((change / dur, pts[-1][1]))      # hold the previous value to the step
            pts.append((change / dur + eps, mult))
    pts.append((written / dur, pts[-1][1]))
    return pts


def multiply_points(lines, steps):
    """The product of two multiplier curves as one point list: `lines` joins its points
    (the chord-change glides), `steps` holds each value until the next (an ornament)."""
    xs = sorted({x for x, _ in lines} | {x for x, _ in steps})
    lx, ly = zip(*lines)
    sx = [x for x, _ in steps]
    out = []
    for x in xs:
        line = float(np.interp(x, lx, ly))
        k = max(j for j, s in enumerate(sx) if s <= x) if sx and sx[0] <= x else None
        step = steps[k][1] if k is not None else 1.0
        out.append((x, line * step))
    return out


def damper_p9(index):
    """p9 for the damper envelope that holds to index/1024 of p3, then releases."""
    return 298 - (ENV_TABLE_START + index)


def fade_fraction(p9):
    """Where a note's envelope starts to fade, as a fraction of p3 (any p9 v2 writes)."""
    p9 = int(round(p9))
    if p9 in RELEASE_AT:
        return RELEASE_AT[p9]
    if p9 >= 0:
        return 1.0          # an accent envelope (--articulate_accent): it shapes the whole of p3
    return (298 - p9 - ENV_TABLE_START) / ENV_TABLE_SIZE


def damper_tables(indexes):
    """f-statements for the damper envelopes in use: a 2-point attack as f298 has, full
    level to the fade point, then a falling curve (to .35, .1, 0) over the rest of p3."""
    lines = []
    for idx in sorted(indexes):
        rel = ENV_TABLE_SIZE - idx
        a = max(1, round(0.30 * rel))
        b = max(1, round(0.35 * rel))
        c = rel - a - b
        if c >= 1:
            fall = f'{a} 0.35 {b} 0.1 {c} 0'
        else:
            fall = f'{rel} 0'
        lines.append(f'f{ENV_TABLE_START + idx} 0 {ENV_TABLE_SIZE + 1} -7 0 2 1 {idx - 2} 1 {fall}')
    return lines


def parse_accent(spec):
    """--articulate_accent '8@0.25' -> ((8,), 0.25), as WreckingCrew.py reads it: the envelope shapes
    (ball9.csd's e numbers) and how often a note draws one.  No '@': 0.2.  none / off / '': ((), 0.0)."""
    spec = str(spec if spec is not None else 'none').strip()
    if spec.lower() in ('none', 'off', ''):
        return (), 0.0
    names, _, prob = spec.partition('@')
    try:
        envs = tuple(int(e) for e in names.split(',') if e.strip())
        chance = float(prob) if prob.strip() else 0.2
    except ValueError:
        raise SystemExit(f"--articulate_accent: {spec!r} is not like '8@0.25' or '8,14@1'")
    for e in envs:
        if not 0 <= e <= 37:
            raise SystemExit(f'--articulate_accent: ball9.csd has no envelope e{e}')
    return envs, min(max(chance, 0.0), 1.0)


def sounding_end(start, written_end, part, midi, args, ms, bars, strikes, spq=4):
    """Beat at which a note's envelope starts to fade (the dampers fall, or the player lets go).

    Without pedal: --overlap_ms after the written end (scaled by --legato), so it
    overlaps the next note.  With pedal: 1 ms before the barline at or after the
    written end, but no later than just past the same key's next strike in the part.
    bars and strikes are slots, spq to a beat.
    """
    if not part['pedal'] or not bars:
        return start + (written_end - start) * part.get('legato', args.legato) + part.get('overlap_ms', getattr(args, 'overlap_ms', OVERLAP_MS)) * ms
    slot = written_end * spq
    bar = next((x for x in bars if x >= slot - 1e-9), bars[-1])
    end = max(bar / spq - PEDAL_LIFT_MS * ms, written_end - PEDAL_LIFT_MS * ms)
    again = next((s for s in strikes.get((part['name'], midi), ()) if s > start * spq + 1e-9), None)
    if again is not None and again / spq < end:
        end = again / spq + getattr(args, 'overlap_ms', OVERLAP_MS) * ms
    return end


def note_velocity(base, slot, downbeats, spread, rng, accent=None):
    """p4 for one note.  --accent: base + accent on the first beat of a measure (default
    spread / 2).  --velocity_random: every other note a random whole number from
    base - spread to base + spread - 1, held to no louder than a downbeat.

    p4 is decibels in ball9.csd (ampdb), so an accent of 1.5 is 1.5 dB.  Until 12 Nov 2026
    the accent was the whole spread (base + 3 at --velocity_random 3), too strong."""
    if accent is None:
        accent = spread / 2
    if slot in downbeats:
        return base + accent
    if not spread:
        return base
    return min(int(rng.integers(base - spread, base + spread)), base + accent)


def build_notes(rows, tuning, first, parts, args, glides, report, tempo=DEFAULT_TEMPO, bars=None,
                downbeats=None, ending=None, spq=4, ornaments=None, arpeggios=None, long_notes=None,
                solos=None, slurs=None):
    """The (n, 15) p-field array, one row per note per player, sorted by start time.

    Columns as in WreckingCrew.py's features array (ball9.csd p1..p15):
    0 instr, 1 start (beats), 2 duration (beats), 3 velocity, 4 cents 0-1199.99, 5 octave,
    6 voice, 7 pan, 8 envelope, 9 glide table, 10 upsample, 11 right envelope, 12-13 more
    glides (unused), 14 volume.

    Column 2 is p3, the length Csound plays, envelope release included: longer than
    the written note (see sounding_end).  bars: barline slots, from barlines(),
    with the piece's end appended; needed only for pedalled parts.  spq: slots per
    beat of the rows and the tuning (atu.slots_per_quarter).  ornaments: the map
    from ornaments(), played as pitch steps in the note's glide table.  long_notes:
    (beats, envelope, volume) from long_note_plan(); solos: the list from solo_plan().
    slurs: slur_plan() with 'into', the slurred_into() set; on a sustained instrument a slurred
    step that qualifies is one Csound note whose glide table slides to the next pitch, and any
    other slurred note is held a little into the next, neither of them accented.
    """
    ms = tempo / 60000.0                                  # beats per millisecond
    glide_len = max(1, round(args.glide_slots * spq / 4))  # --glide_slots counts sixteenths
    players = sum(len(parts[p]['instruments']) for _s, _par, p in rows)
    level = LOUDNESS_BUDGET / max(players, 1)
    strikes = {}                                          # (part name, midi) -> onset slots, for re-struck keys
    for spans, _parent, p in rows:
        for a, _b, midi in spans:
            strikes.setdefault((parts[p]['name'], midi), []).append(a - first)
    for v in strikes.values():
        v.sort()
    spread = int(getattr(args, 'velocity_random', 0) or 0)
    accent = getattr(args, 'accent', None)
    rng = np.random.default_rng(getattr(args, 'seed', 0))
    # Its own stream, so turning the delays on or off leaves --velocity_random's draws alone.
    delay_max = float(getattr(args, 'double_delay_ms', 0) or 0) * ms
    delay_rng = np.random.default_rng([getattr(args, 'seed', 0), 1])
    # --articulate_accent: its own stream too, one draw for every note of every sustained player.
    accent_rng = np.random.default_rng([getattr(args, 'seed', 0), 3])
    accent_all = parse_accent(getattr(args, 'articulate_accent', None))
    # --rubato_ms: every onset in the score (all parts, all players) a random 0 to MAX ms late, so a chord
    # stays together, as one player's hands would; never more than RUBATO_GAP of the way to the next onset,
    # so fast notes keep their order. Its own stream again, so it changes no other draw.
    rubato_max = float(getattr(args, 'rubato_ms', 0) or 0) * ms
    rubato = {}
    if rubato_max > 0:
        rubato_rng = np.random.default_rng([getattr(args, 'seed', 0), 2])
        onsets = sorted({a - first for spans, _parent, _p in rows for a, _b, _m in spans})
        for c, nxt in zip(onsets, onsets[1:] + [None]):
            cap = rubato_max if nxt is None else min(rubato_max, RUBATO_GAP * (nxt - c) / spq)
            rubato[c] = rubato_rng.uniform(0.0, cap)
        report['rubato'] = len(rubato)
    downbeats = set(downbeats if downbeats is not None else (bars or ()))
    ornaments = ornaments or {}
    arpeggios = arpeggios or {}
    roll = float(getattr(args, 'arpeggio_ms', 50) or 0) * ms
    temperament = TEMPERAMENTS.get(getattr(args, 'temperament', None) or '')
    trill_rate = float(getattr(args, 'trill_rate', 8) or 8)
    trill_glide = min(max(float(getattr(args, 'trill_glide', 0) or 0), 0.0), 1.0)
    played = report.setdefault('ornaments', {})
    notes = []
    for v, (spans, _parent, p) in enumerate(rows):
        part = parts[p]
        for k, inst in enumerate(part['instruments']):
            voice, env, inst_oct, _note = INSTRUMENTS[inst]
            lo, hi = VOICES[voice][1:]
            pan = part['pans'][k]
            shift = 1200 * (part['octave'] + inst_oct)
            chains = [[x] for x in spans]
            slurring = bool(slurs) and env != 0 and not part['pedal']
            if slurring:
                chains = slur_chains(spans, p, slurs, spq, ornaments)
            for ci, chain in enumerate(chains):
                (a, _b, midi), b = chain[0], chain[-1][1]
                c0, c1 = a - first, b - first
                pitch = np.concatenate([absolute_cents(tuning[v, x - first:y - first], m) for x, y, m in chain]) + shift
                # Where each slurred note starts, in slots from the chain's start, and the length of the note before it.
                joins = {x - a: x - w for (w, _y, _m), (x, _z, _n) in zip(chain, chain[1:])}
                report['slurred'] = report.get('slurred', 0) + len(joins)
                # Slurred to its neighbours without a slide: legato, held a little into the next note.
                after = chains[ci + 1][0] if ci + 1 < len(chains) else None
                slur_out = slurring and after is not None and after[0] == b and (p, after[0], after[2]) in slurs['into']
                slur_in = slurring and (p, a, midi) in slurs['into']
                start = c0 / spq
                # A slurred chain ends as its last note would (its own legato, its own key struck again).
                end = sounding_end((chain[-1][0] - first) / spq, c1 / spq, part, chain[-1][2], args, ms, bars, strikes, spq)
                p9 = env
                release_ms = getattr(args, 'release_ms', RELEASE_MS)
                # The written end too: --legato under 1 ends a final note early, and it missed its fermata.
                if ending and max(end, c1 / spq) >= ending['end'] - 2 * PEDAL_LIFT_MS * ms:
                    # Still sounding at the end of the piece: hold through the fermata, then die away.
                    end = max(end, ending['end']) + ending['extra']
                    release_ms = ending['release_ms']
                elif slur_out:
                    end = c1 / spq + slurs['overlap_ms'] * ms
                    report['legato_slurs'] = report.get('legato_slurs', 0) + 1
                acc_envs, acc_prob = part.get('accent', accent_all)
                accented = bool(acc_envs) and not part['pedal'] and accent_rng.random() < acc_prob \
                    and release_ms == getattr(args, 'release_ms', RELEASE_MS)
                pick_env = int(acc_envs[accent_rng.integers(len(acc_envs))]) if accented else None
                # An accent shape dies away before a slurred note arrives, and would strike the one it arrives at.
                accented = accented and not joins and not slur_out and not slur_in
                pick = pick_env
                gain = 1.0
                for s0, s1, solo_name, others in solos or ():
                    if s0 <= c0 < s1 and part['name'] != solo_name:
                        gain = min(gain, others)
                        report['softened'] = report.get('softened', 0) + 1
                        break
                if long_notes and env != 0 and not part['pedal'] and (c1 - c0) / spq >= long_notes[0] \
                        and release_ms == getattr(args, 'release_ms', RELEASE_MS):
                    # A long held note: it swells and fades over its whole written length, a little
                    # louder, and never takes an accent shape.
                    p9 = long_notes[1]
                    dur = max(c1 / spq - start, 0.01)
                    gain *= long_notes[2]
                    report['long'] = report.get('long', 0) + 1
                elif accented:
                    # An accent shape in place of the player's own envelope: it falls to nothing by
                    # the end of p3, so p3 is the written length (times --legato) and no more, and
                    # the note is over when the next one starts.
                    p9 = pick
                    dur = max((c1 / spq - start) * part.get('legato', getattr(args, 'legato', None) or 1.0), 0.01)
                    report['accented'] = report.get('accented', 0) + 1
                elif env == 0 and release_ms > 0:
                    # Fade point on the 1024ths grid, p3 chosen so it falls exactly at `end`.
                    held = end - start
                    idx = int(round(ENV_TABLE_SIZE * held / (held + release_ms * ms)))
                    idx = min(max(idx, 3), ENV_TABLE_SIZE - 1)
                    dur = held * ENV_TABLE_SIZE / idx
                    p9 = damper_p9(idx)
                else:
                    dur = (end - start) / RELEASE_AT.get(env, 1.0)
                p0 = round(float(pitch[0]), CENT_PLACES)
                octave, cents = divmod(p0, 1200.0)
                octave, cents = int(octave) - CSD_OCTAVE_OFFSET, round(cents, CENT_PLACES)
                table = 0
                moves = np.flatnonzero(np.abs(np.diff(pitch)) > 0.5) + 1
                if not args.glides:
                    moves = [m for m in moves if m in joins]
                ornament = ornaments.get((p, a, midi))
                if len(moves) or ornament:
                    # Hold, glide over --glide_slots at each chord change, hold: as multipliers of the
                    # written start pitch, so the table also carries the start's sub-cent remainder.
                    pts = [(0.0, 2 ** ((pitch[0] - p0) / 1200))]
                    done = 0.0                            # slot where the last glide ended
                    for j, m in enumerate(moves):
                        nxt = moves[j + 1] if j + 1 < len(moves) else len(pitch)
                        if m in joins:
                            # A slurred step: slide over the end of the note before, arriving on the beat.
                            begin = max(m - slurs['slide'] * joins[m], done)
                            pts.append((begin / spq / dur, pts[-1][1]))
                            pts.append((m / spq / dur, 2 ** ((pitch[m] - p0) / 1200)))
                            done = float(m)
                            continue
                        end = min(m + glide_len, nxt)
                        done = float(end)
                        pts.append((m / spq / dur, pts[-1][1]))
                        pts.append((end / spq / dur, 2 ** ((pitch[m] - p0) / 1200)))
                        step = abs(pitch[m] - pitch[m - 1])
                        report['glides'] += 1
                        report['max_glide'] = max(report['max_glide'], step)
                        if step > args.max_glide:
                            report['wide_glides'] += 1
                    if ornament:
                        kind, _semitones, graces = ornament
                        steps = ornament_points(ornament, lambda st: neighbour_ratio(midi, st, temperament),
                                                (c1 - c0) / spq, trill_rate, dur, trill_glide)
                        pts = multiply_points(pts, steps)
                        if kind:
                            played[kind] = played.get(kind, 0) + 1
                        if graces:
                            played['grace note'] = played.get('grace note', 0) + len(graces)
                    table = glides.table_for(pts)
                written = (midi * 100 + shift) / 100 - 12 * CSD_OCTAVE_OFFSET   # in ball9.csd's numbering
                if not lo - 2 <= written <= hi + 2:
                    report['out_of_range'].setdefault(f"{part['name']} ({inst})", [lo, hi, 0])[2] += 1
                vel = note_velocity(part['velocity'], c0, downbeats, spread, rng, accent)
                start += rubato.get(c0, 0.0)
                if (p, a, midi) in arpeggios:
                    # A rolled chord: this note struck its place in the roll later, ending where it would.
                    late = arpeggios[(p, a, midi)] * roll
                    start, dur = start + late, max(dur - late, 0.01)
                    report['rolled'] = report.get('rolled', 0) + 1
                if k > 0 and delay_max > 0:
                    # A doubling player: the whole note a little late, a new delay every note.
                    start += delay_rng.uniform(0.0, delay_max)
                    report['delayed'] = report.get('delayed', 0) + 1
                notes.append([1, start, dur, vel, cents, octave, voice, pan, p9, table,
                              0, p9, 0, 0, (part['volumes'][k] if 'volumes' in part else part['volume']) * level * gain])
    notes.sort(key=lambda r: (r[1], r[6], -r[5], -r[4]))
    return np.array(notes, dtype=float)


# --------------------------------------------------------------------------- Csound

def load_orchestra():
    """ball9.csd up to its score's notes: options, orchestra and the f tables (as dmu.load_csd)."""
    keep = []
    with open(CSD_FILE) as f:
        for line in f:
            if line.startswith(('f0', '</CsScore', '</CsoundS', 'i', 't')):
                continue
            keep.append(line)
    return ''.join(keep)


def write_csd(notes, glides, tempo, path, rit=None):
    with open(path, 'w') as f:
        f.write(load_orchestra())
        f.write('\n; WreckingCrew_v2: glide tables\n')
        for line in glides.lines():
            f.write(line + '\n')
        dampers = {298 - int(round(p)) - ENV_TABLE_START for p in notes[:, 8] if int(round(p)) < 0}   # damper p9s are negative; 0-37 are ball9.csd's own
        if dampers:
            f.write('; WreckingCrew_v2: damper envelopes (p9 = 298 - table)\n')
            for line in damper_tables(dampers):
                f.write(line + '\n')
        if rit:
            f.write(f't 0 {tempo} {rit[0]:.5f} {tempo} {rit[1]:.5f} {rit[2]:.3f}\n')
        else:
            f.write(f't0 {tempo}\n')
        f.write(';Inst\tSta\tHold\tVel\tTon\tOct\tVoi\tSte\tEn1\tGls\tUps\tRen\t2gl\t3gl\tVol\n')
        for r in notes:
            # Never at exactly beat 0: Csound's score sort does not always put the f statements of
            # beat 0 (the glide and damper tables above) before a note of beat 0, and that note then
            # finds no table (bwv1047-2: "Invalid ftable no. 9970", the first chord lost a note).
            f.write('i ' + '\t'.join(
                f'{max(r[i], 1e-4):.5f}' if i == 1 else f'{r[i]:.5f}' if i in (2, 7, 14) else f'{r[i]:.{CENT_PLACES}f}' if i == 4
                else str(int(round(r[i]))) for i in range(15)) + '\n')
        f.write('</CsScore>\n</CsoundSynthesizer>\n')


def run_csound(csd):
    env = dict(os.environ, SFDIR=WAVE_DIR)
    r = subprocess.run(['csound', csd, f'-O{CSOUND_LOG}'], cwd=REPO, env=env)
    subprocess.run(['grep', '-E', 'invalid|replacing|range|error|cannot|overall', CSOUND_LOG], cwd=REPO)
    return r.returncode


def peak_db_for(velocity):
    """The peak trim.sh normalises to for a base velocity (--level_by_velocity)."""
    db = LEVEL_FULL_DB - LEVEL_DB_PER_VELOCITY * max(0, LEVEL_FULL_VELOCITY - velocity)
    return max(LEVEL_FLOOR_DB, db)


def convolve_and_publish(stem, seconds, mp3=True, peak_db=LEVEL_FULL_DB, reverb=REVERB):
    """trim.sh (alcorcon reverb, trim silence, normalise, mp3 to Uploads) on a temp copy of ball9c.csd."""
    with tempfile.TemporaryDirectory() as tmp:
        with open(CSD_C_FILE) as f:
            text = f.read().replace('@replaceme@', f'{seconds:.1f}').replace('@reverb@', f'{reverb:.4f}')
        with open(os.path.join(tmp, 'ball9c.csd'), 'w') as f:
            f.write(text)
        cmd = ['sh', TRIM_SCRIPT, 'ball9', stem, tmp] + ([UPLOADS_DIR] if mp3 else [])
        env = dict(os.environ, NORM_DB=f'{peak_db:.2f}')
        return subprocess.run(cmd, cwd=REPO, env=env).returncode


def mm_ss(seconds):
    m, s = divmod(int(round(seconds)), 60)
    return f'{m:02}_{s:02}'


def render_name(version, letter, params, seconds, tempo, tag=None):
    number = version[3:] if version.lower().startswith('bwv') else version
    name = f'{number}{letter}'
    if tag:                                   # a temperament: 846fa_werck3_d01_54_t060
        name += f'_{tag}'
    if params:
        tol, ratio, lm = params
        name += f'_t{tol}_d{mm_ss(seconds)}_t{tempo:03}_lm{lm}_r{ratio:.2f}'
    else:
        name += f'_d{mm_ss(seconds)}_t{tempo:03}'
    return atu.windows_compliant_filename(name)


# --------------------------------------------------------------------------- main

BOSENDORFER_LAYERS = [25, 31, 39, 47, 63, 78, 85, 99, 113, 127]   # recorded velocity of voices 29-38


def bosendorfer_layer(p4):
    """The recorded velocity of the Bosendorfer layer ball9.csd plays for p4 (its lines 43-47)."""
    vel = min(max(p4, 50), 90)
    return BOSENDORFER_LAYERS[min(int(29 + max(vel - 60, 0) / 2 + 0.5), 38) - 29]


def print_plan(parts, rows):
    counts = {}
    for _s, _par, p in rows:
        counts[p] = counts.get(p, 0) + 1
    print(f'{"part":24} rows  {"instrument":22} voice  pan   note')
    for i, part in enumerate(parts):
        for k, inst in enumerate(part['instruments']):
            voice, _env, _oct, note = INSTRUMENTS[inst]
            if voice == 29:
                layer = f'p4 {part["velocity"]}: the velocity-{bosendorfer_layer(part["velocity"])} recordings'
                note = f'{note}; {layer}' if note else layer
            print(f'{part["name"] if k == 0 else "":24} {counts.get(i, 0) if k == 0 else "":>4}  {inst:22} '
                  f'{voice:>5} {part["pans"][k]:5.1f}  {note or ""}')


def render(args):
    version = args.chorale
    stream = load_score(version)
    measures = getattr(args, 'measures', None)
    if measures:
        if not getattr(args, 'temperament', None):
            raise SystemExit('--measures needs --temperament: a tuning file is laid out on the whole score')
        numbers = parse_measures(measures)
        stream = select_measures(stream, numbers)
        print(f'measures: {measures} ({len(numbers)} bars, played one after another)')
    spq = atu.slots_per_quarter(stream)
    rows = rows_by_part(stream, spq)
    if not rows:
        raise SystemExit(f'{version}: the score has no pitched notes')
    first = min(a for spans, _p, _i in rows for a, _b, _m in spans)
    ensemble = load_ensemble(version, args.ensemble)
    if getattr(args, 'fermata', None) is None:
        args.fermata = float(ensemble.get('fermata', FERMATA))
    overrides = dict(o.split('=', 1) for o in args.instrument)
    parts = plan_parts(stream, ensemble, overrides, pedal=args.pedal)
    # Articulation: the command line, else the ensemble file, else legato (1.0, 30 ms overlap).
    # A part's own legato / overlap_ms in the file applies only when the command line is silent.
    for key, default in (('legato', 1.0), ('overlap_ms', OVERLAP_MS)):
        if getattr(args, key, None) is None:
            setattr(args, key, float(ensemble.get(key, default)))
        else:
            for part in parts:
                part.pop(key, None)
    if getattr(args, 'articulate_accent', None) is None:
        args.articulate_accent = str(ensemble.get('articulate_accent', 'none'))
    else:
        for part in parts:
            part.pop('accent', None)
    if getattr(args, 'velocity', None) is not None:
        for part in parts:
            part['velocity'] = args.velocity
    grid = {4: 'sixteenths', 8: '32nds', 16: '64ths', 12: 'sixteenth triplets'}.get(spq, f'1/{spq} beats')
    print(f'{version}: {len(stream.parts)} parts, {len(rows)} rows, on a grid of {grid}')
    print_plan(parts, rows)
    if args.list:
        return None

    temperament = getattr(args, 'temperament', None)
    midi = None if measures else atu.stream_to_midi_array(atu.score_name(version))[0]
    if temperament:
        tuning_path = None
        tuning = temperament_rows(temperament, rows, first) if measures else temperament_tuning(temperament, midi)
        print(f'tuning: {temperament}, ' + ' '.join(
            f'{n}{c:g}' for n, c in zip(('C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'G#', 'A', 'Bb', 'B'),
                                        TEMPERAMENTS[temperament])))
    else:
        tuning_path = find_tuning(version, args.numpy_dir, args.cent_file_partial)
        tuning = np.load(tuning_path)
        if tuning.shape != midi.shape:
            raise SystemExit(f'{tuning_path}: shape {tuning.shape}, but the score reads as {midi.shape}')
        match = atu.tuning_matches_score(tuning, midi)
        if match < 1.0 and not args.force:
            # Counted, not rounded: 8 chords out of 1840 used to print as "plays only 100%".
            wrong = max(1, round((1.0 - match) * midi.shape[1]))
            raise SystemExit(f'{tuning_path}: {wrong} of the score\'s {midi.shape[1]} chords have a note more than 50 cents '
                             f'from the written one ({math.floor(match * 1000) / 10:.1f}% match); --force to render anyway')
        print(f'tuning {tuning_path} ({atu.rests_mode_from_sidecar(tuning_path)} rests in the tuner)')

    tempo = int(args.tempo or ensemble.get('tempo') or TEMPOS.get(version, DEFAULT_TEMPO))
    glides = GlideTables()
    report = dict(glides=0, max_glide=0.0, wide_glides=0, out_of_range={})
    last = max(b for spans, _p, _i in rows for _a, b, _m in spans) - first
    downbeats = barlines(stream, first, spq)
    bars = downbeats + [last]
    last_bars =args.pedal_last_bars or ensemble.get('pedal_last_bars') or 1
    bars = pedal_changes(bars, last_bars)
    score_notes = sum(len(spans) for spans, _p, _i in rows)
    if args.merge_adjacent:
        rows = merge_adjacent(rows)
        merged = score_notes - sum(len(spans) for spans, _p, _i in rows)
        print(f'merge_adjacent: {merged} of {score_notes} score notes joined to the note before them')
        score_notes -= merged
    ending = ending_for(stream, rows, first, args, spq)
    written = ornaments(stream, spq)
    notes = build_notes(rows, tuning, first, parts, args, glides, report, tempo=tempo, bars=bars,
                        downbeats=downbeats, ending=ending, spq=spq,
                        ornaments=written if args.ornaments else None,
                        arpeggios=arpeggios(stream, spq, args.arpeggio, args.seed) if args.arpeggio != 'off' else None,
                        long_notes=long_note_plan(ensemble), solos=solo_plan(stream, ensemble, first, spq),
                        slurs=dict(slur_plan(ensemble), into=slurred_into(stream, spq)) if slur_plan(ensemble) else None)
    struck = any(INSTRUMENTS[i][1] == 0 for x in parts for i in x['instruments'])
    print(f'ending: the last chord {"has a fermata, held %gx, " % args.fermata if ending["fermata"] else ""}'
          f'sounds to beat {ending["end"] + ending["extra"]:g}'
          + (f', then dies away over {ending["release_ms"]:g} ms' if struck else ''))
    if report.get('accented'):
        print(f'articulation: {report["accented"]} of {len(notes)} notes given an accent envelope '
              f'(--articulate_accent {args.articulate_accent}; parts may have their own)')
    if report.get('long'):
        beats, env, vol = long_note_plan(ensemble)
        print(f'long notes: {report["long"]} notes of {beats:g} beats or more swell and fade (e{env}), volume x{vol:g}')
    if report.get('slurred') or report.get('legato_slurs'):
        sp = slur_plan(ensemble)
        which = ('equal ' if sp['equal'] else '') + (f'{sp["beats"]:g}-beat ' if sp['beats'] else '')
        print(f'slurs: {report.get("slurred", 0)} slurred steps between {which}notes, {sp["widest"]} semitones or less, slide '
              f'({sp["slide"]:.0%} of the note before); {report.get("legato_slurs", 0)} other slurred notes held '
              f'{sp["overlap_ms"]:g} ms into the next')
    if report.get('softened'):
        print(f'solos: {report["softened"]} notes of the other parts played softer ('
              + ', '.join(f'{name} beats {a / spq:g}-{b / spq:g} x{o:g}' for a, b, name, o in solo_plan(stream, ensemble, first, spq)) + ')')
    accent = args.velocity_random / 2 if args.accent is None else args.accent
    if args.velocity_random or accent:
        vels, counts = np.unique(notes[:, 3], return_counts=True)
        piano = any(INSTRUMENTS[i][0] == 29 for x in parts for i in x['instruments'])
        print(f'velocity: +-{args.velocity_random} (seed {args.seed}), downbeats +{accent:g}: ' + ', '.join(
            f'{v:g}x{n}' + (f' (vel-{bosendorfer_layer(v)})' if piano else '') for v, n in zip(vels, counts)))
    pedalled = [x['name'] for x in parts if x['pedal']]
    if pedalled:
        held = f'; the last {last_bars} measures under one pedal' if int(last_bars) > 1 else ''
        print(f'sustain pedal: {", ".join(dict.fromkeys(pedalled))}, changed at {len(bars) - 1} barlines{held}')
    beats = float((notes[:, 1] + notes[:, 2]).max())
    rit = ritardando_plan(ensemble, downbeats, ending, tempo, spq)
    seconds = seconds_at(beats, tempo, rit)
    if rit:
        print(f'ritardando: from beat {rit[0]:g} the tempo falls from {tempo} to {rit[2]:g} at the final chord '
              f'(beat {rit[1]:g}), {seconds - beats * 60.0 / tempo:.1f} s longer')
    print(f'{score_notes} score notes -> {len(notes)} Csound notes ({len(notes) - score_notes} by continuo '
          f'and other parts with two players), {beats:g} beats at {tempo} BPM = {mm_ss(seconds).replace("_", ":")}')
    if report.get('rubato'):
        print(f'rubato: {report["rubato"]} onsets each 0-{args.rubato_ms:g} ms late at random, chords together '
              f'(--rubato_ms; at most {RUBATO_GAP:g} of the way to the next onset)')
    if report.get('delayed'):
        print(f'doubling: {report["delayed"]} notes of the second and later players delayed 0-'
              f'{args.double_delay_ms:g} ms at random (--double_delay_ms)')
    print(f'glides: {report["glides"]} at chord changes in held notes, widest {report["max_glide"]:.1f} cents, '
          f'{report["wide_glides"]} over {args.max_glide:g}; {len(glides.tables)} tables')
    if report.get('rolled'):
        print(f'arpeggio: {report["rolled"]} notes in rolled chords, {args.arpeggio_ms:g} ms apart, '
              f'{ARP_WAYS[args.arpeggio]} unless the sign says otherwise (--arpeggio, --arpeggio_ms)')
    if written:
        kinds = collections.Counter(kind for kind, _s, _g in written.values() if kind)
        kinds['grace note'] += sum(len(g) for _k, _s, g in written.values())
        kinds = +kinds
        what = ', '.join(f'{n} {k}{"s" if n > 1 else ""}' for k, n in sorted(kinds.items()))
        if args.ornaments:
            print(f'ornaments: {what}, played as pitch steps in the glide table, {args.trill_rate:g} trill '
                  f'notes a beat (--trill_rate; --no-ornaments plays the written notes plain)')
        else:
            print(f'ornaments: {what} in the score, played plain (--no-ornaments)')
    for who, (lo, hi, n) in report['out_of_range'].items():
        print(f'  {who}: {n} notes outside its samples (MIDI {lo + 12 * CSD_OCTAVE_OFFSET}-'
              f'{hi + 12 * CSD_OCTAVE_OFFSET}), played from the nearest sample')

    stem = render_name(version, args.letter, tuning_params(tuning_path), seconds + TAIL_SECONDS, tempo,
                       tag=TEMPERAMENT_TAGS.get(temperament))
    csd = os.path.join(REPO, OUTPUT_CSD)
    write_csd(notes, glides, tempo, csd, rit)
    print(f'wrote {csd}: b{stem}')
    if args.notes_out:
        np.save(args.notes_out, notes)
    if args.no_csound:
        return notes
    if run_csound(OUTPUT_CSD) != 0:
        raise SystemExit('csound failed; see ' + os.path.join(REPO, CSOUND_LOG))
    if args.no_convolve:
        return notes
    peak_db = LEVEL_FULL_DB
    if args.peak_db is not None:
        peak_db = args.peak_db
    elif args.level_by_velocity:
        peak_db = peak_db_for(max(part['velocity'] for part in parts))
    print(f'level: peak normalised to {peak_db:.1f} dB ({32767 * 10 ** (peak_db / 20):,.0f} of 32,767)')
    if convolve_and_publish(stem, seconds + TAIL_SECONDS, mp3=not args.no_mp3, peak_db=peak_db,
                            reverb=args.reverb) != 0:
        raise SystemExit('trim.sh failed')
    if not args.no_mp3:
        os.makedirs(UPLOADS_DIR, exist_ok=True)
        np.save(os.path.join(UPLOADS_DIR, f'b{stem}.npy'), notes)
        if rit:      # the note array is in beats: whoever turns it into seconds (make_recital.py) needs the tempo's fall
            with open(os.path.join(UPLOADS_DIR, f'b{stem}.tempo.json'), 'w') as f:
                json.dump({'tempo': tempo, 'ritardando': [rit[0], rit[1], rit[2]]}, f)
        print(f'Uploads/b{stem}.mp3 and .npy')
    return notes


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--chorale', required=True, help='score name: a corpus work (bwv244.10) or Scores/<name>.*')
    ap.add_argument('--numpy_dir', default='Archive/straw-man/best-tunings', help='where the tuning is')
    ap.add_argument('--cent_file_partial', default='-opt.npy', help='tuning file suffix after the name')
    ap.add_argument('--temperament', choices=sorted(TEMPERAMENTS), default=None,
                    help='play in a fixed temperament instead of a tuning file (no --numpy_dir needed)')
    ap.add_argument('--tempo', type=int, default=None, help='quarter notes per minute')
    ap.add_argument('--measures', default=None, metavar='BARS',
                    help='play only these bars of the score, by its own bar numbers, one after another: '
                         '1-16,33-48 plays the Goldberg Aria (whose repeats the score writes out) without '
                         'its repeats. Needs --temperament (default: the whole score)')
    ap.add_argument('--letter', default='a', help='render-set letter in the file name (b262a_...)')
    ap.add_argument('--ensemble', default=None, help='ensemble YAML (default ensembles/<chorale>.yaml)')
    ap.add_argument('--instrument', action='append', default=[], metavar='PART=INSTRUMENT',
                    help='give a part (by name or number from 1) an instrument; repeatable')
    ap.add_argument('--legato', type=float, default=None,
                    help='held length / written length, before the overlap (pedalled parts ignore it). '
                         'Default: the ensemble file\'s legato, else 1.0. 0.9 with --overlap_ms 0 is detached: '
                         'each note starts to fade 10%% before the next begins')
    ap.add_argument('--overlap_ms', type=float, default=None,
                    help='a note holds this long past the next one\'s start before it fades '
                         f'(default: the ensemble file\'s overlap_ms, else {OVERLAP_MS:g})')
    ap.add_argument('--articulate_accent', default=None, metavar='ENVELOPES@PROBABILITY',
                    help="as in WreckingCrew.py: accent envelope shapes in place of the sustained one, and how "
                         "often a note draws one, e.g. 8@0.25, 8@1 (every note), 8,13@0.5. e8 is 'hit and drop "
                         "most': a full-level attack that falls to half by mid-note and to zero at the end; "
                         "e11-e15 hit and sustain 3/4, 2/3, 1/2, 1/4, 1/5 of the note. Every part but pedalled ones. "
                         "Default: the ensemble file's articulate_accent, else none")
    ap.add_argument('--pedal', action=argparse.BooleanOptionalAction, default=None,
                    help='sustain pedal for piano parts, down at each barline; --no-pedal overrides the '
                         'ensemble file. Default: off, unless the ensemble file gives a part pedal: true')
    ap.add_argument('--pedal_last_bars', type=int, default=None,
                    help='the final N measures share one pedal (default: the ensemble file\'s '
                         'pedal_last_bars, else 1: a change at every barline)')
    ap.add_argument('--release_ms', type=float, default=RELEASE_MS,
                    help='piano, harpsichord, harp: the damper falls over this long after the overlap '
                         '(default %(default)g; 0 = ball9.csd\'s f298, which fades over the last 3%% of the note)')
    ap.add_argument('--fermata', type=float, default=None,
                    help='hold a final chord marked with a fermata this many times its written length; the '
                         'pedal stays down through it (default: the ensemble file\'s fermata:, else %g; 1 = as written)' % FERMATA)
    ap.add_argument('--final_release_ms', type=float, default=FINAL_RELEASE_MS,
                    help='the notes sounding at the end die away over this long (default %(default)g)')
    ap.add_argument('--velocity', type=int, default=None,
                    help='p4 for every part, over the ensemble file (default %d). The Bosendorfer picks its '
                         'recording from it: 60 or less -> the velocity-25 layer, 64 -> 39, 66 -> 47, 68 -> 63, '
                         '70 -> 78, 72 -> 85, 74 -> 99, 76 -> 113, 78+ -> 127' % VELOCITY)
    ap.add_argument('--level_by_velocity', action='store_true',
                    help='make --velocity change the loudness too: the mix peaks at %g dB for velocity %d and '
                         'up, %.2f dB less for each step below (64 -> %.0f dB, half the amplitude), instead of '
                         'every render at %g dB' % (LEVEL_FULL_DB, LEVEL_FULL_VELOCITY, LEVEL_DB_PER_VELOCITY,
                                                    LEVEL_FULL_DB - 14 * LEVEL_DB_PER_VELOCITY, LEVEL_FULL_DB))
    ap.add_argument('--peak_db', type=float, default=None, metavar='DB',
                    help='normalise the mix\'s peak to this many dB (e.g. -7), over --level_by_velocity '
                         '(default %g)' % LEVEL_FULL_DB)
    ap.add_argument('--velocity_random', type=int, default=0, metavar='N',
                    help='vary p4 around each part\'s velocity: a random value from base-N to base+N-1, '
                         'never above a downbeat (default 0: every note at base)')
    ap.add_argument('--accent', type=float, default=None, metavar='A',
                    help='the first note of every measure at base+A; p4 is dB, so A=1.5 is 1.5 dB louder '
                         '(default half of --velocity_random, 0 without it). Works without --velocity_random')
    ap.add_argument('--double_delay_ms', type=float, default=20.0, metavar='MAX',
                    help='in a part with two or more players, every player after the first starts each note '
                         'a random 0 to MAX ms late, drawn anew for every note, so the doubling is heard as '
                         'two players (default %(default)g; 0 = all players strike together)')
    ap.add_argument('--rubato_ms', type=float, default=0.0, metavar='MAX',
                    help='a touch of rubato for any part, one player or more: every onset in the score starts '
                         'a random 0 to MAX ms late, drawn anew for each onset; notes struck together stay '
                         'together, and no onset moves more than %g of the way to the next (default 0: '
                         'strictly in time; 10-25 is a light touch)' % RUBATO_GAP)
    ap.add_argument('--seed', type=int, default=0,
                    help='random seed for --velocity_random, --rubato_ms, --double_delay_ms and --arpeggio rand, so a render can be '
                         'repeated (default %(default)s)')
    ap.add_argument('--merge_adjacent', action='store_true',
                    help='join a note to the one before it in its voice when they are the same pitch and '
                         'touch, tied or not (as WreckingCrew.py); the joined note glides to the new tuning')
    ap.add_argument('--glides', action=argparse.BooleanOptionalAction, default=True,
                    help='glide a held note to its new value at a chord change (--no-glides holds the first)')
    ap.add_argument('--glide_slots', type=int, default=1, help='glide length in sixteenths')
    ap.add_argument('--ornaments', action=argparse.BooleanOptionalAction, default=True,
                    help='play trills, mordents, turns and grace notes as pitch steps in the glide table '
                         '(--no-ornaments: plain)')
    ap.add_argument('--arpeggio', '--arp_dir', dest='arpeggio', choices=ARP_DIRS, default='down',
                    help='roll a chord under an arpeggio sign from the top (down, the default, as Glenn Gould '
                         'does in the Goldberg Aria), from the bottom (up), one way or the other at random for '
                         'each chord (rand, from --seed), the right hand\'s from the top and the left hand\'s '
                         'from the bottom (rdown_lup), or strike it together (off)')
    ap.add_argument('--arpeggio_ms', type=float, default=50.0, metavar='MS',
                    help='time between the notes of a rolled chord (default %(default)s)')
    ap.add_argument('--trill_rate', type=float, default=8.0, metavar='N',
                    help='trill notes per beat (8: 32nd notes); a mordent\'s notes are half that long')
    ap.add_argument('--trill_glide', type=float, default=0.0, metavar='F',
                    help='fraction of each trill note spent sliding to the next pitch: 0 steps like a '
                         'keyboard, 1 sweeps continuously as in the Goldberg Aria tables')
    ap.add_argument('--max_glide', type=float, default=45.0, help='report glides wider than this (cents)')
    ap.add_argument('--force', action='store_true', help='render a tuning that does not match the score')
    ap.add_argument('--list', action='store_true', help='print the part -> instrument table and stop')
    ap.add_argument('--no_csound', action='store_true', help='write the .csd only')
    ap.add_argument('--no_convolve', action='store_true', help='stop after the dry Csound render')
    ap.add_argument('--no_mp3', action='store_true', help='convolve but leave the wav in ~/Music/sflib')
    ap.add_argument('--reverb', type=float, default=REVERB,
                    help='how much convolved hall to mix in, 0 to %g (default %g). Higher rings longer, like the hall with no audience, and brings up the one-second slap-back off the rear wall' % (REVERB_MAX, REVERB))
    ap.add_argument('--notes_out', default=None, help='also save the note array here')
    args = ap.parse_args(argv)
    if not 0 <= args.reverb <= REVERB_MAX:
        ap.error(f'--reverb must be between 0 and {REVERB_MAX}, got {args.reverb}')
    if not os.path.isabs(args.numpy_dir):
        args.numpy_dir = os.path.join(REPO, args.numpy_dir) if not os.path.isdir(args.numpy_dir) else args.numpy_dir
    logging.basicConfig(level=logging.WARNING)
    render(args)


if __name__ == '__main__':
    main()
