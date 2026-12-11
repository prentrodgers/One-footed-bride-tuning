#!/usr/bin/env python
"""
transpose_part.py - write a copy of a MusicXML (.mxl) score with one part moved to sounding pitch.

WreckingCrew_v2.py and the tuners read the notes as written and ignore a part's <transpose>, and the
MuseScore files of Brandenburg 2 label the F trumpet "in B flat" anyway.  This moves every note of
one part by an interval, takes the <transpose> and any octave clef out, and changes the key
signature to match, so the file itself is at sounding pitch.

    .venv/bin/python transpose_part.py IN.mxl OUT.mxl --part 1 --interval P4 --fifths -1
    .venv/bin/python transpose_part.py IN.mxl OUT.mxl --part 1 --interval P-5 --fifths -1

--part: the part's number from 1, in score order.  --interval: music21's names (P4 up a fourth,
P-5 down a fifth).  --fifths: what to add to the part's key signature (C to F is -1).
"""
import argparse
import xml.etree.ElementTree as ET
import zipfile

import music21 as m21


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('src')
    ap.add_argument('dst')
    ap.add_argument('--part', type=int, default=1)
    ap.add_argument('--interval', required=True)
    ap.add_argument('--fifths', type=int, default=0)
    args = ap.parse_args()

    z = zipfile.ZipFile(args.src)
    name = [n for n in z.namelist() if not n.startswith('META-INF') and n.endswith(('.xml', '.musicxml'))][0]
    root = ET.fromstring(z.read(name))
    part = root.findall('part')[args.part - 1]
    iv = m21.interval.Interval(args.interval)
    n = 0
    for p in part.iter('pitch'):
        alter = p.find('alter')
        old = m21.pitch.Pitch(step=p.find('step').text, octave=int(p.find('octave').text))
        if alter is not None and float(alter.text):
            old.accidental = m21.pitch.Accidental(float(alter.text))
        new = iv.transposePitch(old)
        p.find('step').text, p.find('octave').text = new.step, str(new.octave)
        a = int(new.alter)
        if a:
            if alter is None:
                alter = ET.Element('alter')
                p.insert(1, alter)
            alter.text = str(a)
        elif alter is not None:
            p.remove(alter)
        n += 1
    for attr in part.iter('attributes'):
        for t in attr.findall('transpose'):
            attr.remove(t)
        for k in attr.iter('fifths'):
            k.text = str(int(k.text) + args.fifths)
        for c in attr.iter('clef'):
            for o in c.findall('clef-octave-change'):
                c.remove(o)
    for note in part.iter('note'):          # the printed accidentals are stale now: readers work them out
        for acc in note.findall('accidental'):
            note.remove(acc)
    out = zipfile.ZipFile(args.dst, 'w', zipfile.ZIP_DEFLATED)
    out.writestr('META-INF/container.xml', z.read('META-INF/container.xml'))
    out.writestr(name, ET.tostring(root, encoding='utf-8', xml_declaration=True))
    out.close()
    print(f'{n} notes of part {args.part} moved {args.interval} -> {args.dst}')


if __name__ == '__main__':
    main()
