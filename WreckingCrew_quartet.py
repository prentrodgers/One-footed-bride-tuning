#!/usr/bin/env python
# coding: utf-8
"""
WreckingCrew_quartet.py - a tuned chorale for four sections of four players.

Every sixteenth of the chorale is held for a number of sixteenths drawn from one of a few sets
(--ap 3, 4 or 5: multiples of three, even numbers or multiples of five, see HOLD_SETS), a new one drawn for each,
and everyone is always on the chord of that moment.  The four sections each do one thing with it:

    percussion   marimba, finger piano, violin pizzicato, harp.  Arpeggios in the manner of the
                 preludes of the Well-Tempered Clavier, Book I, in two hands: some of the players a
                 quick figure over all four notes of the chord (FIGURES, from preludes 1, 2, 3, 5, 6,
                 9, 12 and 21), the others a slower one below it (LOW_FIGURES).  A figure goes
                 round and round through the changes of chord, only its pitches changing, and
                 starts again at each phrase of the chorale (--restart_at).  The hands and
                 the figures change every few chords, and each time the quick figure is read one
                 of four ways: forwards, backwards, upside down or upside down backwards.  Over
                 each figure's run a player goes loud, soft, loud or soft, loud, soft (SHAPES).
    sustained    flute, clarinet, oboe, french horn.  The chord held, each player swelling and
                 fading on one note of it and then taking another, their swells overlapping, so a
                 long chord keeps moving from note to note and from instrument to instrument.
    bass         bass finger piano, tuba, bassoon, double bass.  A slow line: the chord's bass note
                 40% of the time, the tenor, alto and soprano notes 20% each, all in the low octaves.
    martele      violin martele, a second oboe and clarinet, trumpet.  The chord in short bursts,
                 a rhythm that holds for a few chords: sometimes all together, sometimes thrown
                 from one player to the next.  The notes of the bursts are a figure over the
                 chord, as the arpeggios are, but drawn at random: four notes in ten the soprano's
                 and two each the alto's, tenor's and bass's (MARTELE_VOICE), and no note played
                 twice running.  A figure is kept for a phrase, going round through the changes
                 of chord, and then another is drawn.  While the chord stays the same a player
                 goes loud, soft, loud or soft, loud, soft, or makes a crescendo or a
                 decrescendo (MARTELE_SHAPES).  --martele_density 0.25 thins the section to a
                 background: of every four bursts one is played, a different one of the four
                 each time, and the rest are silence.  Where the martele section is the only
                 one playing (a piece that begins with it) it still plays them all.

All four sections always play.  Within a section some of its players are in at a time, changing
every few chords, each section on its own count, and with the players the pattern: the arpeggio
figures, the bass section's rhythm, the martele bursts.  --pattern_change 0.5 keeps a pattern for
twice as long, 0.25 four times: the players still change, the pattern only at every second or
fourth change (and the notes of the martele bursts at every one, whatever it is).  --density_level sets how many, 0 to 7 (PLAYING,
DROPOUT, TUTTI): 2 is one player a section, 3 one or two, 4 two, 5 two or three with everyone in
for about a tenth of the time, 6 three or four with everyone in for a quarter of it, 7 all
sixteen all the time; at 1 and 0 it is still one player a section, who leaves out a quarter or a
half of the notes of the pattern at random.  With no --density_level it wanders slowly over the
piece, between 0 and 5 (WANDER).

Every note is written at the pitch the tuning gives it, moved by whole octaves, so the cents of
every chord are the tuner's.  Each instrument has three octaves (see INSTRUMENTS) and stays in one
of them for a long time before it moves to another, each on its own count; the chord is played in
close position from its bass note in that octave.

A stretch of the chorale can come round again as the ground of a chaconne: --chaconne_section START
END names its sixteenths of the score, --chaconne_insert_after where the copies go, --chaconne_repeats
how many, and --chaconne_density a level for each copy.  The copies are made before anything is
drawn, so each has its own chord lengths, and every section starts a new phrase with each copy.
There may be several grounds: each --chaconne_section takes the --chaconne_* options that follow it.
The ground's first statement can grow from one section to the full treatment:
--complexity_factor 0 1 2 3 4 5 shares its chords out among those levels, and the four sections
join one at a time as the level rises (see JOIN_AT), in an order drawn anew for each piece, so that
one piece begins with the winds, another with the arpeggios, the bass or the martele.
--join_order names the order instead.  The copies after the first statement are at the full level.
The ending is the same thing backwards: the chords of the last --include_slice (with only one
slice or none, the last chords of the piece, as many as the first statement has) take the levels
from the last to the first, and the sections leave one at a time, in an order of its own, drawn
anew for each piece as the order of joining is.
--ending_drop_order names the order instead, or none for an ending with everyone in.

    python WreckingCrew_quartet.py --chorale bwv338
    python WreckingCrew_quartet.py --chorale bwv338 --density_level 3 --tempo 108 --seed 7
    python WreckingCrew_quartet.py --chorale bwv338 --chaconne_section 0 16 --chaconne_insert_after 15 \
        --chaconne_repeats 4 --chaconne_density 0 5 2 4

The ending slows down: over the last --ritard_chords sixteenths of the score (5; 32 is two bars of 4/4)
the tempo falls steadily to --ritard_to of itself (0.5), by a Csound t statement, so the notes'
times in beats are not changed.  --ritard_chords 0 keeps the tempo to the end.
The tempo can move through the piece the same way: --tempo_curve 0.6 1 0.72 0.7 0.8 1.3 0.92 1
holds it to six tenths of the way through, slows to 0.7 of itself at 0.72, runs up to 1.3 at 0.8
and is back by 0.92: PLACE FACTOR pairs, straight lines between.  The ritard comes on top of it.

It writes Uploads/b338q_qv_t1_d.._t108_ap4_lm17_r1.50.mp3 and, beside it, the .npy of the notes (the
16 columns WreckingCrew.py writes: concert_stage.py plays either).  The .npy holds exactly the notes
and times the audio was made from, and a run is repeatable: the seed is printed, and --seed N makes
the same piece again.
"""
import argparse
import glob
import logging
import os
import sys

import numpy as np

local_dir = os.path.dirname(os.path.abspath(__file__))
if local_dir not in sys.path:
    sys.path.insert(0, local_dir)

import adaptive_tuning_util as atu      # noqa: E402
import diamond_music_utils as dmu       # noqa: E402
import WreckingCrew as wc               # noqa: E402  (the repeat patterns, tempos, csound and trim steps)

TPQ = 0.25                    # a step is a sixteenth: a quarter of a beat
CSD_OCTAVE_OFFSET = 1         # ball9.csd numbers octaves one below MIDI's: C4 (MIDI 60) is octave 4
TAIL_SECONDS = 6.0            # for the last notes and the hall to die away (as WreckingCrew.py)

# The players.  section: what the player does (see the top of the file).  octaves: the three octaves
# it plays in, as ball9.csd numbers them (octave 4 starts at middle C): the bass section 1 2 3, the
# others 2 3 4, 3 4 5 or 4 5 6 as suits the instrument.  A player is in one of its three for
# OCTAVE_STAY steps, then moves to another, each player on its own count.  pan: 0 left .. 16 right (ball9.csd p8).  vol, vel:
# p15 and p4.  mono: a wind, one note at a time.
INSTRUMENTS = {
    'marimba':           dict(voice='mari1', section='percussion', octaves=(2, 3, 4), pan=11, vol=8.0, vel=73),
    'finger_piano':      dict(voice='fing1', section='percussion', octaves=(3, 4, 5), pan=2,  vol=8.0, vel=73),
    'violin_pizzicato':  dict(voice='vlip1', section='percussion', octaves=(4, 5, 6), pan=8,  vol=7.0, vel=73),
    'harp':              dict(voice='harp1', section='percussion', octaves=(3, 4, 5), pan=13, vol=6.0, vel=72),
    'flute':             dict(voice='flut1', section='sustained', octaves=(4, 5, 6), pan=6,  vol=6.0, vel=66, mono=True),
    'clarinet':          dict(voice='clar1', section='sustained', octaves=(3, 4, 5), pan=4,  vol=6.0, vel=66, mono=True),
    'oboe':              dict(voice='oboe1', section='sustained', octaves=(3, 4, 5), pan=10, vol=5.5, vel=66, mono=True),
    'french_horn':       dict(voice='frnh1', section='sustained', octaves=(2, 3, 4), pan=12, vol=5.5, vel=66, mono=True),
    'bass_finger_piano': dict(voice='bfin1', section='bass',      octaves=(0, 1, 1, 2, 2), pan=9,  vol=7.0, vel=73),
    'tuba':              dict(voice='tuba1', section='bass',      octaves=(1, 2, 3), pan=5,  vol=5.0, vel=68, mono=True),
    'bassoon':           dict(voice='basn1', section='bass',      octaves=(1, 2, 3), pan=3,  vol=6.0, vel=68, mono=True),
    'double_bass':       dict(voice='dbas1', section='bass',      octaves=(1, 2, 3), pan=15, vol=7.0, vel=73),
    'violin_martele':    dict(voice='vlim1', section='martele',   octaves=(4, 5, 6), pan=1,  vol=6.0, vel=72),
    'oboe_martele':      dict(voice='oboe2', section='martele',   octaves=(4, 5, 6), pan=14, vol=5.0, vel=70, mono=True),
    'clarinet_martele':  dict(voice='clar2', section='martele',   octaves=(3, 4, 5), pan=7,  vol=5.5, vel=70, mono=True),
    'trumpet':           dict(voice='trmp1', section='martele',   octaves=(3, 4, 5), pan=16, vol=4.5, vel=68, mono=True),
}
SECTIONS = ['percussion', 'sustained', 'bass', 'martele']
DEFAULT_PLAYERS = list(INSTRUMENTS)

# --ap: how many steps a sixteenth of the score lasts, drawn for each from one of these sets.
HOLD_SETS = {3: [3, 6, 9, 12, 15, 18], 4: [4, 8, 12, 16, 20], 5: [5, 10, 15, 20, 25], 6: [6, 12, 18, 24, 30]}
OCTAVE_STAY = (96, 224)       # a player stays in one octave for this many steps, at least and at most
PHRASE = (3, 6, 9, 12)        # a section keeps its players and its material for one of these counts of chords
# --density_level and --chaconne_density, 0 to 7 (DENSEST).  Three things thin or thicken the sound:
PLAYING = [1.0, 1.0, 1.0, 1.5, 2.0, 2.5, 3.25, 4.0]       # players in of a section's four (half a player is one phrase in two; 7 is all four)
DROPOUT = [0.50, 0.25, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]      # the part of a player's notes left out at random: the patterns thin out below level 2
TUTTI = [0.0, 0.0, 0.0, 0.0, 0.0, 0.10, 0.25, 1.0]        # the part of the time everyone is in, all sixteen: from level 5 up
DENSEST = len(PLAYING) - 1
WANDER = (0.0, 5.0)           # with no --density_level the density wanders between these: 6 and 7 only when asked for

