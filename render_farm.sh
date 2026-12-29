#!/usr/bin/env bash
# render_farm.sh — one stage render, split across every Battlemage GPU in the
# cluster: two B70s on fs5, a B580 each on fs2, fs3, fs6 and fs9, and with B50=1
# the B50 on fs12.
#
# It works because blender_stage.py's animation is procedural, not keyframed:
# frame N is at t = N/FPS whoever renders it, so the slices need no merge step.
# Every pod mounts dropbox-pvc, so all five write frame_%06d.png into the SAME
# directory on CephFS and the repo they run is the one copy on the PVC.
#
# The rates below are full-run averages from the 8451-frame bwv256 render of
# 9/3/26, not spot probes: each node carries a resident OpenVINO model server
# (granite on fs6/fs9, qwen3-14b on fs3) and the two B70s share fs5 with
# ComfyUI, so a GPU's useful rate here is what it does alongside its
# neighbours. fs3 probes at 1.81 on its own and delivers 2.13 in company,
# which is why its slice is the smallest.
#
# They still land within 30% of each other across three very different cards,
# which says this render is paced by the per-frame Python (mallet slots, tine
# bends, sway, mesh edits) rather than by the GPU. Adding NODES helps; buying
# a better card would not.
#
#   ./render_farm.sh --npy Uploads/x.npy --tempo 104 --duration 281.7 --out frames
#   ./render_farm.sh ... --engine cycles          # anything else --x goes to blender_stage.py
#   ./render_farm.sh ... --dry-run                # the slices, no pods
#   ./render_farm.sh --status                     # the pods
#   ./render_farm.sh --progress                   # per-slice frames done, rate, eta
#   ./render_farm.sh --stop                       # delete the pods, fleet back to balanced
#   ./render_farm.sh --only b70a ...              # relaunch one slice (same args as the launch)
#   ./render_farm.sh --help
#
# Environment:
#   PER_CARD=2      two Blender processes per card instead of one (see below).
#                   Per host: "2 fs5=1 fs6=1" is two everywhere but one on fs5 and
#                   fs6 (a bare number is the default, host=N overrides it)
#   ARC_MAX=2000    cap the Arc cards' clock (MHz) on the hosts rendering, for
#                   the render; per host like PER_CARD ("fs5=2000 fs6=2000" caps
#                   only those). Unset = no cap. Put back to each card's own
#                   maximum when the farm finishes and by --stop (see Power below)
#   IGPU=1          add the Core Ultra iGPUs (IGPU_RATE_EEVEE / IGPU_RATE_CYC)
#   B50=1           add the B50 on fs12, the desktop (B50_RATE_EEVEE / B50_RATE_CYC)
#   POWER=0         leave the tuned profiles alone
#   CAP_W=40        Intel nodes on capped-gpu (turbo on, CPU package held at 40 W)
#                   instead of powersave-gpu; the Ryzens stay on powersave-gpu.
#                   Default 0 = powersave-gpu everywhere, until a render's wall
#                   power has been measured (see the Power block below)
#   LLM_DEPLOY=none leave the LLM servers (on fs5's B70s and the B580s on fs2 and fs3) running
#                   (by default both are scaled to 0 for the render and back when the
#                   farm finishes); or a list of namespace/deployment to scale instead
#   STAGGER=45      seconds between pod launches
#   SHARE=1         every process gets the WHOLE frame range and they share it out in blocks of
#                   SHARE_BLOCK frames (30), each taking the next block nobody has (concert_stage.py
#                   --claim-block): a slow card simply does fewer, nobody waits on a slow slice, and
#                   frames already on disk are skipped. Needs SCRIPT=concert_stage.py. For a scene whose
#                   cost per card differs from the rate table (the b858r recital with strand hair, 14 Nov
#                   2026: fixed slices 8.3 h, shared about 4.5). If a process dies, its block is left
#                   unfinished: launch the same command again, and only the missing frames are rendered.
#                   The default for a recital (a .recital.json beside the .npy) with SCRIPT=concert_stage.py;
#                   SHARE=0 turns it off there.
#   PVC_CHECK=0     launch even if the .npy, its .mp3 or the BLEND here differ
#                   from the PVC copy the pods read (by default nothing launches)
#   IMAGE=...       another image tag
#   SCRIPT=concert_stage.py BLEND=Concert_Stage.blend
#                   render the Concert Stage (a saved .blend, animated by
#                   concert_stage.py) instead of blender_stage.py's procedural
#                   stage. Same flags, same frame_%06d.png output, same mux:
#     SCRIPT=concert_stage.py BLEND=Concert_Stage.blend ./render_farm.sh --npy ... --tempo ... --duration ... --out ...
#                   Mux it with ./concert_mux.sh, which delays the audio when the piece
#                   has a title card (8 s of title before the music and 8 s after).
#                   A missing title card is made on one-footed-bride-pod first
#                   (concert_title.py); --title none renders without one.
#
# The rate table below was measured on blender_stage.py; the Concert Stage
# paces differently (26 shadowed spot lights, 1200 puppet pieces posed per
# frame in ~70 ms), so treat slice sizes as a first guess until re-measured.
#
# The fleet rests on tuned's balanced profile; a launch switches it to
# powersave-gpu (./power-save-all.sh) and a detached waiter switches it back
# once every pod has finished (--stop does too). POWER=0 skips both.
#
# PER_CARD. A Blender process renders a frame in two strictly serial phases:
# the per-frame Python (mallet slots, tine bends, sway, mesh edits — one CPU
# thread) and then the GPU render. The card idles through the first, the CPU
# through the second; on Grafana it shows as CPU and GPU taking turns.
# PER_CARD=2 launches two pods on each card, each with half the card's slice,
# so one's Python phase overlaps the other's render and the card stays busy.
# Cycles takes concurrent contexts on one card without complaint. The cost
# is memory — a Blender process is 1-2 GB plus its VRAM — so fs5, which
# holds two B70s beside ComfyUI, is the node to watch. Not yet measured
# (added 20 Sep 2026): the rate table is per single process, so a card's
# slice is the same size either way and the two pods split it; expect them
# to finish early, then re-measure the rates with two per card and update the
# table. Pods are named <label>-1, <label>-2; --only takes either one of
# those or the bare label for both, and needs the same PER_CARD as the launch
# so the frame ranges come out identical.
#
# Pods are started one at a time, STAGGER seconds apart. "Mounting" the
# CephFS volume takes ~60-90s per pod, and five at once put every one of them
# past the kubelet's CreateContainer deadline: all five died with "context
# deadline exceeded" while a single pod was fine.
#
# What that time actually is (found 6 Sep 2026, when eight pods plus an MDS
# failover left four of them stuck for good): CRI-O relabels every file
# under a mounted volume for SELinux (lsetxattr, one MDS round trip each)
# before the container starts, and the PVC root holds the whole Dropbox —
# 763k objects. So the pod mounts only the two subtrees it needs, the repo
# and the SYCL kernel cache, and the walk covers ~25k files instead.
#
# Needs: kubectl context on this cluster, and the repo present on the PVC.
# Anything else on the command line that starts with -- is passed straight
# through to blender_stage.py, so a Cycles render is just
#   ./render_farm.sh ... --engine cycles
# IMAGE can be overridden from the environment to try another tag. 0.10 is
# the first image with the Level Zero stack Cycles needs; on 0.9 (Vulkan
# EEVEE only) blender_stage.py says so and stops.
set -euo pipefail

