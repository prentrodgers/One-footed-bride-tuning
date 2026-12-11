#!/usr/bin/env python
"""
add_csound_voice.py - add a set of samples to ball9.csd as a new voice, tuned to 12-TET.

What samples.pas and a hand tuning used to do for the sample section of ball9.csd:

  1. take the instrument's sample list from McGill.dat (--mcgill N: the uncommented lines of
     instrument N, with their loop flags), or every sound file of a folder (--dir);
  2. measure each sample's pitch, find the nearest 12-TET note and the offset from it in cents
     (+ = the sample is sharp), to the nearest cent;
  3. copy the files to samples/<folder>/;
  4. write the voice's tables at the end of ball9.csd's sample section and add it to f1 and f2:
         f<base>     GEN17 map, note number -> sample table (each sample plays its own note and
                     the notes below it down to the next sample, so samples are only slowed down)
         f<base+1>   the note each sample was recorded at, in ball9.csd's numbering (MIDI - 12)
         f<base+2>   its cents offset (ball9.csd: ibascps = cpsoct(ibasoct + icent/1200))
         f<base+3>   loop flag
         f<base+4..> GEN01, the sample files
  5. (--verify) render every sample's own note through ball9.csd at 12-TET and measure the result;
  6. (--write_cents) put the measured cents in McGill.dat too (a .bak copy is kept).

    .venv/bin/python add_csound_voice.py --mcgill 92 --name "double bass"            # measure only
    .venv/bin/python add_csound_voice.py --mcgill 92 --name "double bass" --apply --verify
    .venv/bin/python add_csound_voice.py --mcgill 6  --name harpsichord --apply --verify --write_cents
    .venv/bin/python add_csound_voice.py --mcgill 28 --name recorder    --apply --verify --write_cents
    .venv/bin/python add_csound_voice.py --dir ~/somewhere/CELESTA --name celesta --loop 0 --apply

Without --apply nothing is written: it prints the measurements and the tables it would add.
Afterwards it prints the lines for WreckingCrew_v2.py (VOICES, INSTRUMENTS) and for the
instrument dictionary in adaptive_tuning_util.py; those are added by hand.

The pitch: the fundamental is found by autocorrelation (which does not care how weak the
fundamental is against its harmonics, as in a harpsichord's bass), with the file name's note as
a guide to the octave when it has one; then the first harmonics are located in a zero-padded
spectrum and the fundamental is the amplitude-weighted median of peak/k.  A sample whose pitch
class disagrees with its file name is reported and (unless --trust_measured) stops the run.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

import numpy as np

REPO = os.path.dirname(os.path.abspath(__file__))
CSD = os.path.join(REPO, 'ball9.csd')
SAMPLES = os.path.join(REPO, 'samples')
MCGILL_DAT = os.path.expanduser('~/Dropbox/csound/McGill.dat')
SOUND_SUFFIXES = ('.aif', '.aiff', '.wav', '.flac')
RATE = 44100
SKIP_SEC = 0.12          # the attack
ANALYSIS_SEC = 1.5
HARMONICS = 6
NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
SEMI = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}


# --------------------------------------------------------------------------- pitch

def load_mono(path):
    r = subprocess.run(['sox', path, '-t', 'raw', '-e', 'floating-point', '-b', '32', '-r', str(RATE),
                        '-c', '1', '-'], capture_output=True)
    if r.returncode or not r.stdout:
        raise SystemExit(f'sox cannot read {path}: {r.stderr.decode(errors="replace").strip()}')
    return np.frombuffer(r.stdout, dtype=np.float32).astype(float)


def channels(path):
    return int(subprocess.run(['soxi', '-c', path], capture_output=True, text=True).stdout.strip() or 1)


def name_pitch_class(stem):
    """The pitch class a file name gives, or None: 'HARP8 4 F1', 'RCRD-BA C#5', 'DBLBASSF#1-f',
    '2C_m6' (McGill double bass: octave first)."""
    m = re.search(r'([A-G])(#|b)?(-?\d)(?:-[a-z]+)?$', stem) or re.match(r'\d([A-G])(#|b|_)', stem)
    if not m:
        return None
    return (SEMI[m.group(1)] + {'#': 1, 'b': -1}.get(m.group(2) or '', 0)) % 12


def coarse_f0(x, fmin=25.0, fmax=2500.0):
    """Autocorrelation fundamental (the first strong peak of the normalised autocorrelation)."""
    n = len(x)
    size = 1 << int(np.ceil(np.log2(2 * n)))
    spec = np.fft.rfft(x * np.hanning(n), size)
    ac = np.fft.irfft(np.abs(spec) ** 2)[:n // 2]
    ac /= ac[0] or 1.0
    lo, hi = int(RATE / fmax), min(int(RATE / fmin), len(ac) - 2)
    seg = ac[lo:hi]
    best = seg.max()
    # The shortest lag whose peak is nearly as high as the best: the true period, not a multiple.
    for i in range(1, len(seg) - 1):
        if seg[i] >= 0.9 * best and seg[i] >= seg[i - 1] and seg[i] >= seg[i + 1]:
            return RATE / (lo + i)
    return RATE / (lo + int(seg.argmax()))


def refine_f0(x, f0):
    """f0 from the first harmonics' spectral peaks: the amplitude-weighted median of peak_k / k."""
    n = len(x)
    size = 1 << int(np.ceil(np.log2(8 * n)))
    mag = np.abs(np.fft.rfft(x * np.hanning(n), size))
    hz = RATE / size
    est, wt = [], []
    for k in range(1, HARMONICS + 1):
        if k * f0 * 1.03 > RATE / 2:
            break
        a, b = int(k * f0 * 0.97 / hz), int(k * f0 * 1.03 / hz) + 1
        i = a + int(mag[a:b].argmax())
        if 0 < i < len(mag) - 1:
            y1, y2, y3 = np.log(mag[i - 1:i + 2] + 1e-12)
            d = y1 - 2 * y2 + y3
            i = i + (0.5 * (y1 - y3) / d if d else 0.0)
        est.append(i * hz / k)
        wt.append(mag[int(round(i))])
    order = np.argsort(est)
    est, wt = np.array(est)[order], np.array(wt)[order]
    return float(est[np.searchsorted(np.cumsum(wt), wt.sum() / 2)])