# --complexity_factor: how much is done to the chorale, 0 to 5, over the first statement of the
# chaconne's ground.  The four sections join one at a time, the first at level 0 and the others at
# the levels of JOIN_AT, in an order drawn for each piece (--join_order names one).  Before its
# level a section waits.  Once it is in, a section may have more to come:
#   percussion   slow arpeggios (LOW_FIGURES) at the level it joins; the quick figures too
#                (FIGURES), forwards only, a level later; the quick figures in all four readings
#                (FORMS) a level after that
#   sustained    the chorale as it is written, one voice each (PLAIN_WINDS: soprano, alto, tenor,
#                bass), all of them in; from level SWELLS_AT, swells that pass from note to note
#   bass         its slow line, from the level it joins
#   martele      its bursts, from the level it joins
# At 5 everyone is in and doing everything, whenever they joined.  The ending is the mirror of it:
# the chords of the last --include_slice (with only one slice or none, the last chords of the piece,
# as many as the first statement has) take the same levels from the last to the first, shared out
# among them, and the sections leave in an order drawn for each piece, which has nothing to do
# with the order they joined in (--ending_drop_order names one).  The levels are JOIN_AT's,
# backwards: the first to leave is in only at 5, the second down to 3, the third down to 1 and the
# last to the end.  On its way out a section does what one that joined at that level would do: the
# arpeggios go to forwards only and then to the slow ones, the winds to the chorale as written.
# Everything between the first statement and the ending is at 5.
# The order sustained, percussion, bass, martele is the ladder as it used to be:
#   0  the chorale as written: the winds alone
#   1  percussion: slow arpeggios
#   2  percussion: the quick figures too, forwards only
#   3  the quick figures in all four readings; the bass section comes in
#   4  the winds leave the written notes for swells
#   5  the martele section comes in: everything
FULL = 5
JOIN_AT = [0, 1, 3, 5]        # the level at which the first, the second, the third and the fourth section joins
SWELLS_AT = 4                 # the winds' swells: this level, or the level after they join if that is later
PLAIN_WINDS = ['flute', 'oboe', 'clarinet', 'french_horn']

# The upper hand's figures: the order in which a prelude of the Well-Tempered Clavier, Book I, takes
# the notes of its chord, read from the opening bars of Scores/bwvNNNp.mxl and written for the four
# notes of a chorale chord (S A T B: the soprano, alto, tenor and bass notes; ' the octave above).
# Bach's passing and neighbour notes are replaced by the chord note nearest them, and a figure that
# left one of the four out has been given it, so every figure sounds the whole chord.
VOICE = dict(S=0, A=1, T=2, B=3)
FIGURES = {name: [(VOICE[t[0]], t.count("'")) for t in text.split()] for name, text in {
    '846':   "B T A S T A S A",                 # C major: up the chord, the top three again
    '847':   "S A T A B A T A",                 # C minor, right hand: top, pivot, bottom, pivot
    '847lh': "B S A S T S A S",                 # C minor, left hand: the same from below
    '848':   "S A T A S A B A T A S A",         # C sharp major (3/8): rocking down from the top
    '850':   "T A S B S A T S'",                # D major: a run up, a drop, back down, the octave
    '851':   "S A T S A T A T B A T B",         # D minor: falling threes, stepping down the chord
    '854':   "B T A S A S T A T",               # E major (12/8): nine notes, up and a turn at the top
    '857':   "B T A S T S A S",                 # F minor: up from the bass, then circling the top
    '866':   "T S T B A B T S T A S' A",        # B flat major: low-high-low cells
}.items()}
# A phrase reads its figure in one of four ways: as written, from the last note to the first, upside
# down (the soprano and the bass change places, and the alto and the tenor), or upside down from
# the last note to the first.  A note marked ' stays an octave up in every reading.
FORMS = ['forwards', 'backwards', 'upside down', 'upside down backwards']
# The lower hand's, from the left hands of the same preludes: slower, from the bass note, and
# always as written.
LOW_FIGURES = {name: [(VOICE[t[0]], 0) for t in text.split()] for name, text in {
    '846':  "B T",                              # C major: the bass, then the tenor, held
    '850':  "B T A T",                          # D major: the bass and an answer above it
    '854':  "B T A S",                          # E major: straight up the chord
    '866':  "B A T A",                          # B flat major: wide and back
}.items()}
HANDS = [(1, 2), (2, 4)]      # steps to a note in the upper and the lower hand: one pair per phrase
# Before a restart (--restart_at).  A figure that has come round to its start again with only a
# note or two to go before everything starts again does not begin: the note before is left to
# ring.  That is a start of fewer than SHORT_RUN notes lasting no more than SHORT_STEPS steps; a
# martele burst pattern does not begin again with MARTELE_SHORT steps or fewer left.  No arpeggio
# note is cut shorter than the others either: steps left over at the end of a chord go to its last
# note, so every chord still begins with a new note.
SHORT_RUN, SHORT_STEPS, MARTELE_SHORT = 3, 4, 2
BASS_VOICE = [0.20, 0.20, 0.20, 0.40]         # the bass section's note: the S, A, T or B of the chord
BASS_RHYTHMS = [[1.0], [0.5, 0.5], [0.75, 0.25], [0.5, 0.25, 0.25]]       # a chord's length divided
# The sustained section's envelopes (ball9.csd p9), by where the note lies in its chord: one that
# sounds at once for a note that begins the chord, one that is still sounding at the end for a note
# that ends it, a swell and fade for the notes between, which is where the players cross.
ENV_BEGIN, ENV_END, ENV_WHOLE = [6, 7], [9, 4, 33], [5, 3, 26]
ENV_SWELL = [10, 26, 20, 21, 22, 3, 4]
SWELL_STEPS = (10, 18)        # how long a sustained player stays on one note of a long chord
# The martele section's rhythms: eight steps, 1 a short note, repeated from the start of each chord.
BURSTS = ["11100110", "11011010", "10111000", "11110000", "10011101", "11101100", "10110110", "11001110"]
MARTELE_MODES = ['together', 'by burst', 'by note']    # all at once; each burst, or each note, to the next player
MARTELE_ODDS = [0.40, 0.35, 0.25]
MARTELE_HOLD = 0.75           # a short note's length, in steps
# The notes of the bursts: a figure over the chord, drawn for each phrase.  It has one of
# MARTELE_FIGURE lengths and the voices in the proportions of MARTELE_VOICE (S A T B) exactly, in a
# random order in which no voice comes twice running, the last note and the first included.
MARTELE_VOICE = [0.40, 0.20, 0.20, 0.20]
MARTELE_FIGURE = (5, 10, 15)
SAME_NOTE = 30.0              # cents: two notes nearer than this are the same note
# The shapes a player's loudness takes over a stretch of one figure or one chord, one drawn for each stretch: two
# for the arpeggios, and those and two more for the martele section.
# --shape_depth multiplies all of it: 0.5 is half as far in dB, 0 none.
SHAPES = ['loud, soft, loud', 'soft, loud, soft']
MARTELE_SHAPES = SHAPES + ['crescendo', 'decrescendo']
# A martele player that stays on the notes of one chord.  Loud, soft, loud: it gets quieter as it goes,
# REPEAT_FADE dB a step down to REPEAT_FLOOR dB below where it began, and if it has gone on for
# REPEAT_LONG steps or more it grows again over the last third of them (REPEAT_RISE steps at least
# and at most) and reaches REPEAT_PEAK dB above where it began on its last note.  Soft, loud, soft
# is the same turned upside down: it begins quiet, grows to REPEAT_PEAK, and if it is long falls
# away to REPEAT_FLOOR on its last note.  A crescendo grows steadily from its first note to its
# last, from REPEAT_FLOOR below the player's level to REPEAT_PEAK above it, and a decrescendo falls
# the same way; one too short to go that far at REPEAT_FADE dB a step moves as far as that allows.
# The stretch ends when the chord changes (any of its four notes, as the player plays them), when
# the phrase does (a new figure), or when the player has been silent for REPEAT_GAP steps.
REPEAT_FADE, REPEAT_FLOOR, REPEAT_LONG, REPEAT_RISE, REPEAT_PEAK, REPEAT_GAP = 0.75, 13.5, 32, (12, 32), 3.0, 24
# An arpeggio player's figure, from where it starts to where it starts again or gives way to a new
# one, has one of SHAPES too, a single smooth curve over the whole of it, from SWELL_PEAK dB above
# the player's level at the loud end to SWELL_DEPTH dB below it at the soft one.  A short stretch
# moves less: no more than SWELL_RATE dB a step, on average, from its end to its middle.
SWELL_DEPTH, SWELL_PEAK, SWELL_RATE = 10.5, 1.5, 0.5625
STRUCK_RING = 4               # a mallet or thumb note rings this many steps, or to the end of its chord
PLUCKED_RING = 8              # ... a plucked string this many


def ladder(order):
    """The --complexity_factor level at which each thing begins, for the sections in the order they
    join (see JOIN_AT): {a section: its level, and slow, quick, forms for the arpeggios, swells for
    the winds}."""
    at = dict(zip(order, JOIN_AT))
    first = at.get('percussion', 0)
    return dict(at, slow=first, quick=min(first + 1, FULL), forms=min(first + 2, FULL),
                swells=min(max(SWELLS_AT, at.get('sustained', 0) + 1), FULL))


def chords_on(comp, order, drop, ending):
    """Which chords each thing of ladder() is on for: {name: a bool for every chord}.  comp: the
    level of every chord; order: the sections as they join; drop: as they leave, over the chords
    of ending (a bool for every chord)."""
    at, out = ladder(order), ladder(drop[::-1])
    return {x: np.where(ending, comp >= out[x], comp >= at[x]) for x in at}


# ----------------------------------------------------------------------------------------------
# The piece: the tuning, the score, how long each chord lasts
# ----------------------------------------------------------------------------------------------
def find_tuning(version, numpy_dir, partial):
    """The tuning file for a chorale: <dir>/<version><partial>, or the older <version>_t3_r1.250_lm17<suffix>."""
    path = os.path.join(numpy_dir, f'{version}{partial}')
    if os.path.exists(path):
        return path
    for sfx in (partial, '-trans-sa-opt.npy', '-opt.npy'):
        found = sorted(glob.glob(os.path.join(numpy_dir, f'{version}_t*_r*_lm*{sfx}')))
        if found:
            return found[0]
    raise SystemExit(f'no tuning for {version} in {numpy_dir} (looked for {version}{partial} and {version}_t*_r*_lm*)')


