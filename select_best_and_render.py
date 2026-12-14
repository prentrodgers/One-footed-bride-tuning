#!/usr/bin/env python3
"""
select_best_and_render.py

Report on every tuned-array directory under --numpy_dir_root: chord quality and
a detailed picture of the adjacent-chord pitch-class gaps, so the trade-off
between the two is visible rather than collapsed into a single number.

This used to pick a winner with a hinge metric:

    combined = 10 * (gaps >= max_cents_slide) + 0.1 * mean_hard_gap + mean_score

That hinge is gone.  It had two problems.  First, it was blind below the
threshold: a tuning whose worst gap was 15¢ and one whose worst was 31¢ scored
identically, so the ranking always came down to a few tenths of chord score.
Second, `enforce_continuity` repairs a gap by shifting it to land on *exactly*
max_gap, and the hinge counted `gap >= max_cents_slide` — so a repaired 33¢ gap
was scored as a hard failure and buried, while an untouched 32¢ gap passed as
clean.  The threshold was measuring the repair step, not the music.

So this now reports instead of deciding.  For each directory it shows the gap
count, sum, mean, median, p90 and max, plus how many gaps exceed 10/20/30¢, and
then lists the largest individual gaps with their chord index, voice and note
name so they can be found by ear in the rendered audio.

--sort_by only orders the rows.  The default, best, puts first what the user listens for: tunings
with GapSum under --good_gapsum (10 by default: by ear, gaps that small are not heard), and among
them the fewest intervals built on a high prime (11, 13, 17, 19 - the High% column, chord_report's
SUMMARY figure) and then the lowest chord average (which tracks High% closely, r = 0.93 over 288
cells).  A chorale with no tuning under --good_gapsum leads with its lowest GapSum instead.  The
leading row per chorale is what --copy_npy_to and --render act on.

Bent and Bend (22 Nov 2026) are for tunings whose notes are not whole cents: a placed tuning
(spring_tuning.py --place) or a spring tuning.  Placement closes the gaps by giving every note one
pitch, and where two chords disagreed about a note it bends one of them: the gap becomes a chord a
few cents off its ratios.  Bent counts the chords with an interval past the tolerance, Bend adds up
how far past (the worst interval of each, in cents), and best ranks on GapSum + Bend, so a tuning is
not good for having traded its gaps for bent chords.  ChordAvg and ChordMax carry no 1000-point
penalty for those chords: they score every interval as its nearest ratio.  A tuning straight from
Straw_man_tuning_v2 has Bent 0 and the same ChordAvg as before.

Usage:
    python select_best_and_render.py \
        --numpy_dir_root Archive/straw-man \
        --chorale_list bwv256 \
        --suffix=-opt.npy \
        --sort_by gapsum --top_gaps 10
"""

import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import time

import numpy as np

base_dir = os.path.dirname(os.path.abspath(__file__))
if base_dir not in sys.path:
    sys.path.insert(0, base_dir)

import adaptive_tuning_util as atu

NOTE_NAMES = atu.set_accidentals(False)   # sharps: C♮ C♯ D♮ ...


def parse_dir_params(dirname):
    """Pull tuning parameters out of a directory name.

    Each field is read independently rather than by matching a fixed layout, so
    every naming convention this project has used still parses:
      t1_r1.25_lm17               current: tolerance, ratio and limit only
      t1_r1.25_s0_md33_sn0_lm17   stability / max_delta / snap encoded
      t2_r1.125_lm17_tmp3.0       temperature encoded
    Absent fields fall back to the values those runs used.  Returns None when the
    name carries no tolerance/ratio pair at all, so unrelated directories are
    left to the caller's defaults.
    """
    name = os.path.basename(dirname)
    tolerance = re.search(r'(?:^|_)t(\d+)(?:_|$)', name)
    ratio = re.search(r'_r([\d.]+?)(?:_|$)', name)
    if not tolerance or not ratio:
        return None

    limit_max = re.search(r'_lm(\d+)(?:_|$)', name)
    stability = re.search(r'_s([\d.]+)(?:_|$)', name)
    max_delta = re.search(r'_md(\d+)(?:_|$)', name)
    snap = re.search(r'_sn(\d+)(?:_|$)', name)
    return {
        'tolerance': int(tolerance.group(1)),
        'ratio_factor': float(ratio.group(1)),
        'limit_max': int(limit_max.group(1)) if limit_max else 23,
        'stability_factor': float(stability.group(1)) if stability else 0.0,
        'max_delta': int(max_delta.group(1)) if max_delta else 33,
        'snap_tolerance': int(snap.group(1)) if snap else 0,
    }