NS=default
IMAGE=${IMAGE:-quay.io/prentrodgers/python-music:0.11}
PULL_SECRET=regcred
REPO=/home/prent/Repos/One-footed-bride-tuning
SCRIPT=${SCRIPT:-blender_stage.py}   # the per-frame animation script
BLEND=${BLEND:-}                     # a .blend to open first (empty: blender_stage.py builds its own stage)
FPS=30
RES_X=1280
RES_Y=720

# label   node  device-select  card-ordinal  s/frame-eevee  s/frame-cycles
#
# The Cycles column is used when --engine cycles is passed through. Its
# spread is not EEVEE's: EEVEE is paced by the per-frame Python and the
# cards land within 30%, while Cycles is paced by the card and the B580s
# fall 40% behind the B70s. Full-run averages from the 8451-frame bwv256
# --look studio render of 4 Sep 2026 (1280x720, 64 samples + OpenImageDenoise),
# replacing the ~30-frame probes of 3 Sep, which carried each pod's JIT.
#
# The two B70s share a PCI id, so MESA_VK_DEVICE_SELECT cannot tell them
# apart, and Cycles would happily take both. Each pod therefore keeps ONE
# render node and bind-mounts /dev/null over every other one, inside its own
# container. The node to keep is found by PCI device id at pod start, not
# named here: an earlier version named renderD129/renderD130, but on fs5
# those are the iGPU and one B70 (the B70s are D128 and D130), so the pod
# that "hid" D129 was hiding the iGPU and could see both cards. The
# card-ordinal column says which matching card a pod takes, in sysfs order.
# Cycles column re-measured on the 11,325-frame bwv260 render of 6 Sep 2026,
# the first under the powersave-gpu tuned profile (CPU turbo off, powersave
# governor): the B70s and the B50 lost 40-65% against the 4 Sep numbers
# (2.38/2.50/3.33/3.70/3.47) because the per-frame Python paces them and
# their nodes' CPUs are now slower, while the B580s barely moved. The fleet
# stays on powersave, so these are the rates to size slices by.
# 12 Sep 2026: the B50 moved from fs3 to fs4 and fs3 got a third B580.
# Their Cycles rates are from the bwv432 render that evening (6188
# frames, powersave-gpu): the B580 on fs3 runs 15-20% behind the ones on
# fs6/fs9 (fs3 carries the Ceph MDS and an OSD, and its PCIe link is
# pinned to Gen4), and the B50 on fs4 is slower than it was on fs3
# because it now shares fs4's CPU with the iGPU worker. The iGPUs did
# 39-40 s/frame on that run: pass IGPU_RATE_CYC=40.
# 8 Oct 2026: Cycles column re-measured on the Concert Stage, the 7641-frame
# b394g render (--cycles-hw-rt, PER_CARD=3, powersave-gpu), per card from
# each pod's container start/finish and frame count. The old order did not
# hold: fs9's B580, rated fastest, was slowest and finished ~25 min after
# most of the farm, and the B50 was fastest. All six land within 20%, so the
# Concert Stage on Cycles is paced by the nodes' CPUs, not the cards (fs5
# runs six Blender processes for its two B70s). Those were 64-sample frames;
# concert_stage.py renders 256 by default since 20 Oct 2026 (the brass
# shimmer), which took a B70 from 2.4 to 4.8 s/frame on the 9 Oct test, so
# expect the eta printed at launch to come in up to twice as long. The
# slices stay in proportion as long as every card slows alike.
# 19 Oct 2026: a fourth B580 on fs2 (renderD129; renderD128 is its Arrow Lake
# iGPU). Not measured yet: its rates are the other three B580s' averages.
# fs2 has 15Gi and now also holds the Prometheus server, so watch its memory
# with PER_CARD above 2.
# 30 Oct 2026: Cycles column re-measured on the Concert Stage at 256 samples,
# the 10821-frame b371 render (--cycles-hw-rt, PER_CARD=3, powersave-gpu), per
# card as the combined rate of its three processes over the whole run. At 256
# samples the cards pace it again, not the CPUs, and the 8 Oct order reversed:
# the B50 is now the slowest by far (9.4 s/frame against ~6.5 for a B580) and
# the B70s the fastest. On the old column the B50 drew the largest slices and
# finished two hours after the farm. fs6 and fs2 were relaunched mid-run (a
# crash, a power-off), so theirs come from the spacing of their last 30 frames.
# These are per card with three processes, so the eta printed at launch now
# holds for PER_CARD=3.
WORKERS=(
  "b70a   fs5  8086:e223  0           1.701  4.44"
  "b70b   fs5  8086:e223  1           1.751  5.62"
  "b580f6 fs6  8086:e20b  -           1.651  6.74"
  "b580f9 fs9  8086:e20b  -           1.829  6.44"
  "b580f3 fs3  8086:e20b  -           1.740  6.66"
  "b580f2 fs2  8086:e20b  -           1.740  6.03"
)
# 7 Dec 2026: the B50 moved from fs4 to fs12, the KDE desktop, where it drives
# three monitors. fs12 has 15Gi, about half of it held by the desktop session
# (which the kubelet does not count -- what froze fs1 on 21 Nov), and a Blender
# process is 1-2 GB plus VRAM on the card the screens are on. So the slice is
# opt-in with B50=1, and PER_CARD is best held down there ("3 fs12=1"). The
# rates are the ones measured on fs4; not yet measured on fs12:
#   B50=1 PER_CARD="3 fs12=1" ./render_farm.sh ...
B50_RATE_EEVEE=${B50_RATE_EEVEE:-2.129}
B50_RATE_CYC=${B50_RATE_CYC:-9.42}
if [ "${B50:-0}" = 1 ]; then WORKERS+=(
  "b50f12 fs12 8086:e212  -           $B50_RATE_EEVEE   $B50_RATE_CYC"
); fi
# The Core Ultra iGPUs (Xe-LPG, PCI 0x7d67), opt-in with IGPU=1. Each pod keeps only the
# render node matching its own PCI id. Rates probed on fs4 on 5 Sep 2026 (steady state,
# after the first frame's ~140 s Cycles kernel compile): a fifth of a B70
# on Cycles, ~40% of one on EEVEE. Three of them add ~16% to the farm's
# Cycles throughput and ~35% to EEVEE's. fs2 is left out: it is the
# workstation, with 15Gi.
#
# Those rates are with the iGPU free to boost to 1.9-2.0 GHz. Under the
# powersave-gpu tuned profile (power-save-all.sh) it is pinned to 550 MHz,
# so pass the slower per-frame rates in through the environment or the
# slices sized for the fast clock finish hours after the cards:
#   IGPU=1 IGPU_RATE_CYC=40 ./render_farm.sh ...
IGPU_RATE_EEVEE=${IGPU_RATE_EEVEE:-3.89}
IGPU_RATE_CYC=${IGPU_RATE_CYC:-11.3}
if [ "${IGPU:-0}" = 1 ]; then WORKERS+=(
  "igpuf4 fs4  8086:7d67  0           $IGPU_RATE_EEVEE   $IGPU_RATE_CYC"
  "igpuf7 fs7  8086:7d67  0           $IGPU_RATE_EEVEE   $IGPU_RATE_CYC"
  "igpuf8 fs8  8086:7d67  0           $IGPU_RATE_EEVEE   $IGPU_RATE_CYC"
); fi