def load_piece(version, numpy_dir, partial, include_slice=None, hold_rests=False, chaconne=None):
    """-> dict(cents, midi, sounding: (4, chords) arrays; raw: each column's chord number in the score;
    copies: the (first column, end column, density level or None) of each chaconne copy; theme:
    the columns of the first statement of the first --chaconne_section, or without one all of
    them; keys; path).  A column is a sixteenth of the score.  chaconne: a list of dict(section, insert_after,
    repeats, density), one for each --chaconne_section: a section's chords are copied in after each
    of its insertion points before anything else is drawn, so each copy gets chord lengths, phrases
    and players of its own.  The copies go in among the chords of the score only, never inside
    another copy; two sections put after the same chord come in the order they were given."""
    path = find_tuning(version, numpy_dir, partial)
    cents = np.load(path).astype(float) % 1200.0
    _, _, midi, root, mode, keys = atu.load_chorale_in_cents(version, numpy_dir)
    if cents.shape != midi.shape or atu.tuning_matches_score(cents, midi) < 1.0:
        raise SystemExit(f'{path} {cents.shape} does not play {version} {midi.shape} note for note: re-tune {version} first')
    sounding = None if hold_rests else atu.rest_map(version)
    if sounding is None or sounding.shape != midi.shape:
        sounding = np.ones(midi.shape, bool)
    raw, n_score = np.arange(midi.shape[1]), midi.shape[1]
    if include_slice:
        keep = []
        for start, end in include_slice:
            if not 0 <= start < end <= midi.shape[1]:
                raise SystemExit(f'--include_slice {start} {end}: expects 0 <= START < END <= {midi.shape[1]}')
            keep.extend(range(start, end))
        raw = np.array(sorted(set(keep)))
        cents, midi, sounding = cents[:, raw], midi[:, raw], sounding[:, raw]
    copies, theme = [], list(range(len(raw)))
    if chaconne:
        pos = {int(r): i for i, r in enumerate(raw)}
        after = {}                                        # column -> the copies that follow it
        for g in chaconne:
            s, e = g['section']
            cols = [pos[r] for r in range(s, e) if r in pos]
            if not cols:
                raise SystemExit(f'--chaconne_section {s} {e}: none of those chords are in the included slices')
            missing = [n for n in g['insert_after'] if n not in pos]
            if missing:
                raise SystemExit(f'--chaconne_insert_after {missing}: not included chords '
                                 f'(insert after a chord inside an --include_slice)')
            n_copies = len(g['insert_after']) * g['repeats']
            levels = g['density'] or [None]
            if len(levels) > n_copies:
                raise SystemExit(f'--chaconne_density gives {len(levels)} levels for the {n_copies} '
                                 f'cop{"ies" if n_copies > 1 else "y"} of --chaconne_section {s} {e}')
            k = 0
            for n in sorted(g['insert_after']):
                for _ in range(g['repeats']):
                    after.setdefault(pos[n], []).append((cols, levels[k % len(levels)]))
                    k += 1
            print(f'chaconne: chords {s} to {e} copied in {g["repeats"]} time{"s" if g["repeats"] > 1 else ""} after '
                  + ', '.join(str(x) for x in sorted(g['insert_after']))
                  + (' at density ' + ' '.join(str(levels[i % len(levels)]) for i in range(n_copies)) if g['density'] else ''))
        order, place = [], {}
        for i in range(len(raw)):
            place[i] = len(order)
            order.append(i)
            for cols, level in after.get(i, []):
                copies.append((len(order), len(order) + len(cols), level))
                order.extend(cols)
        s, e = chaconne[0]['section']                     # the ground's first statement, in the piece as it now is
        theme = [place[pos[r]] for r in range(s, e) if r in pos]
        cents, midi, sounding, raw = cents[:, order], midi[:, order], sounding[:, order], raw[order]
        print('chaconne: copies at ' + ', '.join(f'{a}-{b}' for a, b, _ in copies))
    print(f'{version}: {midi.shape[1]} sixteenths from {path}; key {keys[root]} {mode}; '
          f'{int((~sounding).sum())} resting cells')
    return dict(cents=cents, midi=midi.astype(int), sounding=sounding.astype(bool), raw=raw, copies=copies,
                theme=theme, n_score=n_score, keys=keys, path=path)


class ChaconneOption(argparse.Action):
    """The --chaconne_* options, gathered into one dict for each --chaconne_section: an option goes
    with the section it follows (or, before the first one, with the section that follows it), and
    one that the section in hand already has starts the next."""
    def __call__(self, parser, namespace, values, option_string=None):
        groups = namespace.chaconne if namespace.chaconne is not None else []
        key = self.dest[len('chaconne_'):]
        if not groups or key in groups[-1]:
            groups.append({})
        groups[-1][key] = values
        namespace.chaconne = groups


def read_figure(figure, form):
    """A figure in one of FORMS."""
    if form.startswith('upside down'):
        figure = [(3 - v, up) for v, up in figure]
    return figure[::-1] if form.endswith('backwards') else list(figure)