def find_tuning_files(d, version, suffix, fallback):
    """Every tuned array for `version` in directory `d`, with its parameters.

    Two layouts are in use: grid-search directories hold `{version}{suffix}` and
    encode the parameters in the directory name, while the archived collections
    hold `{version}_t{t}_r{r}_lm{lm}{suffix}` and encode them in the filename.
    Returns a list of (path, params); filename parameters win when present.
    """
    # Anchored so that '-opt.npy' does not also swallow '-trans-sa-opt.npy',
    # which a plain '*-opt.npy' glob would.
    pattern = re.compile(
        rf'^{re.escape(version)}(?:_t(\d+)_r([\d.]+)_lm(\d+))?{re.escape(suffix)}$')
    found = []
    for name in sorted(os.listdir(d)):
        m = pattern.match(name)
        if not m:
            continue
        params = dict(fallback)
        if m.group(1):
            params.update(tolerance=int(m.group(1)), ratio_factor=float(m.group(2)),
                          limit_max=int(m.group(3)))
        found.append((os.path.join(d, name), params))
    return found


def collect_gaps(cent_4n, sounding=None):
    """Every shared-pitch-class cent gap between adjacent chords.

    For each voice of each chord whose pitch class also appears in the previous
    chord, record the distance to the nearest occurrence of that pitch class.
    Returns a list of (gap, chord_idx, voice_idx, pitch_class, prev_cent, curr_cent).
    Gaps of 1¢ or less are dropped as rounding noise, matching what
    WreckingCrew's build_glides_array() treats as no movement.
    With `sounding`, a resting voice's placeholder is neither a gap nor the note
    a gap is measured from.
    """
    out = []
    every = np.ones(cent_4n.shape[0], dtype=bool)
    for i in range(1, cent_4n.shape[1]):
        prev_col, curr_col = cent_4n[:, i - 1], cent_4n[:, i]
        prev_ok = every if sounding is None else sounding[:, i - 1]
        curr_ok = every if sounding is None else sounding[:, i]
        if np.array_equal(prev_col, curr_col) and np.array_equal(prev_ok, curr_ok):
            continue                      # held chord: same cents, no transition
        prev_pcs = atu.pitch_class_from_cents(prev_col)
        curr_pcs = atu.pitch_class_from_cents(curr_col)
        for v, (pc, cv) in enumerate(zip(curr_pcs, curr_col)):
            if not curr_ok[v]:
                continue
            same_pc = [float(p) for p, ppc, ok in zip(prev_col, prev_pcs, prev_ok) if ppc == pc and ok]
            if not same_pc:
                continue
            prev_cent = min(same_pc, key=lambda p: atu.cent_distance_mod_1200(float(cv), p))
            gap = atu.cent_distance_mod_1200(float(cv), prev_cent)
            if gap > 1.0:
                out.append((gap, i, v, int(pc), prev_cent, float(cv)))
    return out