def measure(path, shift=0):
    """(Hz, MIDI note, cents sharp of it, the file name's pitch class) for one sample.
    shift: octaves to move the autocorrelation's answer before refining (fix_octaves)."""
    x = load_mono(path)
    a = int(SKIP_SEC * RATE)
    seg = x[a:a + int(ANALYSIS_SEC * RATE)] if len(x) > a + 4096 else x
    f0 = coarse_f0(seg) * 2.0 ** shift
    pc = name_pitch_class(os.path.splitext(os.path.basename(path))[0])
    if pc is not None:
        # The file name settles octave errors: try the octave above and below as well.
        def off(f):
            m = 69 + 12 * np.log2(f / 440)
            return abs((m - pc + 6) % 12 - 6)
        f0 = min((f0, f0 * 2, f0 / 2, f0 * 3, f0 / 3), key=lambda f: (off(f) > 0.6, abs(np.log2(f / f0))))
    f = refine_f0(seg, f0)
    exact = 69 + 12 * np.log2(f / 440)
    midi = int(round(exact))
    return f, midi, 100 * (exact - midi), pc


def fix_octaves(found, hints):
    """Octave errors: a strong second harmonic can make a sample measure an octave high.  hints are
    each sample's note by McGill.dat or its file name, in whatever octave numbering that source
    uses; the numbering is the same down the list, so measured - hint is the same for every sample
    but a multiple of 12, and the odd ones out are moved by octaves and measured again."""
    diffs = [m[1] - h for (_p, m), h in zip(found, hints) if h is not None]
    if not diffs:
        return found, 0
    usual = int(np.median(diffs))
    out, fixed = [], 0
    for (path, m), h in zip(found, hints):
        octs = round((m[1] - h - usual) / 12) if h is not None else 0
        if octs:
            m, fixed = measure(path, -octs), fixed + 1
        out.append((path, m))
    return out, fixed


# --------------------------------------------------------------------------- the sample list

