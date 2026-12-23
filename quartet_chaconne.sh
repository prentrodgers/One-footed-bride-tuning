#!/bin/bash
# A quartet chaconne of each chorale, bwv330 to bwv341 unless others are named: WreckingCrew_quartet.py
# on the chorale's first phrase, three more copies of it, and its last phrase.
#
#   bash quartet_chaconne.sh                         all twelve
#   bash quartet_chaconne.sh bwv336 bwv339           these two
#   bash quartet_chaconne.sh --tempo 108             all twelve; the options go to every run
#   bash quartet_chaconne.sh bwv336 --no_csound      try it: the notes and the command, no audio
#
# The chords come from rondo_plan.py, whose phrases end at the soprano's fermatas:
#   --include_slice and --chaconne_section   the first phrase
#   --chaconne_insert_after                  its last chord, so the copies follow it directly
#   --include_slice (the second)             the last phrase
# Always: --chaconne_repeats 3 --complexity_factor 0 1 2 3 4 5, and --mod_letter r (LETTER below), which
# keeps these files apart from the earlier q ones; a --mod_letter given here takes its place.
# Drawn anew for each chorale: --ap, one of HOLD_SETS in WreckingCrew_quartet.py; --chaconne_density,
# three different levels from 0 to 5, one for each copy; and --seed, so that the command printed
# makes the same piece again.  The tempo is left to the program (100 to 120) unless --tempo is given.
#
# The runs are one after another: each writes new_output.csd and Music/sflib/ball9.wav on its way.
# A chorale that fails is reported at the end and the rest go on.
cd "$(dirname "$0")"
PY=.venv/bin/python
LETTER=r            # the letter after the chorale number in the file names: b339r_...

chorales=()
while [ $# -gt 0 ] && [[ "$1" != -* ]]; do chorales+=("$1"); shift; done
[ ${#chorales[@]} -eq 0 ] && chorales=(bwv{330..341})

aps=($($PY -c 'import sys; sys.argv = sys.argv[:1]; import WreckingCrew_quartet as q; print(*sorted(q.HOLD_SETS))' 2>/dev/null))
[ ${#aps[@]} -eq 0 ] && { echo "could not read HOLD_SETS from WreckingCrew_quartet.py"; exit 1; }

done_lines=() failed=()
for chorale in "${chorales[@]}"; do
    # rondo_plan.py's phrase table: phrase number, START, END, ...  -> "START END" of the first and the last
    phrases=$($PY rondo_plan.py "$chorale" 2>/dev/null | awk '/^phrase/ {on = 1; next} /^suggestion/ {on = 0} on && $1 ~ /^[0-9]+$/ {print $2, $3}')
    if [ -z "$phrases" ]; then
        echo "== $chorale: no phrases from rondo_plan.py, skipped"; failed+=("$chorale"); continue
    fi
    read -r first_start first_end <<< "$(head -1 <<< "$phrases")"
    read -r last_start last_end <<< "$(tail -1 <<< "$phrases")"
    ap=${aps[RANDOM % ${#aps[@]}]}
    density=$(shuf -i 0-5 -n 3 | tr '\n' ' ')
    slices="--include_slice $first_start $first_end"
    [ "$last_start" -ge "$first_end" ] && slices="$slices --include_slice $last_start $last_end"      # a chorale of one phrase has no second
    cmd="python WreckingCrew_quartet.py --chorale $chorale --ap $ap --chaconne_section $first_start $first_end"
    cmd="$cmd --chaconne_insert_after $((first_end - 1)) --chaconne_repeats 3 --chaconne_density $density"
    cmd="$cmd--complexity_factor 0 1 2 3 4 5 $slices --mod_letter $LETTER --seed $RANDOM $*"
    echo; echo "== $cmd"
    if $PY ${cmd#python }; then done_lines+=("$cmd"); else echo "== $chorale failed"; failed+=("$chorale"); fi
done

echo; echo "== the commands that ran:"
printf '%s\n' "${done_lines[@]}"
[ ${#failed[@]} -gt 0 ] && echo "== failed: ${failed[*]}"
exit ${#failed[@]}