def summarize_gaps(gaps, max_cents_slide):
    """Reduce a gap list to the summary columns shown in the table."""
    if not gaps:
        return dict(n=0, total=0.0, mean=0.0, median=0.0, p90=0.0, mx=0.0,
                    over10=0, over20=0, over30=0, at_slide=0)
    g = np.array([x[0] for x in gaps])
    return dict(
        n=len(g), total=float(g.sum()), mean=float(g.mean()),
        median=float(np.median(g)), p90=float(np.percentile(g, 90)), mx=float(g.max()),
        over10=int((g > 10).sum()), over20=int((g > 20).sum()),
        over30=int((g > 30).sum()), at_slide=int((g >= max_cents_slide).sum()))


def score_array(cent_4n, tonal_diamond, tolerance, sounding=None):
    """Return (mean_score, max_score, max_chord_idx) for a (voices, N) array.

    Scored as the tuner scores it: one note per pitch class past four voices,
    and with `sounding` (atu.sounding_for_tuning) resting voices left out."""
    chord_scorer = atu.ChordScorer(
        tonal_diamond, unique_pitch_classes=atu.unique_pitch_classes_for(cent_4n.shape[0]))
    if sounding is not None:
        scores = atu.score_columns(chord_scorer, cent_4n, sounding, tolerance)
    else:
        scores = np.array([
            chord_scorer.score_chord(cent_4n[:, i], tolerance=tolerance)
            for i in range(cent_4n.shape[1])
        ])
    return float(np.mean(scores)), float(np.max(scores)), int(np.argmax(scores))


def chord_bends(cent_4n, tonal_diamond, tolerance, sounding=None):
    """A tuning's chords against the diamond, judged on the true (fractional) intervals.

    Returns dict(avg, mx, max_chord, bent, bend, worst, chords):
      avg, mx   the chord average and maximum with no penalty: every pair scored as its nearest ratio,
                picked as ChordScorer picks it.  For a tuning with no bent chord, score_array's own.
      bent      the chords with a pair past the tolerance (a chord held over several columns is one)
      bend      for each of those, how far past the tolerance its worst pair is, in cents, summed
      worst     the largest of those
      chords    [(cents past, first column, columns)] for the bent chords
      scores    each column's score, with no penalty
      pair_past each column's {(row, row): cents past the tolerance} (negative: within it)
    A pair counts as within tolerance up to tolerance + 0.5 cents from the exact ratio: the scorer
    compares whole cents with the ratio rounded to a whole cent, and allows that much.  So a tuning in
    whole cents is bent exactly where the scorer adds its 1000."""
    import chord_report                                    # imported here: chord_report imports this module
    cents = np.asarray(cent_4n, dtype=float)
    whole, exact, limit_score = tonal_diamond[:, 1], 1200.0 * np.log2(tonal_diamond[:, 0]), tonal_diamond[:, 2]
    unique = atu.unique_pitch_classes_for(cents.shape[0])
    scores, chords, pair_past = np.zeros(cents.shape[1]), [], []
    prev = prev_mask = None
    for i in range(cents.shape[1]):
        col = cents[:, i]
        mask = None if sounding is None else sounding[:, i]
        score, past = 0.0, 0.0
        pair_past.append({})
        for a, b in chord_report.voice_pairs(col, unique, mask):
            d = abs(float(atu.wrap600(col[a] - col[b])))
            if int(round(d)) > 0:
                k = int(np.argmin(np.abs(whole - round(d))))
                score += limit_score[k]
                pair_past[-1][(a, b)] = abs(d - exact[k]) - tolerance - 0.5
                past = max(past, pair_past[-1][(a, b)])
        scores[i] = round(score, 1)
        held = prev is not None and np.array_equal(prev, col) and (mask is None or np.array_equal(prev_mask, mask))
        if held and chords and chords[-1][1] + chords[-1][2] == i:
            chords[-1][2] += 1                              # the bent chord goes on sounding
        elif past > 1e-9 and not held:
            chords.append([past, i, 1])
        prev, prev_mask = col, mask
    return dict(avg=float(scores.mean()), mx=float(scores.max()), max_chord=int(scores.argmax()),
                bent=len(chords),
                bend=float(sum(c[0] for c in chords)), worst=max([c[0] for c in chords], default=0.0),
                chords=[tuple(c) for c in chords], scores=scores, pair_past=pair_past)