STAGGER=${STAGGER:-45}

# PER_CARD and ARC_MAX take a bare default and host=N overrides ("2 fs5=1 fs6=1").
# per_host SPEC HOST prints HOST's value: its override, else the default, else nothing.
per_host() {
  local v="" w
  for w in $1; do
    case "$w" in "$2"=*) echo "${w#*=}"; return;; *=*) ;; *) v=$w;; esac
  done
  echo "$v"
}
# check_spec NAME SPEC LO HI: every value in SPEC a whole number in LO..HI
check_spec() {
  local w
  for w in $2; do
    case "${w#*=}" in ''|*[!0-9]*) echo "$1: '$w' is not a number or host=number" >&2; exit 2;; esac
    [ "${w#*=}" -ge "$3" ] && [ "${w#*=}" -le "$4" ] || { echo "$1: '$w' is outside $3-$4" >&2; exit 2; }
  done
}
PER_CARD=${PER_CARD:-1}
check_spec PER_CARD "$PER_CARD" 1 4
per_card() { local n; n=$(per_host "$PER_CARD" "$1"); echo "${n:-1}"; }
# 1200 MHz floor: power-balanced.sh puts the cards' min_freq back to 1200, and the
# driver refuses a min above the max.
ARC_MAX=${ARC_MAX:-}
check_spec ARC_MAX "$ARC_MAX" 1200 3000

