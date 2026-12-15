#!/usr/bin/env bash
# make_score_videos.sh — a scrolling-score video per chorale (score_video.py).
#
#     ./make_score_videos.sh bwv261
#     ./make_score_videos.sh bwv{427..438}
#     DRY_RUN=1 ./make_score_videos.sh bwv{427..438}
#     SUFFIX=_slow ./make_score_videos.sh bwv434      -> score_bwv434_slow.mp4
#     MP3=b434a_df0_t3_..._t022_ap4_lm19_r1.25.mp3 SUFFIX=_slow ./make_score_videos.sh bwv434
#
# SUFFIX keeps a second version of a chorale beside the first -- a slower
# rendering, say -- instead of overwriting it.  MP3 pins one rendering by
# name when the newest is not the one you mean; it takes a basename in
# Uploads, a repo-relative path (Uploads/b434a_....mp3) or a full path on the
# PVC, and suits a single chorale at a time.  TUNINGS picks the directory of
# tunings (default Archive/placed/best-tunings).  TEMPO gives the tempo when
# the mp3's name does not; TOLERANCE and LIMIT_MAX go to chord_report.py for
# a tuning whose path encodes none, such as a spring tuning:
#   TUNINGS=Archive/spring/d19h64 MP3=Uploads/b342s_d01_18_t060.mp3 TOLERANCE=3 ./make_score_videos.sh bwv342
#
# For each chorale it finds the newest --short_repeats rendering on the PVC
# (Uploads/b<NNN>a_*.mp3, NNN the BWV number),
# reads the tempo out of its filename (..._t034_ap4_lm19_r1.25.mp3 -> 34), writes the chord
# report for the tuning in best-tunings, renders the video, and copies it back
# to the PVC as score_<chorale>.mp4.
#
# It runs HERE, not in the pod: LilyPond is installed on fs2 only.  The mp3 is
# fetched to WORK if it is not already local.  fs2's ffmpeg has no libx264, so
# score_video.py encodes AV1, which Fedora's VLC plays and its H.264 does not.
#
# The "a" renderings are the plain chorale — no rhythmic alteration — which is
# what the scrolling score shows.  Re-render one with WreckingCrew's
# --short_repeats if it predates the tuning you want to see.
set -uo pipefail
cd "$(dirname "$0")"