GOOD_GAPSUM = 10.0          # --good_gapsum: under this, the gaps (and the bends of a placed tuning) are not heard


def high_share(arr, limit_max, tolerance, sounding=None):
    """Percent of the tuning's intervals built on a high prime (chord_report's SUMMARY figure).
    Imported here, not at the top: chord_report imports this module."""
    import chord_report
    return chord_report.high_prime_share(arr, limit_max, tolerance, sounding=sounding)[0]


HIGH_TIE = 0.5   # percent: 'best' treats high-prime shares in the same half-point band as equal

SORT_KEYS = {
    # GapSum under GOOD_GAPSUM first, then the fewest high primes, then the lowest chord average;
    # a chorale with no such tuning leads with its lowest GapSum, the most listenable of the rest
    # (GapSum + Bend for a placed tuning, whose gaps were closed by bending chords; Bend is 0 otherwise)
    'best':   lambda r: ((False, r['high'], r['avg']) if r['rough'] < GOOD_GAPSUM
                         else (True, r['rough'], r['avg'])),
    'high':   lambda r: (r['high'], r['mean_score']),
    'score':  lambda r: r['mean_score'],
    'gapsum': lambda r: r['g']['total'],
    # Worst single jump first, total gap as the tie-break.  The worst jump is what
    # gets heard: on bwv261 this ordering put t3_r1.625_lm19 (max 11¢, sum 44) above
    # t3_r1.375_lm19 (max 14¢, sum 32), and the 11¢ tuning was the one that sounded
    # right — so a lower total does not make up for a bigger lurch.
    'maxgap': lambda r: (r['g']['mx'], r['g']['total']),
    # p90 ties are common on short chorales (bwv262 had two cells at 9.6), and the
    # leading row is what --copy_npy_to and --render act on, so break the tie on the
    # median rather than on alphabetical directory order.
    'p90':    lambda r: (r['g']['p90'], r['g']['median'], r['g']['total']),
    'over20': lambda r: (r['g']['over20'], r['g']['total']),
    'name':   lambda r: r['dir'],
}


def settle_high_ties(rows):
    """After the 'best' sort: among the rows under GOOD_GAPSUM, a run of rows whose high-prime share is
    within HIGH_TIE of the run's first counts as a tie, settled by the lower GapSum + Bend, then the
    lower chord average. On bwv336 a 9.0-cent bend at 4.3% had been listed above no bend at all at 4.6%."""
    good = [r for r in rows if r['rough'] < GOOD_GAPSUM]
    out, i = [], 0
    while i < len(good):
        j = i
        while j < len(good) and good[j]['high'] - good[i]['high'] <= HIGH_TIE:
            j += 1
        out += sorted(good[i:j], key=lambda r: (r['rough'], r['avg']))
        i = j
    rows[:len(good)] = out