# The hosts with an Arc card in the farm (every worker but the Core Ultra iGPUs).
arc_hosts() {
  local w label node select
  for w in "${WORKERS[@]}"; do
    read -r label node select _ <<<"$w"
    [ "$select" = 8086:7d67 ] || echo "$node"
  done | awk '!seen[$0]++'
}
# arc_max HOST [MHZ]: cap every Arc card on HOST at MHZ (never above the card's own
# rp0), or with no MHZ put each back to its rp0. Prints what it set; a host that
# cannot be reached is reported and skipped.
arc_max() {
  ssh -n -o BatchMode=yes -o ConnectTimeout=5 "$1" "
    out=''
    for f in /sys/class/drm/card*/device/tile0/gt0/freq0; do
      [ -e \$f/max_freq ] || continue
      rp0=\$(cat \$f/rp0_freq); m=${2:-\$rp0}; [ \$m -le \$rp0 ] || m=\$rp0
      [ \"\$(cat \$f/max_freq)\" = \$m ] || echo \$m | sudo -n tee \$f/max_freq >/dev/null
      c=\${f#/sys/class/drm/}; out=\"\$out \${c%%/*}=\$(cat \$f/max_freq)\"
    done
    echo \"\$(hostname) Arc max_freq:\${out:- no Arc cards}\"" 2>&1 \
    || echo "$1 Arc max_freq: could not reach the host"
}
# Every Arc host back to full clocks: idempotent, and run before power-balanced.sh,
# whose min_freq=1200 would fail under a lower cap.
arc_restore() {
  local h
  for h in $(arc_hosts); do arc_max "$h" | sed 's/^/  /'; done
}

# The LLM servers for OpenClaw / Open WebUI (Strata; manifests in ~/Repos/home-llm): strata-flash-next
# (Qwen3.8-Flash-Next since 21 Nov 2026, llama.cpp before) holds most of both fs5 B70s' VRAM, which the
# b70a/b70b slices need. (strata-swift-fs4 held the B50 on fs4 from 26 Nov until the card moved to
# fs12 on 7 Dec 2026. Its successor strata-swift-b580, the Coder model, holds fs2's B580 and 19 GiB of
# fs2's RAM, which b580f2 needs. Since 8 Dec 2026 OpenClaw's fallback is Qwen3-14B on fs3's B580
# (OpenVINO, KServe), which b580f3 needs.) Since 9 Dec 2026 OpenClaw's primary is llama-qwen4 (Qwen4
# 35B-A3B, llama.cpp) on both fs5 B70s and its first fallback llama-qwen4-b580 on fs2's B580, which also
# holds about 22 GiB of fs2's RAM; Qwen3-14B is the second fallback. A launch scales each to 0 and notes the old replica count on the Deployment itself, so the
# waiter or --stop (from any shell, any time later) can put it back. LLM_DEPLOY is a list of
# namespace/deployment, separated by spaces or commas; LLM_DEPLOY=none leaves them all alone.
# Since 17 Dec 2026 llama-qwen4-b50 holds the B50 on fs12, which a B50=1 render needs; it goes as well.
LLM_DEPLOY=${LLM_DEPLOY:-vllm/llama-qwen4 vllm/llama-qwen4-b580 vllm/llama-qwen4-b50 vllm/strata-flash-next vllm/strata-swift-b580 default/qwen3-14b-int4-ov-predictor}
LLM_NOTE=render-farm-replicas
llm_off() {
  [ "$LLM_DEPLOY" != none ] || return 0
  local d n any=0
  for d in ${LLM_DEPLOY//,/ }; do
    n=$(kubectl -n "${d%%/*}" get deploy "${d#*/}" -o jsonpath='{.spec.replicas}' 2>/dev/null) || continue
    [ "${n:-0}" != 0 ] || continue
    echo "== $d to 0 for the render (was $n) -- the cards need its memory"
    kubectl -n "${d%%/*}" annotate deploy "${d#*/}" --overwrite "$LLM_NOTE=$n" >/dev/null
    kubectl -n "${d%%/*}" scale deploy "${d#*/}" --replicas=0 >/dev/null
    any=1
  done
  [ "$any" = 1 ] || return 0
  for d in ${LLM_DEPLOY//,/ }; do
    kubectl -n "${d%%/*}" wait --for=delete pod -l "app=${d#*/}" --timeout=120s >/dev/null 2>&1 || true
  done
  echo
}
llm_back() {
  [ "$LLM_DEPLOY" != none ] || return 0
  local d n
  for d in ${LLM_DEPLOY//,/ }; do
    n=$(kubectl -n "${d%%/*}" get deploy "${d#*/}" -o jsonpath="{.metadata.annotations.$LLM_NOTE}" 2>/dev/null) || continue
    [ -n "$n" ] || continue
    echo "$(date +%T) $d back to $n"
    kubectl -n "${d%%/*}" scale deploy "${d#*/}" --replicas="$n" >/dev/null || true
    kubectl -n "${d%%/*}" annotate deploy "${d#*/}" "$LLM_NOTE-" >/dev/null || true
  done
}

NPY="";TEMPO=""; DURATION=""; OUT=""; DRYRUN=0; ONLY=""; EXTRA=()
while [ $# -gt 0 ]; do
  case "$1" in
    # The header, comment markers stripped: usage, the environment knobs, and
    # the notes on how the slicing and the cards work.
    -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; exit 0;;
    --npy) NPY=$2; shift 2;;
    --tempo) TEMPO=$2; shift 2;;
    --duration) DURATION=$2; shift 2;;
    --out) OUT=$2; shift 2;;
    --dry-run) DRYRUN=1; shift;;
    # Re-launch a single slice by label, keeping its frame range identical —
    # for when one pod loses the race to mount the volume and the other four
    # are already rendering.
    --only) ONLY=$2; shift 2;;
    --status) exec kubectl -n "$NS" get po -l job=blender-farm -o wide;;
    # Per-slice progress. Everything comes from the pods themselves — each
    # one's frame range out of its own args, its latest frame out of its log —
    # so this needs none of the render's parameters restated.
    #
    # Note for doing it by hand: "kubectl logs -l <selector>" quietly defaults
    # to --tail=10 PER POD, which is why a bare `logs -l job=blender-farm`
    # returns 50 lines and looks like nothing is happening. --tail=-1 gets the
    # lot; --tail=1 --prefix gets each worker's last line, which is the useful
    # one.
    --progress)
      report=$(kubectl -n "$NS" get po -l job=blender-farm -o \
        jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.status.phase}{"\t"}{.spec.nodeName}{"\t"}{.spec.containers[0].args[0]}{"\n"}{end}' \
        | while IFS=$'\t' read -r pod phase node args; do
            # SHARE=1: every process has the whole range; what counts is how many frames it has made
            if [[ "$args" == *"--claim-block"* ]]; then
              log=$(kubectl -n "$NS" logs "$pod" --tail=200 2>/dev/null || true)
              line=$(grep -a ' mine=' <<<"$log" | tail -n 1 || true)
              mine=$(sed -n 's/.* mine=\([0-9]*\).*/\1/p' <<<"$line"); el=$(sed -n 's/.* elapsed=\([0-9.]*\)s.*/\1/p' <<<"$line")
              out=$(sed -n 's/.*--out \([^ ]*\).*/\1/p' <<<"$args"); last=$(sed -n 's/.*--frame-end \([0-9]*\).*/\1/p' <<<"$args")
              echo "@OUT $out $((last + 1))"
              if [ -z "$mine" ]; then printf "  %-8s %-4s %-10s shared range, not started\n" "${pod#blender-farm-}" "$node" "$phase"; continue; fi
              awk -v pod="${pod#blender-farm-}" -v node="$node" -v m="$mine" -v e="$el" -v ph="$phase" 'BEGIN{
                r = (e > 0) ? m / e : 0
                printf "  %-8s %-4s %-10s %5d frames  %.2fs/frame\n", pod, node, (ph == "Succeeded" ? "finished" : "shared"), m, (r > 0 ? 1/r : 0)
                if (ph == "Running") printf "@RATE %.6f\n", r }'
              continue
            fi
            first=$(sed -n 's/.*--frame-start \([0-9]*\).*/\1/p' <<<"$args")
            last=$(sed -n 's/.*--frame-end \([0-9]*\).*/\1/p' <<<"$args")
            # the last line that names a frame: a finished pod's very last lines are
            # "[stage] done" and "Blender quit", which would read as "not started"
            log=$(kubectl -n "$NS" logs "$pod" --tail=-1 2>/dev/null || true)
            line=$(grep -a 'frame_[0-9]*\.png' <<<"$log" | tail -n 1 || true)
            cur=$(sed -n "s/.*frame_0*\([0-9][0-9]*\)\.png.*/\1/p" <<<"$line")
            clock=$(awk '{print $1}' <<<"$line")
            # a relaunched slice skips the frames already on disk (concert_stage.py resume): they
            # count as done but took none of this run's time, so they stay out of the rate
            skipped=$(sed -n 's/.*\] \([0-9]*\) frames already rendered in.*/\1/p' <<<"$log" | tail -n 1)
            awk -v pod="${pod#blender-farm-}" -v node="$node" -v phase="$phase" \
                -v a="$first" -v b="$last" -v c="${cur:-}" -v clk="$clock" -v sk="${skipped:-0}" 'BEGIN{
              span = b - a + 1
              if (c == "") { printf "  %-7s %-4s %-10s   %6d frames, %s\n", pod, node, phase, span, \
                                    (phase == "Succeeded" ? "finished" : "not started"); exit }
              done = c - a + 1
              n = split(clk, t, ":")
              secs = (n == 3) ? t[1]*3600 + t[2]*60 + t[3] : t[1]*60 + t[2]
              made = done - sk                                   # rendered by this run
              rate = (secs > 0 && made > 0) ? made / secs : 0
              eta = (rate > 0) ? (span - done) / rate / 60 : 0
              bars = int(20 * done / span)
              bar = ""
              for (i = 0; i < 20; i++) bar = bar (i < bars ? "#" : ".")
              printf "  %-7s %-4s %s %5.1f%%  %5d/%-5d  %.2fs/frame  %s\n", \
                     pod, node, bar, 100*done/span, done, span, (rate>0?1/rate:0), \
                     (phase == "Succeeded" ? "finished" : sprintf("eta %2.0fm", eta))
            }'
          done)
      grep -v '^@' <<<"$report"
      if grep -q '^@OUT' <<<"$report"; then                  # shared: the frames on disk, and one eta for all
        # the total is the highest frame-end of any shared pod: hand-made tail pods with a partial
        # range must not shrink it (b858r: "6771/6451")
        read -r _ out total <<<"$(grep '^@OUT' <<<"$report" | sort -k3,3n | tail -1)"
        have=$(ssh -o BatchMode=yes -o LogLevel=ERROR "${PVC_HOST:-one-footed-bride-pod}" \
                 "cd Repos/One-footed-bride-tuning && find '$out' -maxdepth 1 -name 'frame_*.png' -size +0 | wc -l" 2>/dev/null || echo 0)
        awk -v h="$have" -v t="$total" -v r="$(grep '^@RATE' <<<"$report" | awk '{s += $2} END {print s + 0}')" 'BEGIN{
          printf "  all      %d/%d frames on disk (%.1f%%), %.2f frames/s together, eta %s\n", h, t, 100*h/t, r,
                 (r > 0 && h < t) ? sprintf("%dm", (t - h) / r / 60 + 1) : (h >= t ? "done" : "?") }'
      fi
      exit 0;;
    # Stopping ends the load, so the fleet goes back to balanced here too
    # (the waiter spawned at launch would do it, but not if POWER=0), and the
    # LLM server comes back once the B70 pods have let go of the cards.
    --stop) kubectl -n "$NS" delete po -l job=blender-farm --wait=false
            echo "== Arc cards back to full clocks"; arc_restore
            [ "${POWER:-1}" = 1 ] && ./power-balanced.sh
            kubectl -n "$NS" wait --for=delete po -l job=blender-farm --timeout=120s >/dev/null 2>&1 || true
            llm_back; exit 0;;
    # Spawned detached by a launch: waits for every farm pod to finish, prints
    # each slice's timing, returns the fleet to balanced (unless POWER=0) and
    # brings back the LLM server if the launch scaled it down.
    --wait-then-balanced)
      while kubectl -n "$NS" get po -l job=blender-farm --no-headers 2>/dev/null \
              | awk '{print $3}' | grep -qE "Running|Pending|ContainerCreating|Init"; do
        sleep 60
      done
      echo "$(date +%T) farm finished:"
      for pod in $(kubectl -n "$NS" get po -l job=blender-farm --no-headers 2>/dev/null | awk '{print $1}'); do
        printf "  %-22s %s  %s\n" "${pod#blender-farm-}" \
               "$(kubectl -n "$NS" get po "$pod" --no-headers | awk '{print $3}')" \
               "$(kubectl -n "$NS" logs "$pod" 2>/dev/null | grep -a '\[stage\] done' | sed 's/.*done: //' | cut -c1-50)"
      done
      echo "== Arc cards back to full clocks"; arc_restore
      [ "${POWER:-1}" = 1 ] && ./power-balanced.sh
      llm_back
      exit 0;;
    # Pass-through for blender_stage.py: the flag, plus its value if the next
    # token is not itself a flag (--engine cycles, --samples 96, --cycles-hw-rt).
    --*) EXTRA+=("$1"); shift
         if [ $# -gt 0 ] && [[ "$1" != --* ]]; then EXTRA+=("$1"); shift; fi;;
    *) echo "unknown argument: $1" >&2; exit 2;;
  esac