def from_mcgill(number, dat):
    """[(path, loop)] of instrument `number`: its uncommented lines in McGill.dat, in file order."""
    root = os.path.dirname(dat)
    out = []
    with open(dat, encoding='latin-1') as f:
        for line in f:
            m = re.match(r'\s*(\d+)\s+(\d+)\s+(-?\d+)\s+(\d+)\s+(-?\d+)\s+([+-]?\d+)\s+(\S.*?)\s*$', line)
            if m and int(m.group(1)) == number:
                out.append((os.path.normpath(os.path.join(root, m.group(7))), int(m.group(4)), int(m.group(3))))
    if not out:
        raise SystemExit(f'McGill.dat has no uncommented lines for instrument {number}')
    return out


def from_dir(folder, pattern, loop):
    folder = os.path.expanduser(folder)
    names = sorted(n for n in os.listdir(folder) if n.lower().endswith(SOUND_SUFFIXES)
                   and re.search(pattern, n))
    return [(os.path.join(folder, n), loop, None) for n in names]


# --------------------------------------------------------------------------- ball9.csd

def read_index(lines):
    """(line number of f1, of f2, f1's values, f2's values, the highest f table in the score)."""
    i1 = next(i for i, s in enumerate(lines) if re.match(r'f1 0 \d+ -2 ', s))
    i2 = next(i for i, s in enumerate(lines) if re.match(r'f2 0 \d+ -2 ', s))
    v1 = lines[i1].split()[4:]      # with the leading 0, so len(v1) is the next voice's number
    v2 = lines[i2].split()[4:]
    top = max(int(m.group(1)) for s in lines[:i1] for m in [re.match(r'f(\d+) ', s)] if m)
    return i1, i2, v1, v2, top


def voice_block(base, rows, folder):
    """The f table lines for one voice.  rows: (file name, ball9 note, cents, loop), lowest first."""
    first = base + 4
    pairs = [str(first)]
    for k in range(1, len(rows)):
        pairs += [str(rows[k - 1][1] + 1), str(first + k)]        # from the note above the sample below
    out = [f'f{base} 0 128 -17 0 ' + ' '.join(pairs) + ' ',
           f'f{base + 1} 0 64 -2 0 ' + ' '.join(f'{r[1]:3d}' for r in rows) + ' ',
           f'f{base + 2} 0 64 -2 0 ' + ' '.join(f'{("0" if r[2] == 0 else f"{r[2]:+d}"):<3}' for r in rows) + ' ',
           f'f{base + 3} 0 64 -2 0 ' + ' '.join(str(r[3]) for r in rows) + ' ']
    out += [f'f{first + k} 0 0 1 "samples/{folder}/{r[0]}" 0 0 0' for k, r in enumerate(rows)]
    return out


def apply_to_csd(rows, folder, stereo, name):
    with open(CSD) as f:
        lines = f.read().split('\n')
    if any(f'"samples/{folder}/' in s or f'"./samples/{folder}/' in s for s in lines):
        raise SystemExit(f'ball9.csd already has samples/{folder}: nothing added')
    i1, i2, v1, v2, top = read_index(lines)
    if len(v1) != len(v2):
        raise SystemExit(f'ball9.csd: f1 lists {len(v1) - 1} voices and f2 {len(v2) - 1}')
    if lines[i1].split()[4] != '0':
        raise SystemExit('ball9.csd: f1 does not start with the 0 for voice 0')
    if len(rows) > 63 or len(v1) >= 64:
        raise SystemExit('too many samples (63) or voices (63) for the size-64 tables')
    base, voice = top + 1, len(v1)                      # v1[0] is the leading 0
    block = [f'; voice {voice}: {name}, samples/{folder} (add_csound_voice.py)'] + voice_block(base, rows, folder)
    lines[i1] = lines[i1].rstrip() + f' {base}'
    lines[i2] = lines[i2].rstrip() + f' {2 if stereo else 1}'
    at = i1 - 1 if lines[i1 - 1].lstrip().startswith(';') else i1      # above f1's ruler comment
    lines[at:at] = block
    shutil.copy2(CSD, CSD + '.bak')
    with open(CSD, 'w') as f:
        f.write('\n'.join(lines))
    return voice, base