def main():
    parser = argparse.ArgumentParser(
        description='Report chord quality and adjacent pitch-class gap detail for tuned-array directories')
    parser.add_argument('--numpy_dir_root', type=str, default='Archive/straw-man',
                        help='Root directory containing tuned-array subdirectories')
    parser.add_argument('--chorale_list', type=str, nargs='+', default=['bwv253'],
                        help='Chorale names to evaluate')
    parser.add_argument('--suffix', type=str, default='-opt.npy',
                        help='File suffix to report on (default: -opt.npy)')
    parser.add_argument('--alt_suffix', type=str, default='',
                        help='Second suffix to report as its own row when present, e.g. '
                             '-trans-sa-opt.npy. Both are reported side by side rather than '
                             'one being silently chosen (default: none)')
    parser.add_argument('--max_cents_slide', type=float, default=33.0,
                        help='Glissando reference: WreckingCrew slides a gap only below this '
                             'value. Shown as the final bucket column; it no longer discards '
                             'anything (default: 33)')
    parser.add_argument('--sort_by', type=str, default='best', choices=sorted(SORT_KEYS),
                        help='Row ordering. best = GapSum under --good_gapsum first, then fewest '
                             'high primes, then lowest chord average; high = fewest high primes; '
                             'score=mean chord score, gapsum=total gap cents, maxgap, p90, '
                             'over20=count of gaps above 20¢, name (default: best)')
    parser.add_argument('--good_gapsum', type=float, default=10.0,
                        help='GapSum (plus Bend, for a placed tuning) below which gaps are not heard; '
                             'best ranks these first (default: 10)')
    parser.add_argument('--top_gaps', type=int, default=10,
                        help='List this many largest individual gaps per detailed directory; '
                             '0 disables the detail section (default: 10)')
    parser.add_argument('--detail_dirs', type=int, default=3,
                        help='Show the largest-gap detail for this many leading rows (default: 3)')
    parser.add_argument('--tolerance', type=int, default=1,
                        help='Chord-scoring tolerance for directories whose name does not encode '
                             'it (default: 1)')
    parser.add_argument('--limit_max', type=int, default=17,
                        help='Tonal diamond limit_max for directories whose name does not encode '
                             'it (default: 17)')
    parser.add_argument('--copy_npy_to', type=str, default=None,
                        help='Copy the leading row per chorale (under --sort_by) to this '
                             'directory, with its .txt, and remove that chorale\'s previous copy '
                             'there. Ordering is not a quality verdict — check the report first.')
    # Kept for when selection is trustworthy again; unused for now.
    parser.add_argument('--render', action='store_true',
                        help='Run WreckingCrew.py for the leading row per chorale')
    parser.add_argument('--album', type=int, default=4,
                        help='WreckingCrew album number (default: 4)')
    parser.add_argument('--bass_sustain', type=int, default=15,
                        help='Bass sustain duration passed to WreckingCrew.py (default: 15)')
    parser.add_argument('--spread_render', type=int, default=7,
                        help='WreckingCrew spread argument (default: 7)')
    parser.add_argument('--copy_mp3_to', type=str, default=None,
                        help='Copy rendered MP3s to this directory (e.g. ~/Dropbox/Uploads)')
    parser.add_argument('--uploads_dir', type=str, default='Uploads',
                        help='Directory to search for MP3s (default: Uploads)')
    parser.add_argument('--short_repeats', action='store_true',
                        help='Pass --short_repeats to WreckingCrew.py')
    args = parser.parse_args()
    global GOOD_GAPSUM
    GOOD_GAPSUM = args.good_gapsum

    root = (args.numpy_dir_root if os.path.isabs(args.numpy_dir_root)
            else os.path.join(base_dir, args.numpy_dir_root))

    if not os.path.isdir(root):
        print(f'No such directory: {root}')
        return

    suffixes = [args.suffix] + ([args.alt_suffix] if args.alt_suffix else [])

    # Any subdirectory holding a matching file is reportable.  Directories whose
    # name does not encode tolerance/limit_max fall back to the CLI defaults so
    # ad-hoc result directories can be inspected too.
    # `root` itself is a candidate, not just its children: a collection directory
    # (Archive/straw-man/viterbi-tunings-8-22) holds the files directly, while a
    # grid-search root holds them one level down.  Both are worth reporting on.
    dirs = []
    for full in [root] + [os.path.join(root, n) for n in sorted(os.listdir(root))]:
        if not os.path.isdir(full):
            continue
        if any(find_tuning_files(full, v, s, {})
               for v in args.chorale_list for s in suffixes):
            dirs.append(full)

    if not dirs:
        print(f'No directories under {root} contain {args.chorale_list} files '
              f'with suffix {suffixes}')
        return

    tonal_diamond_cache = {}
    leaders = []   # (version, dir, params, suffix) — leading row per chorale

    for version in args.chorale_list:
        print(f'\n{"=" * 108}')
        order = (f'best: GapSum + Bend < {args.good_gapsum:g} first, then fewest high primes (within {HIGH_TIE:g}%: lowest GapSum + Bend), then lowest ChordAvg'
                 if args.sort_by == 'best' else f'{args.sort_by} (ordering only, not a ranking)')
        print(f'Chorale: {version}   sorted by {order}')
        print(f'{"=" * 108}')

        rows = []
        for d in dirs:
            params = parse_dir_params(d) or {
                'tolerance': args.tolerance, 'limit_max': args.limit_max,
                'ratio_factor': 0.0, 'stability_factor': 0.0,
                'max_delta': 33, 'snap_tolerance': 0,
            }
            for sfx in suffixes:
                for path, fparams in find_tuning_files(d, version, sfx, params):
                    lm, tol = fparams['limit_max'], fparams['tolerance']
                    if lm not in tonal_diamond_cache:
                        # [:-1] drops the 2/1 octave row, matching Straw_man_tuning_v2.
                        tonal_diamond_cache[lm] = atu.build_tonal_diamond(lm)[:-1]
                    try:
                        arr = np.load(path, allow_pickle=True)
                    except Exception as e:
                        print(f'  {os.path.basename(d)}: could not load '
                              f'{os.path.basename(path)} — {e}')
                        continue
                    sounding = atu.sounding_for_tuning(path, version, arr.shape)
                    mean_sc, max_sc, max_ch = score_array(arr, tonal_diamond_cache[lm], tol, sounding)
                    gaps = collect_gaps(arr, sounding)
                    g = summarize_gaps(gaps, args.max_cents_slide)
                    b = chord_bends(arr, tonal_diamond_cache[lm], tol, sounding)
                    rows.append({
                        'dir': d, 'suffix': sfx, 'path': path, 'params': fparams,
                        'mean_score': mean_sc, 'max_score': max_sc, 'max_chord': max_ch,
                        'high': high_share(arr, lm, tol, sounding),
                        'gaps': gaps, 'g': g,
                        'avg': b['avg'], 'mx': b['mx'], 'bent': b['bent'], 'bend': b['bend'],
                        'bent_chords': b['chords'], 'rough': g['total'] + b['bend'],
                    })

        if not rows:
            print(f'  No results found for {version}')
            continue

        rows.sort(key=SORT_KEYS[args.sort_by])
        if args.sort_by == 'best':
            settle_high_ties(rows)

        ms = int(args.max_cents_slide)
        print(f'  {"Directory":<30} {"sfx":<6} {"t":>2} {"ratio":>6} {"lm":>3} '
              f'{"ChordAvg":>8} {"ChordMax":>8} {"High%":>6} {"Bent":>4} {"Bend":>5} |'
              f' {"N":>4} {"GapSum":>7} {"Avg":>6} {"Med":>6} {"p90":>6} {"Max":>6} |'
              f' {">10":>4} {">20":>4} {">30":>4} {">=" + str(ms):>5}')
        print(f'  {"-" * 30} {"-" * 6} {"-" * 2} {"-" * 6} {"-" * 3} {"-" * 8} {"-" * 8} {"-" * 6} {"-" * 4} {"-" * 5} |'
              f' {"-" * 4} {"-" * 7} {"-" * 6} {"-" * 6} {"-" * 6} {"-" * 6} |'
              f' {"-" * 4} {"-" * 4} {"-" * 4} {"-" * 5}')
        for r in rows:
            g, p = r['g'], r['params']
            sfx_label = 'trans' if 'trans' in r['suffix'] else 'opt'
            print(f'  {os.path.basename(r["dir"])[:30]:<30} {sfx_label:<6} '
                  f'{p["tolerance"]:>2} {p["ratio_factor"]:>6.3f} {p["limit_max"]:>3} '
                  f'{r["avg"]:>8.1f} {r["mx"]:>8.0f} {r["high"]:>6.1f} {r["bent"]:>4} {r["bend"]:>5.1f} |'
                  f' {g["n"]:>4} {g["total"]:>7.0f} {g["mean"]:>6.1f} {g["median"]:>6.1f} '
                  f'{g["p90"]:>6.1f} {g["mx"]:>6.1f} |'
                  f' {g["over10"]:>4} {g["over20"]:>4} {g["over30"]:>4} {g["at_slide"]:>5}')

        if args.top_gaps > 0:
            for r in rows[:max(0, args.detail_dirs)]:
                worst = sorted(r['gaps'], reverse=True)[:args.top_gaps]
                label = f'{os.path.basename(r["dir"])} [{"trans" if "trans" in r["suffix"] else "opt"}]'
                if worst:
                    print(f'\n  Largest gaps — {label}')
                    print(f'    {"chord":>6} {"voice":>6} {"note":<5} {"prev":>8} {"curr":>8} {"gap":>7}')
                    for gap, chord_idx, voice, pc, prev_c, curr_c in worst:
                        print(f'    {chord_idx:>6} {voice:>6} {NOTE_NAMES[pc]:<5} '
                              f'{prev_c:>8.1f} {curr_c:>8.1f} {gap:>7.1f}')
                bent = sorted(r['bent_chords'], reverse=True)[:args.top_gaps]
                if bent:
                    print(f'\n  Most bent chords — {label}  (cents past tolerance {r["params"]["tolerance"]})')
                    print(f'    {"chord":>6} {"columns":>8} {"past":>7}')
                    for past, first, columns in bent:
                        print(f'    {first:>6} {columns:>8} {past:>7.1f}')

        leaders.append((version, rows[0]['dir'], rows[0]['params'], rows[0]['suffix'],
                        rows[0]['path']))

    print(f'\n{"=" * 108}')
    if args.sort_by == 'best':
        print(f'Leading row per chorale: GapSum + Bend < {args.good_gapsum:g} with the fewest high primes '
              f'(within {HIGH_TIE:g}% is a tie, settled by the lower GapSum + Bend), '
              f'or, where none is, the lowest GapSum + Bend.')
    else:
        print('Report only — no winner was chosen. Row order reflects --sort_by.')

    render_start_time = None
    if args.render:
        render_start_time = time.time()
        print('\nRendering leading rows with WreckingCrew.py...\n')
        for version, d, params, w_suffix, _path in leaders:
            print(f'  {version}  →  {os.path.basename(d)}  [{w_suffix}]')
            cmd = [
                sys.executable, os.path.join(base_dir, 'WreckingCrew.py'),
                '--chorale_name', version,
                f'--cent_file_partial={w_suffix}',
                '--no_show_volumes',
                '--album', str(args.album),
                '--tolerance', str(params['tolerance']),
                '--ratio_factor', str(params['ratio_factor']),
                '--stability_factor', str(params['stability_factor']),
                '--max_delta', str(params['max_delta']),
                '--limit_max', str(params['limit_max']),
                '--numpy_dir', d,
                '--spread', str(args.spread_render),
                '--max_cents_slide', str(args.max_cents_slide),
                '--bass_sustain', str(args.bass_sustain),
            ]
            if args.short_repeats:
                cmd.append('--short_repeats')
            subprocess.run(cmd, check=True)
        print('\nDone rendering.')

    if args.copy_mp3_to:
        uploads = (args.uploads_dir if os.path.isabs(args.uploads_dir)
                   else os.path.join(base_dir, args.uploads_dir))
        dest = os.path.expanduser(args.copy_mp3_to)
        os.makedirs(dest, exist_ok=True)
        print(f'\nCopying MP3s to {dest} ...\n')
        for version, d, params, _sfx, _path in leaders:
            bwv_num = version[-3:]   # '253' for bwv253, '424' for bwv424
            # b<NNN><letter>_<density>_t<tol>_d<mm_ss>_t<tempo>[_ap<n>]_lm<n>_r<ratio>.mp3
            # Renamed 9/24/26.  This also drops _sf/_md/_sp, which WreckingCrew stopped
            # emitting a while back — the old glob could not have matched a current file.
            # The middle is wildcarded because density, duration, tempo and the repeat
            # pattern are all decided during the render, not here; tolerance, limit and
            # ratio are what identify the leader we asked for.
            pattern = os.path.join(
                uploads,
                f'b{bwv_num}?_*_t{params["tolerance"]}_*'
                f'_lm{params["limit_max"]}_r{params["ratio_factor"]:.2f}.mp3'
            )
            matches = glob.glob(pattern)
            if render_start_time is not None:
                matches = [m for m in matches if os.path.getmtime(m) >= render_start_time]
            if not matches:
                print(f'  {version}: no MP3 found matching {os.path.basename(pattern)}')
            else:
                for src in matches:
                    shutil.copy2(src, dest)
                    print(f'  {version}  →  {os.path.basename(src)}')
        print('\nDone copying.')

    if args.copy_npy_to:
        dest = os.path.expanduser(args.copy_npy_to)
        os.makedirs(dest, exist_ok=True)
        print(f'\nCopying the leading row per chorale (by {args.sort_by}) to {dest} ...')
        print('  Ordering is not a quality verdict — confirm against the report above.\n')
        for version, d, params, w_suffix, _path in leaders:
            src = _path
            if not os.path.exists(src):
                print(f'  {version}: not found — {src}')
                continue
            dest_filename = (f'{version}_t{params["tolerance"]}'
                             f'_r{params["ratio_factor"]:.3f}_lm{params["limit_max"]}{w_suffix}')
            dest_path = os.path.join(dest, dest_filename)
            # The .txt sidecar goes with it (11 Nov 2026): it records `rests: honored`
            # or `held`, and without it chord_report and this report score the copy as
            # an old held-rests tuning.  Only the .npy used to be copied.
            src_txt = os.path.splitext(src)[0] + '.txt'
            dest_txt = os.path.splitext(dest_path)[0] + '.txt'
            # The leading row is often the destination itself: a tuning
            # promoted earlier that no grid cell has since beaten.  Copying a
            # file onto itself raises SameFileError, which used to stop the
            # loop at the first such chorale with nothing copied.
            if os.path.exists(dest_path) and os.path.samefile(src, dest_path):
                print(f'  {version}  =   {dest_filename}  (already the leader; unchanged)')
            else:
                shutil.copy2(src, dest_path)
                if os.path.exists(src_txt):
                    shutil.copy2(src_txt, dest_txt)
                print(f'  {version}  →  {dest_filename}  (from {os.path.basename(d)})'
                      + ('' if os.path.exists(src_txt) else '  [no .txt beside it to copy]'))
            # The chorale's earlier copies under other cell names go (11 Nov 2026):
            # left in place, WreckingCrew_v2's find_tuning took the first by name,
            # which could be the old one.  Same suffix only, so a -trans-sa-opt copy
            # is kept beside an -opt one; `bwv846_t*` never matches bwv846f_ files.
            # An exact pattern, not a glob: `_lm*-opt.npy` also matched lm17-trans-sa-opt.npy.
            same = re.compile(rf'{re.escape(version)}_t\d+_r[\d.]+_lm\d+{re.escape(w_suffix)}')
            stale = [os.path.join(dest, f) for f in os.listdir(dest) if same.fullmatch(f)]
            for old in sorted(stale):
                if os.path.samefile(old, dest_path):
                    continue
                os.remove(old)
                old_txt = os.path.splitext(old)[0] + '.txt'
                if os.path.exists(old_txt):
                    os.remove(old_txt)
                print(f'  {version}  ✗  {os.path.basename(old)}  (previous leader, removed with its .txt)')
        print('\nDone copying.')


if __name__ == '__main__':
    main()