done
[ -n "$NPY$TEMPO$DURATION$OUT" ] || { sed -n '2,/^#   IMAGE=/p' "$0" | sed 's/^# \{0,1\}//'; echo "(--help for the rest)"; exit 2; }
# Which rate column to split by: 6 (Cycles) when the pass-through asks for
# it, else 5 (EEVEE).
RATE_COL=5; case " ${EXTRA[*]:-} " in *" cycles "*) RATE_COL=6;; esac

# The pods read the copy on the PVC, not fs1's, and Uploads/ is not in git: a piece regenerated on
# fs1 under the same name leaves the PVC with the old one. b846f (10 Nov 2026) rendered a day-old
# Bosendorfer npy, so the finger pianists never moved, and was muxed with the old mp3. So the npy,
# its mp3 and the .blend must be byte-identical on both sides, or nothing launches. Files fs1 does
# not have are not compared (a piece made on the pod); one the PVC lacks stops the launch.
# PVC_CHECK=0 skips this.
PVC_HOST=${PVC_HOST:-one-footed-bride-pod}
if [ "${PVC_CHECK:-1}" = 1 ]; then
  check=()
  for f in "$NPY" "${NPY%.npy}.mp3" "${NPY%.npy}.recital.json" ${BLEND:+"$BLEND"}; do
    [ -f "$f" ] && check+=("$f")
  done
  if [ ${#check[@]} -gt 0 ]; then
    remote=$(ssh -o BatchMode=yes -o LogLevel=ERROR "$PVC_HOST" \
               "cd Repos/One-footed-bride-tuning && md5sum -- $(printf "'%s' " "${check[@]}") 2>/dev/null; true") || {
      echo "could not reach $PVC_HOST to compare the inputs with the PVC copy. Nothing launched." >&2
      echo "PVC_CHECK=0 skips the comparison." >&2; exit 2; }
    bad=0
    for f in "${check[@]}"; do
      here=$(md5sum -- "$f" | awk '{print $1}')
      there=$(awk -v f="$f" '{ s = $0; sub(/^[0-9a-f]+ [ *]/, "", s); if (s == f) print $1 }' <<<"$remote")
      if [ -z "$there" ]; then
        echo "  $f: not on the PVC ($PVC_HOST)" >&2; bad=1
      elif [ "$here" != "$there" ]; then
        echo "  $f: differs from the PVC copy ($PVC_HOST)" >&2
        echo "     fs1: $(stat -c '%y %s bytes' -- "$f" | cut -c1-19,36-)" >&2
        echo "     PVC: $(ssh -o BatchMode=yes -o LogLevel=ERROR "$PVC_HOST" \
               "cd Repos/One-footed-bride-tuning && stat -c '%y %s bytes' -- '$f'" | cut -c1-19,36-)" >&2
        bad=1
      fi
    done
    if [ "$bad" = 1 ]; then
      echo "The pods would render (and concert_mux.sh would mux) the PVC's copy. Nothing launched." >&2
      echo "Copy the right one across (scp <file> $PVC_HOST:Repos/One-footed-bride-tuning/<file>), or a" >&2
      echo ".blend through git (commit, push, git pull on $PVC_HOST); PVC_CHECK=0 launches anyway." >&2
      exit 2
    fi
    echo "inputs match the PVC copy: ${check[*]}"
  fi
fi

# The Concert Stage shows its title card for LEAD seconds before the music and TAIL seconds after it
# when the piece has one (Uploads/<piece>.title.txt, from concert_title.py;
# concert_cameras.TITLE_SECONDS), so the video is that much longer than --duration, which stays the
# music's length. concert_mux.sh delays the audio by LEAD.
#
# A missing title is made here, on one-footed-bride-pod (the only host with numpy, music21 and Pillow,
# and its repo is the one the farm pods and concert_mux.sh read), then copied beside the .npy here.
# Rendering without one is a 4-hour mistake to find out about afterwards (b411h, 4 Oct 2026), so if it
# cannot be made the launch stops; --title none renders without one on purpose. Not on --only: a
# re-launched slice must keep the frame ranges of the launch it belongs to.
#
# A recital (make_recital.py: <piece>.recital.json beside the .npy) carries its own title, on the curtain,
# and its mp3 is the whole soundtrack: no title card, --duration is the whole video.
TITLE_HOST=${TITLE_HOST:-one-footed-bride-pod}
TITLE_FILE="${NPY%.npy}.title.txt"
RECITAL=0; [ -f "${NPY%.npy}.recital.json" ] && RECITAL=1
if [ "$RECITAL" = 1 ]; then
  echo "recital: ${NPY%.npy}.recital.json (title on the curtain; the mp3 holds the applause)"
  [[ " ${EXTRA[*]:-} " == *" --title none "* ]] || EXTRA+=(--title none)
fi
if [ "$(basename "$SCRIPT")" = concert_stage.py ] && [ ! -f "$TITLE_FILE" ] && [ -z "$ONLY" ] \
   && [[ " ${EXTRA[*]:-} " != *" --title none "* ]]; then
  echo "== no $TITLE_FILE: making it on $TITLE_HOST"
  if ssh -o BatchMode=yes -o LogLevel=ERROR "$TITLE_HOST" \
         "cd Repos/One-footed-bride-tuning && python concert_title.py '${NPY%.npy}'" \
     && scp -q "$TITLE_HOST:Repos/One-footed-bride-tuning/$TITLE_FILE" "$TITLE_FILE"; then
    echo "   copied to $TITLE_FILE here (fs1 needs a copy too only for the Blender preview)"
  else
    echo "could not make the title on $TITLE_HOST (see above). Nothing launched." >&2
    echo "Pass --title none to render without a title card." >&2
    exit 2
  fi
fi
LEAD=0; TAIL=0
if [ "$(basename "$SCRIPT")" = concert_stage.py ] && [ -f "${NPY%.npy}.title.txt" ] \
   && [[ " ${EXTRA[*]:-} " != *" --title none "* ]]; then
  LEAD=8; TAIL=8
  echo "title card: ${LEAD} s of title before the music and ${TAIL} s after it"
fi
# --count-in N (concert_stage.py): N more seconds before the music, in which a player gives the cue.
COUNT_IN=0
for ((i = 0; i < ${#EXTRA[@]}; i++)); do
  [ "${EXTRA[$i]}" = --count-in ] && COUNT_IN=${EXTRA[$((i + 1))]:-0}
done
if [ "$COUNT_IN" != 0 ]; then
  echo "count-in: ${COUNT_IN} s before the music; mux with LEAD=$(awk -v a="$LEAD" -v b="$COUNT_IN" 'BEGIN{print a + b}') ./concert_mux.sh ..."
fi

# SHARE=1: one range for everybody, claimed a block at a time. Claims left by an earlier launch (a process
# killed halfway through a block keeps its claim) are cleared before anything starts: nothing renders then.
# A recital on the Concert Stage shares by default (fixed slices left one slow slice 3+ hours behind
# on the b858r recital); SHARE=0 brings the fixed slices back.
SHARE_DEFAULT=0
[ "$RECITAL" = 1 ] && [ "$(basename "$SCRIPT")" = concert_stage.py ] && SHARE_DEFAULT=1
SHARE=${SHARE:-$SHARE_DEFAULT}; SHARE_BLOCK=${SHARE_BLOCK:-30}; CLAIM=()
if [ "$SHARE" = 1 ]; then
  case "$(basename "$SCRIPT")" in concert_stage.py|plush_walk.py|plush_coaster.py) ;; *) echo "SHARE=1 needs SCRIPT=concert_stage.py, plush_walk.py or plush_coaster.py (--claim-block)" >&2; exit 2;; esac
  [[ "$SHARE_BLOCK" =~ ^[1-9][0-9]*$ ]] || { echo "SHARE_BLOCK must be a whole number of frames" >&2; exit 2; }
  CLAIM=(--claim-block "$SHARE_BLOCK")
  if [ -n "$ONLY" ]; then
    echo "SHARE=1 with --only: the other processes are still claiming; their claims are left alone"
  elif [ "$DRYRUN" -eq 0 ]; then
    running=$(kubectl -n "$NS" get po -l job=blender-farm --no-headers 2>/dev/null | awk '$3 ~ /Running|Pending|ContainerCreating/' | wc -l)
    [ "$running" -eq 0 ] || { echo "$running farm pods are still running: ./render_farm.sh --stop first (SHARE=1 clears the claims)" >&2; exit 2; }
    ssh -o BatchMode=yes -o LogLevel=ERROR "$PVC_HOST" \
        "cd Repos/One-footed-bride-tuning && mkdir -p '$OUT' && rm -rf '$OUT/.claims' && rm -f '$OUT'/.part_* && find '$OUT' -maxdepth 1 -name 'frame_*.png' -size +0 | wc -l" \
      | { read -r have; echo "shared range: $have of the frames already in $OUT are skipped; blocks of $SHARE_BLOCK frames"; }
  fi
fi

# Frame count exactly as blender_stage.py / concert_stage.py compute it: ceil((duration + lead + tail) * FPS).
TOTAL=$(awk -v d="$DURATION" -v l="$((LEAD + TAIL))" -v ci="$COUNT_IN" -v f="$FPS" 'BEGIN{t=(d+l+ci)*f; c=int(t); if (t-c>1e-9) c++; print c}')

# Slices in proportion to each worker's measured rate, contiguous, with the
# last one taking the remainder so no frame is missed or rendered twice.
weights=(); total_w=0
for w in "${WORKERS[@]}"; do
  read -r _ _ _ _ rate_eevee rate_cycles <<<"$w"
  rate=$rate_eevee; [ "$RATE_COL" -eq 6 ] && rate=$rate_cycles
  weight=$(awk -v r="$rate" 'BEGIN{print 1/r}')
  weights+=("$weight")
  total_w=$(awk -v a="$total_w" -v b="$weight" 'BEGIN{print a+b}')
done

echo "render: $TOTAL frames over ${#WORKERS[@]} GPUs$([ "$PER_CARD" != 1 ] && echo ", processes per card: $PER_CARD")  "\
"($(awk -v w="$total_w" 'BEGIN{printf "%.2f", w}') frames/s at one per card, "\
"eta $(awk -v t="$TOTAL" -v w="$total_w" 'BEGIN{printf "%.0f", t/w/60}') min)"

start=0
# Power: the fleet rests on tuned's balanced profile and renders under
# powersave-gpu (power-save-all.sh) — the office circuit cannot take the
# farm at full clocks. Switched here at launch and back by the detached
# waiter once every pod is done. POWER=0 leaves the profiles alone.
#
# CAP_W (10/24/26): the Concert Stage is partly paced by each frame's Python on
# the CPU, which turbo-off slows -- fs8 ran 2.66 GHz on powersave-gpu and 3.53
# at a 40 W cap (+33%) for ~15 W more at the wall per Intel node. The GPU
# settings are the same either way. But a render also has every card busy, and
# the closet and desk share one 15 A circuit (1,440 W continuous; tuning on
# powersave-gpu was already ~1,120 W), so the cap stays opt-in until the UPS
# displays and the meters have been read during a powersave-gpu render.
if [ "$DRYRUN" -eq 0 ] && [ "${POWER:-1}" = 1 ] && [ -z "$ONLY" ]; then
  if [ "${CAP_W:-0}" -gt 0 ]; then
    echo "== fleet to capped-gpu at ${CAP_W} W (Intel) / powersave-gpu (Ryzen) for the render"
  else
    echo "== fleet to powersave-gpu for the render"
  fi
  CAP_W=${CAP_W:-0} ./power-save-all.sh | tail -n +2 | grep -vE "^$|^== verify"
  echo
fi

# ARC_MAX (11 Nov 2026): the b846f Cycles render ran UPS A (fs5's two B70s, fs6's
# B580) to its 900 W limit at PER_CARD=3, and it dropped them; at PER_CARD=2 it peaked
# at ~100% again and UPS B (~630 W) briefly went to battery. Both UPSes' input sagged
# from ~118 to ~100 V at each peak -- powersave-gpu leaves the Arc ceilings at
# 2600-2850 MHz, and the cards are most of the farm's draw. A clock cap cuts power
# faster than speed. Applied to the hosts this launch puts work on (an --only
# relaunch included), and lifted by the waiter and --stop, so it does not depend on
# POWER. tuned does not touch max_freq, so the profile switches leave it alone.
if [ -n "$ARC_MAX" ]; then
  caps=()
  for h in $(arc_hosts); do
    m=$(per_host "$ARC_MAX" "$h"); [ -n "$m" ] || continue
    if [ -n "$ONLY" ]; then        # only the host of the slice being relaunched
      on=0
      for w in "${WORKERS[@]}"; do read -r l n _ <<<"$w"; [ "$n" = "$h" ] && [[ "$ONLY" == "$l"* ]] && on=1; done
      [ $on = 1 ] || continue
    fi
    caps+=("$h=$m")
  done
  if [ ${#caps[@]} -gt 0 ]; then
    if [ "$DRYRUN" -eq 1 ]; then echo "== Arc cards would be capped: ${caps[*]} (MHz)"
    else
      echo "== Arc cards capped for the render"
      for c in "${caps[@]}"; do arc_max "${c%=*}" "${c#*=}" | sed 's/^/  /'; done
    fi
    echo
  fi
fi

# Free the B70s and the B580s on fs2 and fs3 when any slice going out is on fs5, fs2 or fs3 (an --only
# relaunch of b70a, b580f2 or b580f3 included; a no-op when the launch already did it).
if [ "$DRYRUN" -eq 0 ]; then
  for w in "${WORKERS[@]}"; do
    read -r label node _ <<<"$w"
    if { [ "$node" = fs5 ] || [ "$node" = fs2 ] || [ "$node" = fs3 ]; } && { [ -z "$ONLY" ] || [[ "$ONLY" == "$label"* ]]; }; then
      llm_off; break
    fi
  done
fi

launched=0
for i in "${!WORKERS[@]}"; do
  read -r label node select ordinal _ _ <<<"${WORKERS[$i]}"
  # This card's slice, from its rate.
  if [ "$i" -eq $((${#WORKERS[@]} - 1)) ]; then
    card_end=$((TOTAL - 1))
  else
    share=$(awk -v w="${weights[$i]}" -v tw="$total_w" -v t="$TOTAL" 'BEGIN{printf "%d", (w/tw)*t}')
    card_end=$((start + share - 1))
  fi
  card_start=$start
  start=$((card_end + 1))
  card_span=$((card_end - card_start + 1))

  # Keep the Nth render node whose PCI device id matches this worker's
  # card; hide all the others (dGPU siblings and iGPUs alike). Runs inside
  # the pod, where sysfs is the host's and /dev/dri is the passed-through
  # directory, so the choice is made against what is actually there.  The
  # same ordinal for every part of a card: that is what puts them on one GPU.
  [ "$ordinal" = "-" ] && ordinal=0
  hide_cmd="dev=0x${select#*:}; keep=''; n=0; for s in /sys/class/drm/renderD*; do [ \"\$(cat \$s/device/device)\" = \"\$dev\" ] || continue; [ \$n -eq $ordinal ] && keep=\$(basename \$s); n=\$((n+1)); done; [ -n \"\$keep\" ] || { echo \"[farm] no card \$dev ordinal $ordinal on this node\" >&2; exit 3; }; for d in /dev/dri/renderD*; do [ \"\$(basename \$d)\" = \"\$keep\" ] || mount --bind /dev/null \$d; done; echo \"[farm] rendering on \$keep\"; "

  # PER_CARD contiguous parts of the card's slice, the last taking the
  # remainder.  With PER_CARD=1 the part is the whole slice and the pod
  # keeps its old name, so --progress and --only work as before.
  pc=$(per_card "$node")
  for ((p = 1; p <= pc; p++)); do
    part_start=$((card_start + (p - 1) * card_span / pc))
    if [ "$p" -eq "$pc" ]; then part_end=$card_end
    else part_end=$((card_start + p * card_span / pc - 1)); fi
    [ "$SHARE" = 1 ] && { part_start=0; part_end=$((TOTAL - 1)); }
    name=$label; [ "$pc" -gt 1 ] && name="$label-$p"
    if [ -n "$ONLY" ] && [ "$ONLY" != "$label" ] && [ "$ONLY" != "$name" ]; then
      continue
    fi
    printf "  %-9s %-4s %-11s frames %6d..%-6d (%d)%s\n" "$name" "$node" "$select" "$part_start" "$part_end" \
           $((part_end - part_start + 1)) "${CLAIM[*]:+  ${CLAIM[*]}}${EXTRA[*]:+  ${EXTRA[*]}}"
    [ "$DRYRUN" -eq 0 ] || continue

    # A finished pod of the same name from an earlier render (Completed, or Failed like fs6's on 12 Nov)
    # would make `kubectl apply` refuse: a pod's arguments cannot be changed. Delete it; its frames stay
    # on the PVC. A pod still running is another render's (or this one's, relaunched too soon): stop.
    phase=$(kubectl -n "$NS" get pod "blender-farm-$name" -o jsonpath='{.status.phase}' 2>/dev/null || true)
    case "$phase" in
      "") ;;
      Succeeded|Failed) kubectl -n "$NS" delete pod "blender-farm-$name" --wait=true >/dev/null
                        echo "            (deleted the finished pod blender-farm-$name from an earlier render)";;
      *) echo "blender-farm-$name is $phase: a render is still using that name. ./render_farm.sh --stop" \
              "ends it (or wait for it); nothing more launched." >&2; exit 2;;
    esac
    # Let the previous pod's volume finish mounting before asking for this one.
    [ "$launched" -gt 0 ] && sleep "$STAGGER"
    launched=$((launched + 1))
    kubectl apply -f - >/dev/null <<YAML
apiVersion: v1
kind: Pod
metadata:
  name: blender-farm-$name
  namespace: $NS
  labels: {job: blender-farm, card: $label}
spec:
  restartPolicy: Never
  nodeSelector: {kubernetes.io/hostname: $node}
  imagePullSecrets: [{name: $PULL_SECRET}]
  securityContext: {supplementalGroups: [991], seLinuxOptions: {level: s0}}
  containers:
  - name: blender
    image: $IMAGE
    securityContext: {privileged: true, runAsUser: 0}
    env:
    - {name: MESA_VK_DEVICE_SELECT, value: "$select"}
    - {name: SYCL_CACHE_DIR, value: /home/prent/.cache/sycl}
    command: ["bash","-c"]
    args:
    - ${hide_cmd}cd $REPO && exec blender --background ${BLEND} --gpu-backend vulkan
      --python $SCRIPT -- --npy $NPY --tempo $TEMPO --duration $DURATION
      --res-x $RES_X --res-y $RES_Y --out $OUT --frame-start $part_start --frame-end $part_end
      --gpu-name any ${CLAIM[*]:-} ${EXTRA[*]:-}
    volumeMounts:
    # subPaths, not the PVC root: see the relabel note at the top.
    - {name: ceph, mountPath: $REPO, subPath: ${REPO#/home/prent/}}
    - {name: ceph, mountPath: /home/prent/.cache/sycl, subPath: .cache/sycl}
    - {name: dri, mountPath: /dev/dri}
  volumes:
  - {name: ceph, persistentVolumeClaim: {claimName: dropbox-pvc}}
  - {name: dri, hostPath: {path: /dev/dri}}
YAML
  done
done

[ "$DRYRUN" -eq 1 ] && exit 0
if [ -z "$ONLY" ]; then
  WAITLOG=${TMPDIR:-/tmp}/render_farm_wait_${OUT##*/}.log
  setsid nohup "$0" --wait-then-balanced > "$WAITLOG" 2>&1 < /dev/null &
  echo
  [ "${POWER:-1}" = 1 ] && echo "power:  back to balanced when the farm finishes (log: $WAITLOG)"
  echo "llm:    $LLM_DEPLOY back up when the farm finishes, if it was scaled down"
fi
echo
echo "watch:  ./render_farm.sh --status"
echo "count:  kubectl -n $NS exec deploy/one-footed-bride -c pod-ssh -- ls $REPO/$OUT | wc -l"
echo "stop:   ./render_farm.sh --stop"