def verify(voice, rows, loop_all):
    """Play each sample's own note at 12-TET through ball9.csd; return the cents each is off."""
    with open(CSD) as f:
        keep = [s for s in f if not s.startswith(('f0', '</CsScore', '</CsoundS', 'i', 't'))]
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for k, (_n, note, _c, _l) in enumerate(rows):
            wav = os.path.join(tmp, f'v{k}.wav')
            text = ''.join(keep).replace('-o Music/sflib/ball9.wav', f'-o {wav}')
            octave, cents = divmod(note * 100, 1200)
            text += f't0 60\ni 1 0 1.2 70 {cents} {octave} {voice} 8 5 0 0 5 0 0 5\n</CsScore>\n</CsoundSynthesizer>\n'
            csd = os.path.join(tmp, 'v.csd')
            with open(csd, 'w') as f:
                f.write(text)
            r = subprocess.run(['csound', csd, '-d', '-m0'], cwd=REPO, capture_output=True, text=True)
            if r.returncode or not os.path.exists(wav):
                raise SystemExit('csound failed in --verify:\n' + r.stderr[-1500:])
            x = load_mono(wav)
            seg = x[int(SKIP_SEC * RATE):int(1.0 * RATE)]
            want = 440 * 2 ** ((note + 12 - 69) / 12)
            got = refine_f0(seg, want)
            out.append(1200 * np.log2(got / want))
    return out


# --------------------------------------------------------------------------- McGill.dat

def write_cents(dat, number, cents_by_file):
    with open(dat, 'rb') as f:
        raw = f.read()
    eol = '\r\n' if b'\r\n' in raw else '\n'
    out, changed = [], 0
    for line in raw.decode('latin-1').split(eol):
        m = re.match(r'(\s*(\d+)\s+\d+\s+-?\d+\s+\d+\s+-?\d+\s+)([+-]?\d+)(\s+)(\S.*?)\s*$', line)
        if m and int(m.group(2)) == number and os.path.basename(m.group(5)) in cents_by_file:
            c = cents_by_file[os.path.basename(m.group(5))]
            new = '0' if c == 0 else f'{c:+d}'
            line = f'{m.group(1)}{new:<3} {m.group(5)}'
            changed += 1
        out.append(line)
    shutil.copy2(dat, dat + '.bak')
    with open(dat, 'wb') as f:
        f.write(eol.join(out).encode('latin-1'))
    return changed


# --------------------------------------------------------------------------- main