def octave_plan(spec, col_start, rng):
    """A player's octave at every step: one of its three for OCTAVE_STAY steps, then another, never
    the same one twice running.  It changes where a chord begins."""
    n = int(col_start[-1])
    track, t, now = np.zeros(n, int), 0, None
    stay = int(rng.integers(OCTAVE_STAY[0] // 2, OCTAVE_STAY[1]))             # the first change comes sooner
    while t < n:
        e = int(col_start[np.searchsorted(col_start, min(n, t + stay))]) if t + stay < n else n
        now = int(rng.choice([k for k in spec['octaves'] if k != now]))
        track[t:max(e, t + 1)] = now
        t, stay = max(e, t + 1), int(rng.integers(OCTAVE_STAY[0], OCTAVE_STAY[1] + 1))
    return track


def voice_pitch(piece, v, step, octave, spec):
    """Chorale voice v of the chord at a step, as a player in `octave` plays it; None if nothing
    sounds.  The chord is in close position, rising: its bass note in that octave and each voice
    above it the nearest pitch at or above the one before, so the tenor, alto and soprano come in
    order within an octave or so.  A note that would lie above the player's top octave is brought
    down into it.  A voice that rests has the note of the nearest voice sounding."""
    live = [u for u in range(piece['midi'].shape[0] - 1, -1, -1) if piece['sounding'][u, step]]       # bass first
    if not live:
        return None
    if v not in live:
        v = min(live, key=lambda u: abs(u - v))
    pitch = None
    for u in live:
        c = float(piece['cents'][u, step])
        if pitch is None:
            pitch = c + 1200.0 * (octave + CSD_OCTAVE_OFFSET)
        else:
            c += 1200.0 * np.floor((pitch - c) / 1200.0)
            pitch = c if c >= pitch - 1.0 else c + 1200.0
        if u == v:
            break
    top = 1200.0 * (max(spec['octaves']) + 1 + CSD_OCTAVE_OFFSET)
    while pitch >= top - 0.005:
        pitch -= 1200.0
    return pitch


# ----------------------------------------------------------------------------------------------
# Who plays when
# ----------------------------------------------------------------------------------------------
def density_curve(n_steps, level, rng):
    """The density at every step: the --density_level all through, or without one a slow wander
    between the levels of WANDER, a new value every fifth of the piece or so with straight lines
    between."""
    if level is not None:
        return np.full(n_steps, float(level))
    points = max(3, int(round(n_steps / 200.0)) + 1)
    values = rng.uniform(*WANDER, size=points)
    for k in range(1, points):                            # no two neighbours alike: it keeps moving
        while abs(values[k] - values[k - 1]) < 1.0:
            values[k] = rng.uniform(*WANDER)
    return np.interp(np.arange(n_steps), np.linspace(0, n_steps - 1, points), values)


def phrases(n_cols, rng, copies=(), breaks=()):
    """The chords in phrases, each one of the PHRASE lengths: [(first chord, end chord)].  A new
    phrase begins with every chaconne copy, after the last of them, and at each of breaks (where
    the complexity changes)."""
    edges = sorted({0, n_cols} | {x for span in copies for x in span[:2]} | set(breaks))
    out = []
    for c, stop in zip(edges[:-1], edges[1:]):
        while c < stop:
            e = min(stop, c + int(rng.choice(PHRASE)))
            if stop - e < min(PHRASE):
                e = stop
            out.append((c, e))
            c = e
    return out


def new_patterns(n, part):
    """Which of a section's n phrases begin a new pattern: [bool].  part: --pattern_change, the
    part of the phrases that do, evenly spaced (0.5: every second one); the first always does."""
    return [k == 0 or int(k * part + 1e-9) > int((k - 1) * part + 1e-9) for k in range(n)]


def score_boundaries(version):
    """-> the chords (sixteenths of the score) that begin a phrase and those that begin a measure,
    and how many chords the score has, as rondo_plan.py finds them: a phrase ends where the soprano
    has a fermata."""
    import music21 as m21
    import rondo_plan as rp
    score = atu.parse_score(atu.score_name(version))
    rows = atu.score_rows(score)
    first = min(a for spans, _ in rows for a, _, _ in spans)
    n = max(b for spans, _ in rows for _, b, _ in spans) - first
    soprano = score.parts[0]
    measures = {rp.slot(m.getOffsetInHierarchy(soprano)) - first for m in soprano.getElementsByClass(m21.stream.Measure)}
    ends = {rp.slot(x.getOffsetInHierarchy(soprano) + x.duration.quarterLength) - first
            for x in soprano.recurse().notes if rp.has_fermata(x)}
    return sorted({0} | {e for e in ends if 0 < e < n}), sorted({0} | {m for m in measures if 0 < m < n}), n


def runs_of(piece, c0, c1):
    """The chords c0 to c1 of a phrase, cut where the figures start again (--restart_at):
    [(first chord, end chord)]."""
    cuts = [c0] + [c for c in range(c0 + 1, c1) if piece['restart'][c]] + [c1]
    return list(zip(cuts[:-1], cuts[1:]))


def who_plays(names, spans, col_start, dens, rng, tutti):
    """For each phrase, the players of one section that are in: PLAYING of four at the density there,
    and not the same ones twice running if it can be helped; all of them where tutti says so.
    Always at least one."""
    out, prev = [], None
    for c0, c1 in spans:
        d = float(dens[(col_start[c0] + col_start[c1] - 1) // 2])
        x = np.interp(d, range(len(PLAYING)), PLAYING) * len(names) / 4.0
        count = int(np.clip(int(x) + (rng.random() < x - int(x)), 1, len(names)))
        if tutti[c0]:
            count = len(names)
        for _ in range(8):
            chosen = sorted(rng.choice(len(names), size=count, replace=False).tolist())
            if chosen != prev or count == len(names):
                break
        out.append([names[k] for k in chosen])
        prev = chosen
    return out


# ----------------------------------------------------------------------------------------------
# The four sections.  Each returns {player: notes}; a note is dict(start, dur: in steps; pitch:
# absolute cents; env; accent; phrase: the number of its phrase) and, for a note that rings on after
# its place in the rhythm, ring, or for a short one, hold.
# ----------------------------------------------------------------------------------------------
def percussion_section(piece, names, spans, playing, octave, rng, fresh):
    """Arpeggios in two hands.  The upper hand has one of FIGURES, read in one of FORMS, the lower
    one of LOW_FIGURES at half the speed.  A figure goes round and round through the changes of
    chord, each note taking the chord of its moment, and starts again only at a restart (runs_of)
    and with a new phrase; it does not start again just before one (SHORT_RUN): the last note
    rings instead.  Who has which hand changes with every phrase; the figures, the reading and the
    speed with every phrase that fresh marks (--pattern_change), and a phrase it does not mark
    keeps them from the one before."""
    col = piece['col_start']
    notes = {p: [] for p in names}
    upper_name = lower_name = form = pulses = None
    shaped = []                                           # (shape, steps, dB moved) of every figure's run
    for k, ((c0, c1), active) in enumerate(zip(spans, playing)):
        if fresh[k]:
            upper_name = str(rng.choice([x for x in sorted(FIGURES) if x != upper_name]))
            lower_name = str(rng.choice([x for x in sorted(LOW_FIGURES) if x != lower_name]))
            form = FORMS[int(rng.integers(len(FORMS)))]
            pulses = HANDS[int(rng.integers(len(HANDS)))]
        on = {x: piece['on'][x][c0] for x in ('slow', 'quick', 'forms')}
        upper = read_figure(FIGURES[upper_name], form if on['forms'] else 'forwards')
        order = [active[j] for j in rng.permutation(len(active))]
        top = order[:(len(order) + 1) // 2] if on['quick'] else []
        for p in order if on['slow'] else []:
            hand = 0 if p in top else 1
            figure, pulse = (upper, LOW_FIGURES[lower_name])[hand], pulses[hand]
            spec = INSTRUMENTS[p]
            ring = STRUCK_RING if p in ('marimba', 'finger_piano') else PLUCKED_RING
            for r0, r1 in runs_of(piece, c0, c1):         # the figure goes round from here to the next restart
                seq = []                                  # (start, end, its chord's first step and end)
                for c in range(r0, r1):
                    a, b = int(col[c]), int(col[c + 1])
                    count = max(1, (b - a) // pulse)      # steps left over go to the chord's last note
                    seq.extend((a + i * pulse, b if i == count - 1 else a + (i + 1) * pulse, a, b) for i in range(count))
                whole, extra = divmod(len(seq), len(figure))
                if whole and 0 < extra < SHORT_RUN and extra * pulse <= SHORT_STEPS:
                    del seq[-extra:]                      # no new start so near the restart
                    seq[-1] = (seq[-1][0], seq[-1][3]) + seq[-1][2:]
                made = []
                for j, (pos, end, a, b) in enumerate(seq):
                    v, up = figure[j % len(figure)]
                    pitch = voice_pitch(piece, v, a, octave[p][a], spec)
                    if pitch is None:
                        continue
                    if up and pitch + 1200.0 < 1200.0 * (max(spec['octaves']) + 1 + CSD_OCTAVE_OFFSET):
                        pitch += 1200.0
                    dur = float(end - pos)
                    made.append(dict(start=float(pos), dur=dur, ring=float(min(max(dur, ring), b - pos)),
                                     pitch=pitch, accent=int(j % len(figure) == 0), env=1, phrase=k))
                notes[p].extend(made)
                shaped.append(swell(made, int(piece['shapes'].integers(len(SHAPES)))))
    shaped = [(x[0], x[1], x[2] * piece['shape_depth']) for x in shaped if x]
    if shaped:
        print(f'  percussion: {len(shaped)} figure runs shaped, {np.median([x[1] for x in shaped]) / 4:.1f} beats long at the median, '
              f'moving {np.median([x[2] for x in shaped]):.1f} dB at the median, {max(x[2] for x in shaped):.1f} at most; '
              + ', '.join(f'{sum(x[0] == j for x in shaped)} {name}' for j, name in enumerate(SHAPES)))
    return notes


def swell(run, shape):
    """Give the notes of one player's run of a figure their gain (dB): one of SHAPES over the whole
    run, see SWELL_DEPTH.  -> (shape, the run's length in steps, the dB it moves), or None for a
    run too short to shape."""
    length = run[-1]['start'] - run[0]['start'] if len(run) >= 3 else 0.0
    if length <= 0.0:
        return None
    span = min(SWELL_DEPTH + SWELL_PEAK, SWELL_RATE * length / 2.0)
    loud = SWELL_PEAK * span / (SWELL_DEPTH + SWELL_PEAK)             # the loud end; the soft one is span below it
    for n in run:
        middle = (1.0 - np.cos(2.0 * np.pi * (n['start'] - run[0]['start']) / length)) / 2.0     # 0 at both ends, 1 half way
        n['gain'] = float(loud - span * (middle if shape == 0 else 1.0 - middle))
    return shape, length, span


def sustained_section(piece, names, spans, playing, octave, rng, tempo):
    """The chord held and kept moving.  Over one harmony each player in has a row of notes, a swell
    and a fade each (ENV_SWELL), SWELL_STEPS long, the players' rows staggered so that one is at its
    loudest where another is changing note; and each new note is the note of the chord the others
    are covering least just then, so the pitches pass from player to player.  A note that begins a
    harmony sounds at once and one that ends it sounds to the end, so the chords join.  Where the
    complexity is below that (ladder), the chorale as written: each player has one voice
    (PLAIN_WINDS), at the pitch the score gives it, held for as long as the note lasts there; and
    where the section is not in, nothing."""
    col, same = piece['col_start'], piece['same_next']
    step_seconds = TPQ * 60.0 / tempo
    notes = {p: [] for p in names}
    last_env, last_tone = {p: 0 for p in names}, {p: None for p in names}
    plain = [p for p in PLAIN_WINDS if p in names] + [p for p in names if p not in PLAIN_WINDS]
    part = dict(zip(plain, {1: [0], 2: [0, 3], 3: [0, 1, 3], 4: [0, 1, 2, 3]}[len(plain)]))
    held = {p: 0 for p in names}                          # the chord a player's written note lasts to
    plainly = piece['on']['sustained'] & ~piece['on']['swells']       # the chords of the chorale as written
    for k, ((c0, c1), active) in enumerate(zip(spans, playing)):
        if not piece['on']['sustained'][c0]:              # not in yet, or gone
            continue
        if plainly[c0]:                                   # each voice held as long as its note lasts
            for p in plain:
                v, spec, c = part[p], INSTRUMENTS[p], max(c0, held[p])
                while c < c1:
                    a = int(col[c])
                    e = c + 1
                    if not piece['sounding'][v, a]:
                        c = e
                        continue
                    while (e < len(col) - 1 and plainly[e] and piece['sounding'][v, col[e]]
                           and piece['midi'][v, col[e]] == piece['midi'][v, a]
                           and abs(piece['cents'][v, col[e]] - piece['cents'][v, a]) < 0.005):
                        e += 1
                    b = int(col[e])
                    tone = float(piece['cents'][v, a])
                    pitch = tone + 1200.0 * round((100.0 * piece['midi'][v, a] - tone) / 1200.0)
                    while pitch < 1200.0 * (min(spec['octaves']) + CSD_OCTAVE_OFFSET) - 0.005:
                        pitch += 1200.0
                    while pitch >= 1200.0 * (max(spec['octaves']) + 1 + CSD_OCTAVE_OFFSET) - 0.005:
                        pitch -= 1200.0
                    notes[p].append(dict(start=float(a), dur=float(b - a), pitch=pitch, accent=0, plain=True,
                                         env=1 if (b - a) * step_seconds < 0.5 else 5, phrase=k))
                    c = held[p] = e
            continue
        c = c0
        while c < c1:
            e = c + 1
            while e < c1 and same[e - 1]:
                e += 1
            a, b = int(col[c]), int(col[e])
            c = e
            voices = [v for v in range(4) if piece['sounding'][v, a]]
            if not voices:
                continue
            todo = []
            for j, p in enumerate(active):
                length = int(rng.integers(SWELL_STEPS[0], SWELL_STEPS[1] + 1))
                count = max(1, int(round((b - a) / length)))
                seg = (b - a) / count
                edges = [a] + [int(round(a + (i + j / len(active)) * seg)) for i in range(1, count)] + [b]
                if len(edges) > 2 and b - edges[-2] < 4:
                    del edges[-2]
                todo.extend((s, j, p, t) for s, t in zip(edges[:-1], edges[1:]) if t > s)
            covered = []                                  # (voice, start, end) of the notes given out
            for s, _j, p, t in sorted(todo):
                cover = {v: sum(max(0, min(t, y) - max(s, x)) for u, x, y in covered if u == v) for v in voices}
                least = [v for v in voices if cover[v] == min(cover.values())]
                fresh = [v for v in least if v != last_tone[p]] or least
                v = int(rng.choice(fresh))
                covered.append((v, s, t))
                last_tone[p] = v
                pool = ENV_WHOLE if (s == a and t == b) else ENV_BEGIN if s == a else ENV_END if t == b else ENV_SWELL
                env = 1 if (t - s) * step_seconds < 0.5 else int(rng.choice([x for x in pool if x != last_env[p]] or pool))
                last_env[p] = env
                notes[p].append(dict(start=float(s), dur=float(t - s), pitch=voice_pitch(piece, v, a, octave[p][a], INSTRUMENTS[p]),
                                     accent=0, env=env, phrase=k))
    return notes


def bass_section(piece, names, spans, playing, octave, rng, tempo, fresh):
    """A slow low line.  A phrase has one of BASS_RHYTHMS, which divides each chord; every player in
    plays it, each drawing its own note of the chord for every note (BASS_VOICE).  A phrase that
    fresh does not mark keeps the rhythm of the one before (--pattern_change)."""
    col = piece['col_start']
    step_seconds = TPQ * 60.0 / tempo
    notes = {p: [] for p in names}
    rhythm = None
    for k, ((c0, c1), active) in enumerate(zip(spans, playing)):
        if fresh[k]:
            rhythm = BASS_RHYTHMS[int(rng.choice([j for j in range(len(BASS_RHYTHMS)) if BASS_RHYTHMS[j] != rhythm]))]
        for c in range(c0, c1) if piece['on']['bass'][c0] else []:
            a, b = int(col[c]), int(col[c + 1])
            cuts = [a] + [int(round(a + x * (b - a))) for x in np.cumsum(rhythm)[:-1]] + [b]
            for p in active:
                for j, (s, t) in enumerate(zip(cuts[:-1], cuts[1:])):
                    v = int(rng.choice(4, p=BASS_VOICE))
                    pitch = voice_pitch(piece, v, a, octave[p][a], INSTRUMENTS[p])
                    if pitch is None or t <= s:
                        continue
                    wind = INSTRUMENTS[p].get('mono')
                    notes[p].append(dict(start=float(s), dur=float(t - s), pitch=pitch, accent=int(j == 0),
                                         env=5 if wind and (t - s) * step_seconds >= 0.5 else 1, phrase=k))
    return notes


def martele_figure(rng):
    """A figure for the martele section: the voices of the chord (0 the soprano .. 3 the bass) in
    the order they are played.  One of MARTELE_FIGURE lengths, the voices in the proportions of
    MARTELE_VOICE, shuffled until no voice comes twice running, round the end as well."""
    length = int(rng.choice(MARTELE_FIGURE))
    pool = [v for v, part in enumerate(MARTELE_VOICE) for _ in range(int(round(part * length)))]
    for _ in range(100000):
        figure = [pool[j] for j in rng.permutation(len(pool))]
        if all(x != y for x, y in zip(figure, figure[1:] + figure[:1])):
            break
    return figure


def thinned(density, rng):
    """Whether each burst in turn is played, for --martele_density: an endless run of bools.  The
    bursts are taken in groups of 1 / density (four, at 0.25) and one of each group is played, a
    place in the group drawn for each, so the bursts left are spread evenly and still do not come
    at a regular beat.  Above a half it is the bursts left out that are spread that way."""
    part = min(density, 1.0 - density)                    # the rarer kind: the played or the left out
    n, m, at = 0, 0, -1
    while True:
        while part > 0.0 and at < n:
            at, m = int((m + rng.random()) / part), m + 1
        rare = part > 0.0 and at == n
        yield rare if density <= 0.5 else not rare
        n += 1


def martele_section(piece, names, spans, playing, octave, rng, fresh, density=1.0, thin=None):
    """The chord in short bursts.  A phrase has one of BURSTS, which goes round through the
    changes of chord and begins again only at a restart (runs_of; but not with only
    MARTELE_SHORT steps left before the next), and one of MARTELE_MODES: all the players in on
    every note; or each burst, or each note, thrown to the next player.  A phrase that fresh
    does not mark keeps the rhythm and the mode of the one before (--pattern_change).
    The notes are a figure over the chord (martele_figure), new with every phrase whatever
    --pattern_change says: each player has its own when they play together, and they share one
    when the notes are thrown from player to player.  Like the rhythm it goes round through the
    changes of chord, each note taking the chord of its moment, and starts again at a restart.
    Nobody plays a note twice running, and a line that is thrown about does not have one twice
    running either: where the figure would (two voices of the chord on one note, or the chord
    has changed under it) its next note that differs is taken, and if the chord has none, the
    octave.  A player's loudness has a shape while the chord stays the same (fade_repeats).
    density: --martele_density, the part of the bursts that are played (thinned, its draws from
    thin); a burst left out is silence for everyone, and the figure and the throwing from player
    to player wait for the next one that is played.  Where no other section is playing every
    burst is played."""
    col = piece['col_start']
    notes = {p: [] for p in names}
    cell = mode = None
    own, used = {}, np.zeros(4, int)                      # each player's last pitch; how often each voice was played
    bursts, played, sounding = 0, 0, True
    take = thinned(density, thin)
    others = [piece['on'][x] for x in SECTIONS if x != 'martele' and x in piece['on']]
    for k, ((c0, c1), active) in enumerate(zip(spans, playing)):
        if fresh[k]:
            cell = str(rng.choice([x for x in BURSTS if x != cell]))
            mode = 'together' if len(active) == 1 else str(rng.choice(MARTELE_MODES, p=MARTELE_ODDS))
        if not piece['on']['martele'][c0]:
            continue
        shared = dict(figure=martele_figure(rng), i=0, last=None)
        line = {p: shared if mode != 'together' else dict(figure=martele_figure(rng), i=0, last=None) for p in active}
        chord = {}                                        # (player, chord): its four notes as the player plays them
        who = 0
        for r0, r1 in runs_of(piece, c0, c1):
            start, stop = int(col[r0]), int(col[r1])
            full, extra = divmod(stop - start, len(cell))
            if full and extra <= MARTELE_SHORT:
                stop -= extra                             # no new start so near the restart
            for x in line.values():
                x['i'] = 0                                # the figure starts again with the rhythm
            c = r0
            for pos in range(start, stop):
                while pos >= col[c + 1]:
                    c += 1
                a = int(col[c])
                j = (pos - start) % len(cell)
                if cell[j] != '1':
                    continue
                first = j == 0 or cell[j - 1] != '1'          # the first note of a burst
                if first:
                    if any(x[c] for x in others):
                        sounding = next(take)
                        bursts, played = bursts + 1, played + sounding
                    else:
                        sounding = True                   # nobody else is playing: not a background here
                if not sounding:
                    continue
                if mode == 'by note' or (mode == 'by burst' and first):
                    who += 1
                for p in (active if mode == 'together' else [active[who % len(active)]]):
                    if (p, c) not in chord:
                        chord[p, c] = [voice_pitch(piece, v, a, octave[p][a], INSTRUMENTS[p]) for v in range(4)]
                    if chord[p, c][0] is None:
                        continue
                    x, n = line[p], len(line[p]['figure'])
                    barred = [y for y in (x['last'], own.get(p)) if y is not None]
                    for step in range(n):                 # the figure's next note that is not the one just played
                        v = x['figure'][(x['i'] + step) % n]
                        pitch = chord[p, c][v]
                        if all(abs(pitch - y) > SAME_NOTE for y in barred):
                            break
                    else:                                 # the chord has no other note: the octave
                        step, v = 0, x['figure'][x['i'] % n]
                        top = 1200.0 * (max(INSTRUMENTS[p]['octaves']) + 1 + CSD_OCTAVE_OFFSET)
                        pitch = chord[p, c][v]
                        for move in (1200.0, -1200.0, 2400.0, -2400.0):
                            if pitch + move < top - 0.005 and all(abs(pitch + move - y) > SAME_NOTE for y in barred):
                                pitch += move
                                break
                    x['i'] += step + 1
                    x['last'] = own[p] = pitch
                    used[v] += 1
                    notes[p].append(dict(start=float(pos), dur=1.0, hold=MARTELE_HOLD, pitch=pitch, chord=chord[p, c],
                                         accent=int(first), env=1, phrase=k))
    again = sum(abs(m['pitch'] - n['pitch']) <= SAME_NOTE for p in names for m, n in zip(notes[p], notes[p][1:]))
    if used.sum():
        print('  martele: the figures\' notes are ' + ', '.join(f'{x:.0%} {name}' for x, name in zip(used / used.sum(), ('soprano', 'alto', 'tenor', 'bass')))
              + f'; a player has the same note twice running {again} times in {int(used.sum())}'
              + (f'; {played} of {bursts} bursts played where another section is in ({played / bursts:.0%}, --martele_density {density:g})'
                 if density < 1.0 and bursts else ''))
    shaped = [x for p in names for x in fade_repeats(notes[p], piece['shapes'])]
    if shaped:
        lengths = [x[1] for x in shaped]
        print(f'  martele: {len(shaped)} stretches on one chord shaped, {np.median(lengths) / 4:.1f} beats long at the median, '
              f'{max(lengths) / 4:.1f} at most; {sum(x >= REPEAT_LONG for x in lengths)} long enough for all three parts of the shape; '
              + '; '.join(f'{sum(x[0] == j for x in shaped)} {name}' for j, name in enumerate(MARTELE_SHAPES)))
    return notes


def close_gaps(notes, keep):
    """A martele player's notes after the dropouts (keep: which are left): where a note left out
    has brought the same note twice running, the second moves to another note of its chord, one
    that is not the note after it either if there is one.  -> how many were moved."""
    kept = [n for n, k in zip(notes, keep) if k]
    moved = 0
    for j in range(1, len(kept)):
        before, n = kept[j - 1], kept[j]
        if n['start'] - before['start'] > REPEAT_GAP or abs(n['pitch'] - before['pitch']) > SAME_NOTE:
            continue
        after = kept[j + 1]['pitch'] if j + 1 < len(kept) and kept[j + 1]['start'] - n['start'] <= REPEAT_GAP else None
        other = [x for x in n['chord'] if abs(x - before['pitch']) > SAME_NOTE]
        clear = [x for x in other if after is None or abs(x - after) > SAME_NOTE]
        if other:
            n['pitch'], moved = (clear or other)[0], moved + 1
    return moved


def fade_repeats(notes, rng):
    """Give a player's notes their gain (dB) while the chord stays the same, one of MARTELE_SHAPES drawn
    for each such run: see REPEAT_FADE.  -> (shape, length in steps) of the runs of three notes or more."""
    notes.sort(key=lambda n: n['start'])
    runs, run = [], []
    for n in notes + [None]:
        if run and (n is None or any(abs(x - y) > SAME_NOTE for x, y in zip(n['chord'], run[-1]['chord']))
                    or n['phrase'] != run[-1]['phrase']
                    or n['start'] - run[-1]['start'] > REPEAT_GAP):
            runs.append(run)
            run = []
        if n is not None:
            run.append(n)
    shaped = []
    for run in runs:
        if len(run) < 3:
            continue
        t0, length = run[0]['start'], run[-1]['start'] - run[0]['start']
        shape = int(rng.integers(len(MARTELE_SHAPES)))
        shaped.append((shape, length))
        if shape >= 2:                                    # a crescendo or a decrescendo: one line from end to end
            span = min(REPEAT_FLOOR + REPEAT_PEAK, REPEAT_FADE * length)
            loud = REPEAT_PEAK * span / (REPEAT_FLOOR + REPEAT_PEAK)      # the loud end; the soft one is span below it
            for n in run:
                part = (n['start'] - t0) / length
                n['gain'] = loud - span * (1.0 - part if shape == 2 else part)
            continue
        rise = float(np.clip(length / 3.0, *REPEAT_RISE)) if length >= REPEAT_LONG else 0.0
        low = -min(REPEAT_FLOOR, REPEAT_FADE * (length - rise))       # where the fade has got to when the rise begins
        for n in run:
            t = n['start'] - t0
            if rise and t > length - rise:
                n['gain'] = low + (REPEAT_PEAK - low) * (t - (length - rise)) / rise
            else:
                n['gain'] = -min(REPEAT_FLOOR, REPEAT_FADE * t)
        if shape == 1:                                    # upside down, between the same loudest and softest
            both = max(n['gain'] for n in run) + min(n['gain'] for n in run)
            for n in run:
                n['gain'] = both - n['gain']
    return shaped


# ----------------------------------------------------------------------------------------------
# The notes as ball9.csd reads them, and the files
# ----------------------------------------------------------------------------------------------
def to_rows(player, notes, piece, tempo, loud, scale, voice_time, rng, rubato_ms):
    """A player's notes as rows of the 16 columns WreckingCrew.py writes (start and length in beats).
    loud: the player's level in each of its section's phrases."""
    spec = INSTRUMENTS[player]
    vt = voice_time[spec['voice']]
    late = {}                                             # one small delay per onset: a chord stays together
    rows = []
    for n in notes:
        cents = n['pitch'] % 1200.0
        octave = int(round((n['pitch'] - cents) / 1200.0)) - CSD_OCTAVE_OFFSET
        if cents > 1199.995:                              # would be written 1200.00
            cents, octave = 0.0, octave + 1
        whole = int(n['start'])
        if whole not in late:
            late[whole] = rng.uniform(0.0, rubato_ms / 1000.0) * tempo / 60.0
        hold = n.get('hold', n.get('ring', n['dur'])) * TPQ
        if spec.get('mono') and 'hold' not in n:          # one note at a time: clear of the next one's onset
            hold = n['dur'] * TPQ - (rubato_ms + 4.0) / 1000.0 * tempo / 60.0
        level = float(loud[n['phrase']]) * 10.0 ** (n.get('gain', 0.0) * piece['shape_depth'] / 20.0)        # ball9.csd: p15 multiplies the amplitude
        rows.append([1, n['start'] * TPQ + late[whole], max(hold, 0.05),
                     int(np.clip(spec['vel'] + 2 * n['accent'] + round(4 * (float(loud[n['phrase']]) - 0.85))
                                 + rng.integers(-1, 2), 50, 90)),
                     round(cents, 2), octave, vt['csound_voice'], spec['pan'], n['env'], 0, 0,
                     n['env'], 0, 0, round(max(0.5 * level, (spec['vol'] + vt['volume_factor']) * level * scale), 3),
                     int(piece['raw_of_step'][min(whole, len(piece['raw_of_step']) - 1)])])
    return rows


def seconds_at(beat, tempo_map):
    """The time in seconds of a beat under a Csound t statement, tempo_map its (beat, tempo) pairs.
    Between two pairs Csound goes in a straight line from the one length of a beat (60 / tempo) to
    the other; after the last pair the last tempo holds."""
    t = 0.0
    for (b0, m0), (b1, m1) in zip(tempo_map[:-1], tempo_map[1:]):
        if beat <= b0:
            break
        x = min(beat, b1) - b0
        d0, d1 = 60.0 / m0, 60.0 / m1
        t += d0 * x + (d1 - d0) * x * x / (2.0 * (b1 - b0)) if b1 > b0 else 0.0
    return t + max(0.0, beat - tempo_map[-1][0]) * 60.0 / tempo_map[-1][1]


def write_csd(rows, stored_gliss, tempo_map, path='new_output.csd'):
    """ball9.csd with the bend tables and these notes as its score; the tempo as (beat, tempo) pairs."""
    content, _ = dmu.load_csd(wc.CSD_FILE, strip_f0=True)
    if os.path.exists(path):
        os.remove(path)
    with open(path, 'w') as f:
        f.write(content + '\n')
        for table in stored_gliss:
            f.write('f' + ' '.join(str(x) for x in table) + '\n')
        f.write(';Inst\tSta\tHold\tVel\tTon\tOct\tVoi\tSte\tEn1\tGls\tUps\tRen\t2gl\t3gl\tVol\n')
        for row in rows:
            f.write('i ' + '\t'.join(f'{x:.4f}' if i in (1, 2) else f'{x:.2f}' if i == 4 else f'{x:.3f}' if i == 14
                                    else str(int(round(x))) for i, x in enumerate(row)) + '\n')
        f.write('t ' + ' '.join(f'{b:g} {m:g}' for b, m in tempo_map) + '\n</CsScore>\n</CsoundSynthesizer>\n')


def quartet(version, args, rng):
    """One chorale: tuning and score in, csd (and mp3 and npy) out.  -> the rows written."""
    piece = load_piece(version, args.numpy_dir, args.cent_file_partial, args.include_slice, args.hold_rests, args.chaconne)
    params = wc.parse_params_from_filename(piece['path']) or {}
    tolerance = params.get('tolerance', args.tolerance)
    ratio_factor = params.get('ratio_factor', args.ratio_factor)
    limit_max = params.get('limit_max', args.limit_max)
    tag = 'v' if args.density_level is None else str(int(np.clip(args.density_level, 0, DENSEST)))    # in the file name

    n_cols = piece['midi'].shape[1]
    m, t, live = piece['midi'], piece['cents'], piece['sounding']
    piece['same_next'] = (np.all(m[:, 1:] == m[:, :-1], axis=0) & np.all(np.abs(t[:, 1:] - t[:, :-1]) < 0.005, axis=0)
                          & np.all(live[:, 1:] == live[:, :-1], axis=0))
    ap = int(rng.choice(sorted(HOLD_SETS))) if args.ap is None else args.ap
    hold = rng.choice(HOLD_SETS[ap], size=n_cols)
    piece['col_start'] = np.concatenate(([0], np.cumsum(hold))).astype(int)
    for name in ('cents', 'midi', 'sounding'):
        piece[name] = np.repeat(piece[name], hold, axis=1)
    piece['raw_of_step'] = np.repeat(piece['raw'], hold)
    n_steps = piece['midi'].shape[1]
    tempo = args.tempo or int(round(int(rng.choice(np.arange(100, 124, 4))) * args.speed))
    dens = density_curve(n_steps, None if tag == 'v' else int(tag), rng)
    if any(level is not None for *_, level in piece['copies']):       # a copy at its own level; x: none given
        for c0, c1, level in piece['copies']:
            if level is not None:
                dens[piece['col_start'][c0]:piece['col_start'][c1]] = level
        tag += 'c' + ''.join('x' if level is None else str(level) for *_, level in piece['copies'])
    # The loudness shapes, the dropouts, the tuttis and the order the sections join in have their
    # own draws: the rest stays as it was.
    piece['shapes'], drops, plan, turns, thin = rng.spawn(5)
    present = [x for x in SECTIONS if any(INSTRUMENTS[p]['section'] == x for p in args.players)]
    order, drop = ([present[j] for j in turns.permutation(len(present))] for _ in range(2))      # both drawn, named or not: naming one leaves the other as it was
    order = [x for x in args.join_order or [] if x in present] or order
    drop = [x for x in args.ending_drop_order or [] if x in present] or drop
    at = ladder(order)
    comp, ending = np.full(n_cols, FULL), np.zeros(n_cols, bool)
    if args.complexity_factor:                            # the ground's first statement, shared out among the levels
        theme, levels = piece['theme'], args.complexity_factor
        if len(levels) > len(theme):
            raise SystemExit(f'--complexity_factor gives {len(levels)} levels for a first statement of {len(theme)} chords')
        for j, c in enumerate(theme):
            comp[c] = levels[j * len(levels) // len(theme)]
        tag += 'k' + ''.join(str(x) for x in levels)
        runs = [c for c in theme if c == theme[0] or comp[c] != comp[c - 1] or c - 1 not in theme]
        print('complexity: ' + ', '.join(f'{comp[c]} from chord {c}' for c in runs)
              + f'; {FULL} after chord {theme[-1]}' + ('' if theme[0] == 0 else f' and before chord {theme[0]}'))
        more = dict(percussion=f' (slow arpeggios; the quick figures at {at["quick"]}, in all four readings at {at["forms"]})'
                    if at['forms'] > at['slow'] else '',
                    sustained=f' (the chorale as written; swells at {at["swells"]})' if at['swells'] > at.get('sustained', FULL) else '')
        print(f'joining ({"--join_order" if args.join_order else "drawn"}): '
              + ', '.join(f'{x} at {at[x]}{more.get(x, "")}' for x in order))
        # The ending: the chords of the last --include_slice, back from the last chord of the piece
        # to where that slice begins (or a chaconne copy inside it ends); with one slice or none,
        # the last chords, as many as the first statement has.  Never any of the first statement.
        # Its levels are shared out among them from the last to the first.
        count = len(theme)
        if len(args.include_slice or []) > 1:
            start = min(a for a, b in args.include_slice if a <= piece['raw'][-1] < b)
            count = 1
            while count < n_cols and piece['raw'][n_cols - 1 - count] == piece['raw'][n_cols - count] - 1 >= start:
                count += 1
        count = min(count, n_cols - 1 - theme[-1])
        if args.ending_drop_order == ['none']:
            print('ending: everyone in (--ending_drop_order none)')
        elif count < 1:
            print('ending: no chords after the first statement, so nobody leaves')
        else:
            first = n_cols - count
            ending[first:] = True
            for j in range(count):                        # counted from the last chord, as the first statement's are from its first
                comp[n_cols - 1 - j] = levels[j * len(levels) // count]
            runs = [c for c in range(first, n_cols) if c == first or comp[c] != comp[c - 1]]
            print('ending: ' + ', '.join(f'{comp[c]} from chord {c}' for c in runs) + f', to the last chord, {n_cols - 1}')
    piece['on'] = chords_on(comp, order, drop, ending)
    if ending.any():
        gone = {x: [c for c in np.flatnonzero(ending) if not piece['on'][x][c]] for x in drop}
        print(f'leaving ({"--ending_drop_order" if args.ending_drop_order else "drawn"}): '
              + ', '.join(f'{x} from chord {gone[x][0]}' if gone[x] else f'{x} stays to the end' for x in drop))
    piece['complexity'] = comp
    piece['shape_depth'] = args.shape_depth
    raw = piece['raw']
    joins = [c for c in range(1, n_cols) if raw[c] != raw[c - 1] + 1]            # where the score is spliced
    if args.restart_at == 'chord':
        starts, restart = [], np.ones(n_cols, bool)
    else:
        by_phrase, by_measure, n_score = score_boundaries(version)
        if n_score != piece['n_score']:
            raise SystemExit(f'{version}: the score has {n_score} sixteenths and the tuning {piece["n_score"]}: '
                             f'--restart_at chord does without the score')
        starts = by_phrase if args.restart_at == 'phrase' else by_measure
        restart = np.isin(raw, starts)
        restart[[0] + joins] = True
    piece['restart'] = restart
    if starts:
        print(f'restarts: the figures go through the chord changes and start again at each {args.restart_at} of the score '
              f'(chords {" ".join(str(x) for x in starts)}) and at each splice: {int(restart.sum())} places in {n_cols} chords')
    breaks = [c for c in range(1, n_cols) if comp[c] != comp[c - 1] or ending[c] != ending[c - 1]]
    print(f'{n_cols} chords, each ' + ', '.join(str(x) for x in HOLD_SETS[ap][:-1]) + f' or {HOLD_SETS[ap][-1]} steps (ap{ap}): {n_steps} steps; tempo {tempo}, density '
          + (tag if tag[0] != 'v' else 'varying: ' + ' '.join(f'{x:.1f}' for x in dens[::max(1, n_steps // 8)])))

    # Everyone in (TUTTI): decided for stretches of a few chords at a time, the same for all four
    # sections, which each begin a new phrase where one starts and ends.
    # Stretches are taken at random, each with the odds its density gives it, until they come to the
    # share of the piece those odds ask for: a tenth of a piece at level 5, not a tenth give or take.
    tutti = np.zeros(n_cols + 1, dtype=bool)
    stretches = phrases(n_cols, plan, piece['copies'], breaks)
    odds = [float(np.interp(dens[(piece['col_start'][c0] + piece['col_start'][c1] - 1) // 2], range(len(TUTTI)), TUTTI)) for c0, c1 in stretches]
    want, have = sum(x * (c1 - c0) for x, (c0, c1) in zip(odds, stretches)), 0
    for j in plan.permutation(len(stretches)):
        c0, c1 = stretches[j]
        if odds[j] > 0.0 and abs(have + (c1 - c0) - want) < abs(have - want):
            tutti[c0:c1] = True
            have += c1 - c0
    breaks = sorted(set(breaks) | {c for c in range(1, n_cols) if tutti[c] != tutti[c - 1]})
    if tutti.any():
        print(f'everyone is in for {tutti[:n_cols].mean():.0%} of the chords')
    last_chord = int(piece['col_start'][n_cols - 1])

    voice_time = atu.init_voice_time()
    scale = min(1.0, (4.0 / len(args.players)) ** 0.5)    # sixteen players, each at half a quartet player's level
    rows = []
    left_out = total = moved = 0
    for section in SECTIONS:
        names = [p for p in args.players if INSTRUMENTS[p]['section'] == section]
        if not names:
            continue
        spans = phrases(n_cols, rng, piece['copies'], breaks)
        playing = who_plays(names, spans, piece['col_start'], dens, rng, tutti)
        octave = {p: octave_plan(INSTRUMENTS[p], piece['col_start'], rng) for p in names}
        fresh = new_patterns(len(spans), args.pattern_change)
        if section == 'percussion':
            notes = percussion_section(piece, names, spans, playing, octave, rng, fresh)
        elif section == 'sustained':
            notes = sustained_section(piece, names, spans, playing, octave, rng, tempo)
        elif section == 'bass':
            notes = bass_section(piece, names, spans, playing, octave, rng, tempo, fresh)
        else:
            notes = martele_section(piece, names, spans, playing, octave, rng, fresh, args.martele_density, thin)
        print(f'  {section}: {len(spans)} phrases, {np.mean([len(x) for x in playing]):.1f} players in on average'
              + (f', a new pattern at {sum(fresh)} of them' if section != 'sustained' and not all(fresh) else ''))
        for p in names:
            # DROPOUT: a note is left out at random where the density is low; not the chorale as written
            # (a low --complexity_factor) and not the last chord.  Done here, so the notes kept are
            # the same notes whatever is left out, but for the martele section's, which do not let a
            # note left out bring the same note twice running (close_gaps).
            keep = [n.get('plain') or n['start'] >= last_chord
                    or drops.random() >= np.interp(dens[min(int(n['start']), n_steps - 1)], range(len(DROPOUT)), DROPOUT) for n in notes[p]]
            if section == 'martele':
                moved += close_gaps(notes[p], keep)
            loud = np.clip(rng.normal(0.85, 0.10, size=len(spans)), 0.6, 1.0)
            mine = to_rows(p, notes[p], piece, tempo, loud, scale, voice_time, rng, args.rubato_ms)
            total, left_out = total + len(mine), left_out + len(mine) - sum(keep)
            mine = [r for r, k in zip(mine, keep) if k]
            rows.extend(mine)
            if mine:
                pitches = [round((r[5] + CSD_OCTAVE_OFFSET) * 12 + r[4] / 100.0) for r in mine]
                print(f'    {p:18s} {len(mine):5d} notes, MIDI {min(pitches)}-{max(pitches)}, '
                      f'in {sum(p in x for x in playing)} of {len(spans)} phrases')
            else:
                print(f'    {p:18s} no notes')
    if left_out:
        print(f'dropouts: {left_out} of {total} notes left out ({left_out / total:.0%})'
              + (f'; {moved} martele notes moved to another note of the chord, not to follow the same note' if moved else ''))
    if not rows:
        raise SystemExit('no notes at all')
    rows.sort(key=lambda r: (r[1], r[6], r[5] * 1200 + r[4]))
    rows = np.array(rows, dtype=float)
    end_beats = float((rows[:, 1] + rows[:, 2]).max())
    # The tempo (a Csound t statement).  --tempo_curve: its PLACE FACTOR pairs are places along the
    # piece, 0 its first beat and 1 the end of its last chord, and the tempo there as a part of
    # the tempo of the piece, with straight lines between and the first and last factors held
    # outside them.  The ending slows on top of that: over the last --ritard_chords sixteenths of
    # the score the tempo falls to --ritard_to of what it would have been.
    last_beat = n_steps * TPQ
    first = max(0, n_cols - args.ritard_chords)
    slowing = args.ritard_chords > 0 and args.ritard_to != 1.0
    curve = [(x * last_beat, f) for x, f in zip(args.tempo_curve[0::2], args.tempo_curve[1::2])] if args.tempo_curve else [(0.0, 1.0)]
    ritard = [(piece['col_start'][first] * TPQ, 1.0), (last_beat, args.ritard_to)] if slowing else [(0.0, 1.0)]
    tempo_map = [(b, round(tempo * float(np.interp(b, *zip(*curve)) * np.interp(b, *zip(*ritard))), 2))
                 for b in sorted({0.0, last_beat} | {float(b) for b, _ in curve + ritard})]
    while len(tempo_map) > 1 and tempo_map[-1][1] == tempo_map[-2][1]:       # nothing changes after the point before
        del tempo_map[-1]
    if args.tempo_curve:
        print('tempo curve: ' + ', '.join(f'{m:g} at beat {b:g}' for b, m in tempo_map))
        print('  for the video: --tempo-map "' + ' '.join(f'{b:g} {m:g}' for b, m in tempo_map) + '"')
    if slowing:
        there = seconds_at(last_beat, tempo_map) - seconds_at(ritard[0][0], tempo_map)
        plain = [(b, tempo * float(np.interp(b, *zip(*curve)))) for b, _ in tempo_map] + [(last_beat + 1.0, tempo * curve[-1][1])]
        print(('ritard: from' if args.tempo_curve else f'ritard: tempo {tempo} to') + f' beat {ritard[0][0]:g} (chord {first} of {n_cols}), slowing to '
              f'{tempo_map[-1][1]:g} at beat {last_beat:g}: the last {n_cols - first} chords take '
              f'{there:.1f} s, not {seconds_at(last_beat, plain) - seconds_at(ritard[0][0], plain):.1f}')
    duration = round(seconds_at(end_beats, tempo_map) + TAIL_SECONDS)
    stamp = str(dmu.format_seconds_to_minutes(duration))[3:8]
    if duration >= 3600:
        raise SystemExit(f'{duration} seconds is an hour or more: a faster --tempo or another --ap')
    mod = atu.windows_compliant_filename(
        f'{version[-3:]}{args.mod_letter}_q{tag}_t{tolerance}_d{stamp}_t{tempo:03}_ap{ap}_lm{limit_max}_r{ratio_factor:.2f}')
    write_csd(rows, [], tempo_map)
    print(f'wrote new_output.csd: {rows.shape[0]} notes, {stamp} at tempo {tempo}: b{mod}')
    if args.notes_out:
        np.save(args.notes_out, rows)
    if not args.csound:
        return rows
    wc.play_csound(csound=True, play=False)               # its return value is grep's, not csound's
    if args.convolve:
        wc.trim_csound(mod, duration, trim=True, mp3=args.mp3, reverb=args.reverb)
        if args.mp3:
            os.makedirs(wc.UPLOADS_DIR, exist_ok=True)
            np.save(os.path.join(wc.UPLOADS_DIR, f'b{mod}.npy'), rows)
            print(f'Uploads/b{mod}.mp3 and .npy')
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description='A tuned chorale for four sections of four players',
                                 formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    ap.add_argument('--chorale_list', '--chorale', dest='chorales', nargs='+', required=True, help='e.g. bwv338 bwv339')
    ap.add_argument('--numpy_dir', default='Archive/straw-man/best-tunings', help='where the tuning arrays are')
    ap.add_argument('--cent_file_partial', default='-opt.npy', help='tuning file suffix after the name')
    ap.add_argument('--players', nargs='+', default=DEFAULT_PLAYERS, choices=sorted(INSTRUMENTS), metavar='PLAYER',
                    help='the players, each once (default: all sixteen): '
                         + ', '.join(f'{k} ({v["section"]})' for k, v in INSTRUMENTS.items()))
    ap.add_argument('--density_level', type=int, default=None,
                    help=f'how many play, 0 to {DENSEST}: 3 is one or two players in each section; 2 one each; 1 and 0 '
                         'one each who leaves out a quarter or a half of the notes at random; 4 two each; 5 two or '
                         'three each, with everyone in a tenth of the time; 6 three or four each, with everyone in a '
                         'quarter of the time; 7 all sixteen all the time (PLAYING, DROPOUT, TUTTI at the top of the '
                         'program).  Default: it wanders slowly over the piece, between 0 and 5')
    ap.add_argument('--complexity_factor', '--complexity-factor', nargs='+', type=int, choices=range(6), metavar='LEVEL',
                    help='how much is done to the chorale over the first statement of the chaconne section (the first '
                         '--chaconne_section, before its copies; without one, the whole piece), e.g. '
                         '--complexity_factor 0 1 2 3 4 5: its chords are shared out among these levels in order.  '
                         'The four sections join one at a time, at levels ' + ', '.join(str(x) for x in JOIN_AT[:-1])
                         + f' and {JOIN_AT[-1]}, in an order drawn for each piece (or --join_order).  The arpeggios are '
                         'slow at the level they join, quick too a level later and in all four readings a level after '
                         f'that; the winds play the chorale as written until level {SWELLS_AT}, then swell from note to '
                         'note; at 5 everyone does everything.  The ending takes the levels backwards (see '
                         '--ending_drop_order), and everything between is at 5 (default: 5 all through)')
    ap.add_argument('--join_order', '--join-order', nargs='+', choices=SECTIONS, metavar='SECTION',
                    help='with --complexity_factor: the sections in the order they join, e.g. --join_order bass percussion '
                         'martele sustained; sustained percussion bass martele is the order it always used to be '
                         '(default: drawn at random for each piece, and printed)')
    ap.add_argument('--ending_drop_order', '--ending-drop-order', nargs='+', choices=SECTIONS + ['none'], metavar='SECTION',
                    help='with --complexity_factor: the sections in the order they leave over the ending, which is the '
                         'last --include_slice (with only one slice or none, the last chords of the piece, as many '
                         'as the first statement has) and takes the levels of --complexity_factor backwards, e.g. --ending_drop_order '
                         'sustained martele percussion bass ends with the bass section alone; none: everyone stays in '
                         'to the end, as it used to be (default: drawn at random for each piece, and printed; it has '
                         'nothing to do with the order they joined in)')
    ap.add_argument('--pattern_change', '--pattern-change', type=float, default=1.0, metavar='PART',
                    help='how often the percussion, bass and martele sections take a new pattern (figures, rhythm, bursts): '
                         'the part of their changes of players at which they do.  1: at every one; 0.5: at every second one, '
                         'so a pattern lasts twice as long; 0.25: every fourth.  The notes of the martele bursts are '
                         'new at every one all the same: it is their rhythm that is kept.  The chords last as long as they '
                         'would without it and the players change as often, but who plays when is drawn differently '
                         '(default: %(default)s)')
    ap.add_argument('--martele_density', '--martele-density', type=float, default=1.0, metavar='PART',
                    help='how much of the martele section is heard: the part of its bursts that are played, the others '
                         'silence.  1: all of them; 0.25: one of every four, a background.  It plays them all where it is '
                         'the only section playing.  Nothing else in the piece changes with it (default: %(default)s)')
    ap.add_argument('--restart_at', '--restart-at', choices=['phrase', 'measure', 'chord'], default='phrase',
                    help='where the arpeggio figures and the martele bursts start again from their first note.  phrase: '
                         'at each phrase of the chorale (after a fermata in the soprano), running straight through the '
                         'changes of chord between; measure: at each bar line; chord: with every chord, as they used to')
    ap.add_argument('--ap', type=int, default=None, choices=sorted(HOLD_SETS),
                    help='how long the chords last: each sixteenth of the score is held for a number of sixteenths drawn from '
                         + '; '.join(f'{k}: {", ".join(str(x) for x in v)}' for k, v in sorted(HOLD_SETS.items()))
                         + ' (default: one of the sets, drawn at random)')
    ap.add_argument('--tempo', type=int, default=0, help='quarter notes a minute (0: drawn from 100 to 120)')
    ap.add_argument('--speed', type=float, default=1.0, help='multiply the drawn tempo')
    ap.add_argument('--ritard_chords', type=int, default=5, metavar='N',
                    help='the ending slows down over the last N sixteenths of the score (32 is two bars of 4/4); 0: no slowing (default: %(default)s)')
    ap.add_argument('--ritard_to', type=float, default=0.5, metavar='X',
                    help='the tempo at the end of the last chord, as a part of the tempo of the piece')
    ap.add_argument('--tempo_curve', '--tempo-curve', nargs='+', type=float, metavar='PLACE FACTOR',
                    help='the tempo along the piece: pairs of a place (0 the start, 1 the end, 0.75 three quarters of the '
                         'way through, counted in beats) and the tempo there as a part of the tempo of the piece, with '
                         'straight lines between, e.g. --tempo_curve 0.6 1 0.72 0.7 0.8 1.3 0.92 1: steady, slowing to '
                         '0.7 at 0.72, up to 1.3 at 0.8, back to the tempo by 0.92.  The ritard comes on top of it '
                         '(default: one tempo all through)')
    ap.add_argument('--shape_depth', type=float, default=1.0, metavar='X',
                    help='how far the loudness shapes of the arpeggios and the martele bursts move (SHAPES): 1 as set at '
                         'the top of the program, 0.5 half as many dB, 0 not at all, 1.5 half as much again (default: %(default)s)')
    ap.add_argument('--seed', type=int, default=None, help='make the same piece again (default: a new one each run; the seed is printed)')
    ap.add_argument('--rubato_ms', type=float, default=8.0, help='each onset up to this many ms late')
    ap.add_argument('--include_slice', nargs=2, type=int, metavar=('START', 'END'), action='append',
                    help='play only these sixteenths of the score, [START, END); may be repeated')
    ap.set_defaults(chaconne=None)
    ap.add_argument('--chaconne_section', '--chaconne-section', nargs=2, type=int, metavar=('START', 'END'),
                    action=ChaconneOption,
                    help='sixteenths of the score, [START, END), copied in after each --chaconne_insert_after before '
                         'anything is drawn, so every copy is a variation with chord lengths, phrases and players of '
                         'its own, e.g. --chaconne_section 0 36.  May be given more than once: the --chaconne_* '
                         'options after each one go with that section')
    ap.add_argument('--chaconne_insert_after', '--chaconne-insert-after', nargs='+', type=int, metavar='CHORD',
                    action=ChaconneOption,
                    help='the sixteenth of the score (inside an --include_slice) after which the section is copied in; '
                         'several allowed, e.g. --chaconne_insert_after 35')
    ap.add_argument('--chaconne_repeats', '--chaconne-repeats', type=int, metavar='N', action=ChaconneOption,
                    help='copies of the section back to back at each --chaconne_insert_after (default: 1)')
    ap.add_argument('--chaconne_density', '--chaconne-density', nargs='+', type=int, choices=range(DENSEST + 1), metavar='LEVEL',
                    action=ChaconneOption,
                    help=f'density level 0-{DENSEST} for each copy of the section in order, e.g. --chaconne_density 1 5 2 4 '
                         'with --chaconne_repeats 4 (cycled if fewer are given); the first time through and the '
                         'rest of the piece stay at --density_level, or wander without one')
    ap.add_argument('--hold_rests', action='store_true', help='hold a voice through its rests')
    ap.add_argument('--mod_letter', default='q', help='letter after the chorale number in the file name')
    ap.add_argument('--tolerance', type=int, default=1, help='for the file name, when the tuning path does not say')
    ap.add_argument('--ratio_factor', type=float, default=1.5, help='for the file name, when the tuning path does not say')
    ap.add_argument('--limit_max', type=int, default=17, help='for the file name, when the tuning path does not say')
    ap.add_argument('--reverb', type=float, default=wc.REVERB, help=f'convolved hall in the mix, 0 to {wc.REVERB_MAX}')
    ap.add_argument('--notes_out', help='also save the note array here')
    ap.add_argument('--no_csound', dest='csound', action='store_false', help='stop after writing new_output.csd')
    ap.add_argument('--no_convolve', dest='convolve', action='store_false', help='no hall, no trim, no mp3')
    ap.add_argument('--no_mp3', dest='mp3', action='store_false', help='leave the wav in ~/Music/sflib')
    args = ap.parse_args(argv)
    if not 0 <= args.reverb <= wc.REVERB_MAX:
        ap.error(f'--reverb must be between 0 and {wc.REVERB_MAX}')
    for g in args.chaconne or []:
        if 'section' not in g or 'insert_after' not in g:
            ap.error('--chaconne_section and --chaconne_insert_after go together, one of each for every section')
        if g['section'][1] <= g['section'][0]:
            ap.error(f'--chaconne_section: END ({g["section"][1]}) must be greater than START ({g["section"][0]})')
        g.setdefault('repeats', 1)
        g.setdefault('density', None)
        if g['repeats'] < 1:
            ap.error('--chaconne_repeats must be at least 1')
    if args.ritard_chords < 0 or not 0.1 <= args.ritard_to <= 1.0:
        ap.error('--ritard_chords must be 0 or more and --ritard_to between 0.1 and 1')
    if args.tempo_curve:
        places, factors = args.tempo_curve[0::2], args.tempo_curve[1::2]
        if (len(places) != len(factors) or any(not 0.0 <= x <= 1.0 for x in places) or any(not 0.25 <= f <= 4.0 for f in factors)
                or any(b <= a for a, b in zip(places[:-1], places[1:]))):
            ap.error('--tempo_curve: PLACE FACTOR pairs, the places from 0 to 1 and each after the one before, the factors from 0.25 to 4')
    if not 0.0 < args.pattern_change <= 1.0:
        ap.error('--pattern_change must be more than 0 and no more than 1')
    if not 0.0 <= args.martele_density <= 1.0:
        ap.error('--martele_density must be between 0 and 1')
    if len(set(args.players)) < len(args.players):
        ap.error('--players: each instrument once')
    for option, named in (('--join_order', args.join_order), ('--ending_drop_order', args.ending_drop_order)):
        if not named or named == ['none']:
            continue
        if not args.complexity_factor:
            ap.error(f'{option} goes with --complexity_factor, which gives the levels')
        missing = [x for x in SECTIONS if x not in named and any(INSTRUMENTS[p]['section'] == x for p in args.players)]
        if len(set(named)) < len(named) or 'none' in named or missing:
            ap.error(f'{option}: each section once' + (f'; {", ".join(missing)} not named' if missing else ''))
    if not os.path.isabs(args.numpy_dir):
        args.numpy_dir = os.path.join(local_dir, args.numpy_dir)
    os.chdir(local_dir)                                   # new_output.csd, ball9c.csd and trim.sh are used from here
    logging.getLogger().setLevel(logging.WARNING)
    seed = args.seed if args.seed is not None else int(np.random.default_rng().integers(1, 100000))
    for i, version in enumerate(args.chorales):
        print(f'{version}: seed {seed + i}')
        quartet(version, args, np.random.default_rng(seed + i))


if __name__ == '__main__':
    main()