POD=${POD:-one-footed-bride-pod}
REPO=/home/prent/Repos/One-footed-bride-tuning
# Was Archive/straw-man/best-tunings until the placed tunings (11/22/26).
TUNINGS=${TUNINGS:-Archive/placed/best-tunings}
WORK=${WORK:-score_videos}
DRY_RUN=${DRY_RUN:-0}
SUFFIX=${SUFFIX:-}
MP3=${MP3:-}
# The repo's venv has numpy and music21; the system python may not.
PY=python; [ -x .venv/bin/python ] && PY=.venv/bin/python
[ $# -gt 0 ] || { sed -n '2,12p' "$0"; exit 2; }
mkdir -p "$WORK"

run() { if [ "$DRY_RUN" = 1 ]; then echo "+ $*"; else "$@"; fi; }
fail=0

for chorale in "$@"; do
    case "$chorale" in bwv*) ;; *) echo "chorale names need the bwv prefix: $chorale" >&2; fail=1; continue;; esac
    # The track is named after the BWV number: WreckingCrew.py uses its last three
    # characters (b433a), WreckingCrew_v2.py all of it (b244.10a, b1048a).
    track=${chorale#bwv}

    if [ -n "$MP3" ]; then
        case "$MP3" in /*) mp3=$MP3;; */*) mp3=$REPO/$MP3;; *) mp3=$REPO/Uploads/$MP3;; esac
        ssh -n "$POD" "test -f '$mp3'" 2>/dev/null || { echo "$chorale: no $mp3 on the PVC" >&2; fail=1; continue; }
    else
        mp3=$(ssh -n "$POD" "ls -t $REPO/Uploads/b${track}a_*.mp3 2>/dev/null | head -1" 2>/dev/null)
    fi
    if [ -z "$mp3" ]; then
        echo "$chorale: no Uploads/b${track}a_*.mp3 on the PVC — render one with --short_repeats first" >&2
        fail=1; continue
    fi
    base=$(basename "$mp3")
    # b424a_df0_t3_d04_08_t092_ap4_lm19_r1.25.mp3 -> 92.  Tempo stopped being the last
    # token when the name was reordered (9/24/26), and a bare _t<n> is ambiguous — _t3 is
    # the TOLERANCE — so anchor on the tail: optional _ap<n>, then _lm<n>_r<ratio>.
    tempo=$(sed -n 's/.*_t\([0-9]\{3\}\)_\(ap[0-9]\{1,\}_\)\{0,1\}lm[0-9]\{1,\}_r[0-9.]\{1,\}\.mp3$/\1/p' <<<"$base")
    # A spring tuning's rendering has no such tail (b342s_d01_18_t060.mp3): take the last
    # three-digit _t<nnn>, which a one- or two-digit tolerance cannot be.  TEMPO overrides both.
    [ -n "$tempo" ] || tempo=$(grep -o '_t[0-9]\{3\}\(_\|\.mp3$\)' <<<"$base" | tail -1 | sed 's/^_t\([0-9]*\).*/\1/')
    tempo=${TEMPO:-$tempo}
    tempo=$((10#${tempo:-0}))
    if [ "$tempo" -le 0 ]; then
        echo "$chorale: no tempo in $base" >&2; fail=1; continue
    fi

    # bwv342_t3_r1.375_lm17-opt.npy in a best-tunings directory, bwv342-opt.npy in a cell's or spring's.
    tuning=$(ls "$TUNINGS/${chorale}_"*-opt.npy "$TUNINGS/${chorale}-opt.npy" 2>/dev/null | head -1)
    if [ -z "$tuning" ]; then
        echo "$chorale: no tuning in $TUNINGS" >&2; fail=1; continue
    fi

    [ -f "$WORK/$base" ] || run scp -q "$POD:$mp3" "$WORK/$base"
    report=$WORK/chord_report_${chorale}.txt
    # Only read by chord_report when the tuning's path encodes none (a spring tuning's does not).
    report_args=()
    [ -z "${TOLERANCE:-}" ] || report_args+=(--tolerance "$TOLERANCE")
    [ -z "${LIMIT_MAX:-}" ] || report_args+=(--limit_max "$LIMIT_MAX")
    echo "== $chorale  tempo $tempo  $(basename "$tuning")"
    if [ "$DRY_RUN" = 1 ]; then
        echo "+ $PY chord_report.py --input_numpy_file $tuning ${report_args[*]} > $report"
    else
        # chord_report warns on stdout if the tuning does not play the score;
        # surface that rather than burying it in the report file.
        $PY chord_report.py --input_numpy_file "$tuning" "${report_args[@]}" > "$report" 2>"$report.err" \
            || { tail -3 "$report.err" >&2; echo "$chorale: chord_report failed" >&2; fail=1; continue; }
        grep -m1 '^WARNING' "$report" && { echo "$chorale: stale tuning — skipping" >&2; fail=1; continue; }
    fi

    out=score_${chorale}${SUFFIX}.mp4
    run $PY score_video.py --chorale "$chorale" --tempo "$tempo" \
        --mp3 "$WORK/$base" --report "$report" --out "$out" --work "$WORK/${chorale}_work" \
        || { echo "$chorale: score_video.py failed" >&2; fail=1; continue; }
    run scp -q "$out" "$POD:$REPO/$out"
    [ "$DRY_RUN" = 1 ] || echo "   wrote $out ($(du -h "$out" | cut -f1)) and copied it to the PVC"
done

exit $fail