def note_name(midi):
    return f'{NAMES[midi % 12]}{midi // 12 - 1}'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument('--mcgill', type=int, metavar='N', help="McGill.dat instrument number: its uncommented lines")
    src.add_argument('--dir', help='a folder of samples (every sound file, or those matching --match)')
    ap.add_argument('--match', default='.', help='with --dir: only file names matching this regular expression')
    ap.add_argument('--loop', type=int, choices=(0, 1), default=None,
                    help='loop flag for every sample (default: McGill.dat\'s, or 0 with --dir)')
    ap.add_argument('--name', required=True, help='what to call the voice ("double bass")')
    ap.add_argument('--folder', default=None, help='folder under samples/ (default: the source folder\'s name)')
    ap.add_argument('--mcgill_dat', default=MCGILL_DAT)
    ap.add_argument('--trust_measured', action='store_true',
                    help='keep a sample whose measured pitch class is not its file name\'s')
    ap.add_argument('--apply', action='store_true', help='copy the samples and write ball9.csd (ball9.csd.bak kept)')
    ap.add_argument('--verify', action='store_true', help='after --apply: play each sample through Csound and measure it')
    ap.add_argument('--write_cents', action='store_true', help='with --mcgill: write the cents to McGill.dat (.bak kept)')
    args = ap.parse_args(argv)

    files = from_mcgill(args.mcgill, args.mcgill_dat) if args.mcgill else from_dir(args.dir, args.match, 0)
    missing = [f[0] for f in files if not os.path.exists(f[0])]
    if missing:
        raise SystemExit(f'{len(missing)} of {len(files)} sample files are not on this machine, e.g.\n  {missing[0]}')
    folder = args.folder or os.path.basename(os.path.dirname(files[0][0]))

    rows, bad = [], 0
    print(f'{"sample":28s} {"Hz":>9s}  note  MIDI  ball9  cents  loop')
    found = [(f[0], measure(f[0])) for f in files]
    found, fixed = fix_octaves([(p, m) for p, m in found], [f[2] for f in files])
    if fixed:
        print(f'({fixed} measured an octave out against the rest of the list, and corrected)')
    for (path, (hz, midi, cents, pc)), f in zip(found, files):
        loop = args.loop if args.loop is not None else f[1]
        flag = ''
        if pc is not None and pc != midi % 12:
            flag, bad = f'   <-- the file name says {NAMES[pc]}', bad + 1
        print(f'{os.path.basename(path):28s} {hz:9.2f}  {note_name(midi):4s}  {midi:4d}  {midi - 12:5d}  {cents:+5.1f}  {loop:4d}{flag}')
        rows.append((os.path.basename(path), midi - 12, int(round(cents)), loop, path))
    if bad and not args.trust_measured:
        raise SystemExit(f'{bad} samples do not measure as their file names say: check them, or --trust_measured')
    rows.sort(key=lambda r: r[1])
    dup = [r[0] for a, r in zip(rows, rows[1:]) if a[1] == r[1]]
    if dup:
        raise SystemExit(f'two samples at the same note: {", ".join(dup)}; leave one out (--match, or comment it in McGill.dat)')
    stereo = max(channels(r[4]) for r in rows) > 1
    cents = [r[2] for r in rows]
    print(f'{len(rows)} samples, {"stereo" if stereo else "mono"}, {note_name(rows[0][1] + 12)} to {note_name(rows[-1][1] + 12)} '
          f'(MIDI {rows[0][1] + 12}-{rows[-1][1] + 12}), offsets {min(cents):+d} to {max(cents):+d} cents')

    if not args.apply:
        print('\nnot applied (--apply). The tables would be:')
        for s in voice_block(0, [r[:4] for r in rows], folder)[:4]:
            print('  ' + s.replace('f0 ', 'f<base> ', 1)[:150])
        return 0

    dest = os.path.join(SAMPLES, folder)
    os.makedirs(dest, exist_ok=True)
    for r in rows:
        if not os.path.exists(os.path.join(dest, r[0])):
            shutil.copy2(r[4], os.path.join(dest, r[0]))
    voice, base = apply_to_csd([r[:4] for r in rows], folder, stereo, args.name)
    print(f'\nball9.csd: voice {voice}, tables f{base}-f{base + 3}, samples f{base + 4}-f{base + 3 + len(rows)} '
          f'in samples/{folder} (ball9.csd.bak is the file as it was)')

    if args.verify:
        off = verify(voice, [r[:4] for r in rows], args.loop)
        for r, c in zip(rows, off):
            print(f'  {note_name(r[1] + 12):4s} plays {c:+5.1f} cents from 12-TET')
        print(f'verify: average {np.mean(off):+.1f}, worst {max(off, key=abs):+.1f} cents')

    if args.write_cents and args.mcgill:
        n = write_cents(args.mcgill_dat, args.mcgill, {r[0]: r[2] for r in rows})
        print(f'McGill.dat: cents written on {n} lines of instrument {args.mcgill} (McGill.dat.bak kept)')

    key = re.sub(r'[^a-z]', '', args.name.lower())[:4]
    lo, hi = rows[0][1], rows[-1][1]
    print('\nTo finish, add by hand:')
    print(f"  WreckingCrew_v2.py VOICES:       {voice}: ('{args.name}', {lo}, {hi}),")
    print(f"  WreckingCrew_v2.py INSTRUMENTS:  '{args.name}': ({voice}, 5, 0, None),   # 0 instead of 5 if the samples decay by themselves")
    print(f'  adaptive_tuning_util.py:         "{key}1": {{"full_name": "{args.name}1", "start": 0, "csound_voice": {voice},'
          f'"time_tracker_number": 0,  "volume_factor": 0, "min_oct": {lo // 12}, "max_oct": {hi // 12 + 1}}},')
    return 0


if __name__ == '__main__':
    sys.exit(main())
