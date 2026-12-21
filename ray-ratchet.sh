#!/usr/bin/env bash
# ray-ratchet.sh — run the tuning grid on a Ray cluster and ratchet every cell
# until it stops improving.  The Ray-era replacement for
# generate-grid-search-jobs.sh + deploy-grid-search-jobs.sh + ratchet-passes.sh
# + ratchet-until-still.sh.
#
#     ./ray-ratchet.sh                                       # 24 cells x bwv415..426
#     ./ray-ratchet.sh --chorales bwv428 bwv429 bwv430       # several chorales, one run
#     ./ray-ratchet.sh --chorales bwv415 --patience 3        # anything ray_ratchet.py takes (--help lists it)
#     ./ray-ratchet.sh --chorales bwv367 --place             # the short way: each pass is also placed by spring_tuning.py
#                                                            #   (Archive/placed), and a cell stops once that is good
#     ./ray-ratchet.sh --chorales bwv367 --place --max_passes 1   # one pass a cell and no more
#     ./ray-ratchet.sh --dry_run                             # the plan only; no cluster
#     ./ray-ratchet.sh --attach                              # follow a run this shell lost
#     ./ray-ratchet.sh --stop                                # tear down a cluster a run left up
#     SKIP_SYNC=1    ./ray-ratchet.sh ...                    # the PVC checkout is already current
#     KEEP_CLUSTER=1 ./ray-ratchet.sh ...                    # leave the cluster up afterwards
#     POWER=0        ./ray-ratchet.sh ...                    # don't touch the tuned profiles
#     CAP_W=55       ./ray-ratchet.sh ...                    # Intel nodes capped at 55 W (default 50 since 8 Nov 2026, 40 before; 0 = turbo off, as before 22 Oct 2026)
#     LLM_DEPLOY=none ./ray-ratchet.sh ...                   # don't scale the LLM servers off fs5, fs2 and fs3 for the run
#     RAY_YAML=k8s-ray-cluster-norender.yaml POWER=0 LLM_DEPLOY=none ./ray-ratchet.sh ...   # beside a render: nothing on fs2, fs3, fs5, fs6, fs9
#
# Chorale names take the bwv prefix (bwv428, not 428), space-separated after
# one --chorales.  Every cell x chorale becomes a task, so one run over many
# chorales is the efficient way — 28 tasks run at once regardless.
#
# In order:
#   1. sync the PVC checkout to origin/main (k8s-git-sync-job.yaml) — the
#      worker pods run grid_search.sh and the tuner FROM THAT CHECKOUT, so a
#      commit that is not pushed does not run.  Same job the Job-based deploy
#      used, same reason.
#   2. fleet to powersave-gpu (power-save-all.sh), back to balanced at the end
#      or on interrupt. The Intel nodes go to capped-gpu instead, turbo on with
#      the package held at CAP_W (50 W): the closet and the desk share one
#      15 A circuit (1,440 W continuous).  Measured on the fleet with all 28
#      slots busy (12 chorales, 8 Nov 2026; 4-min means, UPS A + B):
#          40 W   900 W   apc-b 60%   busy-core clock baseline
#          50 W   951 W   apc-b 64%   +18%
#          60 W  1043 W   apc-b 71%   +7% more, for nearly twice the watts
#      No capped CPU passed 79 C at any of them.  50 W takes most of the gain
#      and leaves apc-b room for a render; 60 W is fine for a tuning-only run.
#      See power-save-all.sh.
#   3. kubectl apply k8s-ray-cluster.yaml and wait for head and workers.
#   4. submit ray_ratchet.py as a Ray job on the head and follow its log.  The
#      job runs on the head, not in this shell: if the ssh session drops, the
#      run continues and `./ray-ratchet.sh --attach` picks the log back up.
#   5. delete the RayCluster — its pods hold most of what fs1, fs3-fs9 have free.
#      A job that does not succeed leaves it up for a look; --stop takes it
#      down, scales the LLM back and returns the fleet to balanced.
#
# Dashboard while it runs: http://192.168.68.14:30265 (a NodePort, the
# Service at the end of k8s-ray-cluster.yaml) — per-task CPU and memory,
# worker logs, and in its Metrics tab the Grafana panels, embedded from
# Grafana's NodePort on the same IP.
set -euo pipefail
CLUSTER=tuning
REPO=/home/prent/Repos/One-footed-bride-tuning
RAY_YAML="${RAY_YAML:-k8s-ray-cluster.yaml}"   # another cluster shape, e.g. k8s-ray-cluster-norender.yaml beside a render
SKIP_SYNC="${SKIP_SYNC:-0}"; KEEP_CLUSTER="${KEEP_CLUSTER:-0}"; POWER="${POWER:-1}"; CAP_W="${CAP_W:-50}"
log(){ echo "$(date +%T) $*"; }

# --help: this header, then the driver's own options.
case " $* " in *" -h "*|*" --help "*)
    sed -n '2,/^set -euo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'
    echo "---- ray_ratchet.py options (all pass straight through) ----"
    python3 ray_ratchet.py --help | sed -n '/^options:/,$p'
    exit 0;;
esac

head_pod(){ kubectl get pod -l "ray.io/cluster=$CLUSTER,ray.io/node-type=head" -o jsonpath='{.items[0].metadata.name}' 2>/dev/null; }
rayx(){ kubectl exec "$(head_pod)" -c ray-head -- "$@"; }   # run on the head
DASH=http://127.0.0.1:8265                                   # the dashboard, from the head itself

# --attach: follow the newest job on a cluster that is already up.
if [ "${1:-}" = "--attach" ]; then
    [ -n "$(head_pod)" ] || { echo "no $CLUSTER cluster is running" >&2; exit 1; }
    # Empty until the launcher has submitted, which is after every pod is
    # ready — a minute or two after `kubectl apply`.
    id=$(rayx curl -s "$DASH/api/jobs/" 2>/dev/null | python3 -c '
import json, sys
jobs = json.load(sys.stdin)
if jobs: print(sorted(jobs, key=lambda j: j.get("start_time") or 0)[-1]["submission_id"])')
    if [ -z "$id" ]; then
        ready=$(kubectl get pod -l "ray.io/cluster=$CLUSTER" -o jsonpath='{range .items[*]}{.status.containerStatuses[0].ready}{"\n"}{end}' 2>/dev/null | grep -c true || true)
        total=$(kubectl get pod -l "ray.io/cluster=$CLUSTER" --no-headers 2>/dev/null | wc -l)
        echo "cluster is up ($ready/$total pods ready) but no job has been submitted yet — try again in a minute" >&2
        exit 1
    fi
    log "following job $id (ctrl-c leaves it running)"
    exec kubectl exec -it "$(head_pod)" -c ray-head -- ray job logs --address "$DASH" -f "$id"
fi

# --dry_run needs no cluster: the plan is printed by the driver locally.
case " $* " in *" --dry_run "*) exec python3 ray_ratchet.py "$@";; esac

# This runs where kubectl is — the workstation (WSL) or fs7 — not inside the
# one-footed-bride pod, which has the repo but no kubectl.  Run there, the
# first kubectl call below failed into /dev/null and set -e ended the script
# with no message at all (20 Sep 2026).
if ! command -v kubectl >/dev/null; then
    echo "kubectl not found: run this from the workstation or fs7, not from inside a pod" >&2; exit 2
fi
kubectl get --raw /readyz --request-timeout=10s >/dev/null 2>&1 \
    || { echo "kubectl cannot reach the cluster (kubectl get nodes to see why)" >&2; exit 2; }

# The LLM server on fs5 (OpenClaw's model: Strata with Qwen3.8-Flash-Next since 21 Nov 2026,
# llama.cpp with Qwen3-Coder-Next before; manifests in ~/Repos/home-llm) holds 4 CPU and 12Gi
# there; with it up, fs5's worker cannot fit and sits Pending (10/24/26). Scaled to 0 for the
# run and back up by teardown(). Since 7 Dec 2026 its fallback, strata-swift-b580 on fs2's B580,
# goes too: it requests 22Gi of fs2's 30, and the w12 worker there (9Gi) would sit Pending.
# Since 8 Dec 2026 OpenClaw's fallback is Qwen3-14B on fs3's B580 (OpenVINO, KServe; 6G requested,
# 10 CPU limit), which goes as well so the w8 worker on fs3 has the node to itself.
# Since 9 Dec 2026 OpenClaw's primary is llama-qwen4 (Qwen4 35B-A3B, llama.cpp; up to 32Gi on fs5)
# and its first fallback llama-qwen4-b580 on fs2 (16Gi requested, about 22 GiB in use); both go too.
# Since 17 Dec 2026 llama-qwen4-b50 on fs12's B50 goes as well: fs12 has a w12 Ray worker now.
# LLM_DEPLOY is a list of namespace/deployment, separated by spaces or commas;
# LLM_DEPLOY=none leaves them all alone.
LLM_DEPLOY="${LLM_DEPLOY:-vllm/llama-qwen4 vllm/llama-qwen4-b580 vllm/llama-qwen4-b50 vllm/strata-flash-next vllm/strata-swift-b580 default/qwen3-14b-int4-ov-predictor}"

# The RayCluster goes, and each LLM comes back to the replica count the run noted
# on its Deployment (annotation ray-ratchet-replicas) when it scaled it to 0 --
# noted there, not in this shell, so --stop from another shell can restore it.
# Deleting the pods instead does nothing: KubeRay recreates them (9 Nov 2026).
teardown(){
    log "deleting the RayCluster (and the dashboard NodePort)"
    kubectl delete -f "$RAY_YAML" --ignore-not-found --wait=false >/dev/null
    [ "$LLM_DEPLOY" != none ] || return 0
    local d n
    for d in ${LLM_DEPLOY//,/ }; do
        n=$(kubectl -n "${d%%/*}" get deploy "${d#*/}" -o jsonpath='{.metadata.annotations.ray-ratchet-replicas}' 2>/dev/null || true)
        if [ -n "$n" ] && [ "$n" != 0 ]; then
            log "scaling $d back to $n"
            kubectl -n "${d%%/*}" scale deploy "${d#*/}" --replicas="$n" >/dev/null || true
            kubectl -n "${d%%/*}" annotate deploy "${d#*/}" ray-ratchet-replicas- >/dev/null 2>&1 || true
        fi
    done
}

# --stop: the end of a successful run, for a cluster a run left up (a job that
# did not succeed, KEEP_CLUSTER=1).  Like render_farm.sh --stop.
if [ "${1:-}" = "--stop" ]; then
    teardown
    [ "$POWER" = 1 ] && ./power-balanced.sh | grep -E "all hosts|problems" || true
    exit 0
fi

# Pre-flight: parse the arguments and print the plan HERE, before the sync,
# the power switch and the cluster.  A typo (--chorale, a name without its
# bwv prefix) used to surface only after all that, from the job on the head.
echo "== plan"
python3 ray_ratchet.py "$@" --dry_run | sed '/^dry run/d; s/^/    /' \
    || { echo "ray_ratchet.py rejected the arguments or found no score for a name (see above) — nothing started (./ray-ratchet.sh --help)" >&2; exit 2; }
echo

# 1. sync
if [ "$SKIP_SYNC" = 1 ]; then
    log "SKIP_SYNC=1 — the workers run whatever is on the PVC checkout now"
else
    ahead=$(git rev-list --count '@{u}..HEAD' 2>/dev/null || echo '?')
    [ "$ahead" = 0 ] || log "NOTE: $ahead local commit(s) not pushed — the workers will not run them"
    log "syncing the PVC checkout to origin/main"
    # Delete the previous sync Job AND wait for its pod to be gone: the
    # delete returns before the pod is killed, and a pod still mid-fetch from
    # a run started a minute earlier raced this one on refs/remotes/origin/main
    # ("cannot lock ref ... unable to update local ref", 20 Sep 2026).
    kubectl delete job grid-search-git-sync --ignore-not-found --wait=true >/dev/null 2>&1
    for i in $(seq 1 30); do
        [ -z "$(kubectl get pod -l app=grid-search-sync --no-headers 2>/dev/null)" ] && break
        sleep 2
    done
    kubectl apply -f k8s-git-sync-job.yaml >/dev/null
    kubectl wait --for=condition=complete --timeout=300s job/grid-search-git-sync >/dev/null \
        || { echo "git-sync did not complete: kubectl logs job/grid-search-git-sync" >&2; exit 1; }
    kubectl logs job/grid-search-git-sync --tail=2 | sed 's/^/    /'
fi

# 2. power, and the teardown that undoes everything on exit
cleanup(){
    rc=$?
    if [ "$KEEP_CLUSTER" = 1 ]; then
        log "KEEP_CLUSTER=1 — cluster left up:  ./ray-ratchet.sh --stop"
    else
        # The LLM goes back only once fs5's worker is going away; while the cluster
        # is kept up it still needs the room.
        teardown
    fi
    [ "$POWER" = 1 ] && ./power-balanced.sh | grep -E "all hosts|problems" || true
    exit $rc
}
trap cleanup EXIT
if [ "$POWER" = 1 ]; then
    CAP_W=$CAP_W ./power-save-all.sh | grep -E "all hosts|problems|FAILED|MISMATCH"
fi

if [ "$LLM_DEPLOY" != none ]; then
    for d in ${LLM_DEPLOY//,/ }; do
        n=$(kubectl -n "${d%%/*}" get deploy "${d#*/}" -o jsonpath='{.spec.replicas}' 2>/dev/null) || continue
        [ "${n:-0}" != 0 ] || continue
        log "scaling $d to 0 for the run (was $n) -- its node's worker needs the room"
        kubectl -n "${d%%/*}" annotate deploy "${d#*/}" ray-ratchet-replicas="$n" --overwrite >/dev/null
        kubectl -n "${d%%/*}" scale deploy "${d#*/}" --replicas=0 >/dev/null
    done
    for d in ${LLM_DEPLOY//,/ }; do
        kubectl -n "${d%%/*}" wait --for=delete pod -l "app=${d#*/}" --timeout=120s >/dev/null 2>&1 || true
    done
fi

# 3. the cluster
log "applying $RAY_YAML"
kubectl apply -f "$RAY_YAML" >/dev/null
want=$(kubectl get raycluster "$CLUSTER" -o jsonpath='{range .spec.workerGroupSpecs[*]}{.replicas}{"\n"}{end}' | awk '{s+=$1} END {print s}')
for i in $(seq 1 60); do
    ready=$(kubectl get pod -l "ray.io/cluster=$CLUSTER" -o jsonpath='{range .items[*]}{.status.containerStatuses[0].ready}{"\n"}{end}' 2>/dev/null | grep -c true || true)
    [ "$ready" -ge $((want + 1)) ] && break
    [ $((i % 6)) -eq 0 ] && log "  $ready/$((want + 1)) pods ready... $(kubectl get pod -l "ray.io/cluster=$CLUSTER" --no-headers 2>/dev/null | awk '{c[$3]++} END {for (k in c) printf "%s=%d ", k, c[k]}')"
    sleep 10
done
if [ "$ready" -lt $((want + 1)) ]; then
    echo "only $ready/$((want + 1)) pods ready after 10 minutes:" >&2
    kubectl get pod -l "ray.io/cluster=$CLUSTER" -o wide >&2
    echo "a Pending worker usually means its node has less free CPU/memory than k8s-ray-cluster.yaml assumes:" >&2
    echo "  kubectl describe pod <pod> | grep -A5 Events" >&2
    exit 1
fi
log "cluster up: 1 head + $want workers"
rayx ray status 2>/dev/null | sed -n '/Resources/,/Demands/p' | grep -E "CPU|memory" | sed 's/^/    /'
echo "    dashboard:  http://192.168.68.14:30265   grafana: http://192.168.68.14:30814 (search \"Ray:\")"
# Ready pods are not a ready job API: on 21 Nov 2026 the submit 2 s after "cluster up"
# got 500 from /api/version and the run tore itself down.  Wait for it (3 min at most).
for i in $(seq 1 36); do
    rayx curl -sf -o /dev/null "$DASH/api/version" 2>/dev/null && break
    [ "$i" -eq 1 ] && log "waiting for the dashboard's job API..."
    sleep 5
done

# 4. the job — on the head, detached from this shell
id="ratchet-$(date +%Y%m%d-%H%M%S)"
log "submitting $id: python ray_ratchet.py $*"
rayx ray job submit --address "$DASH" --submission-id "$id" --no-wait \
    -- bash -c "cd $REPO && exec python ray_ratchet.py $*" | grep -v '^$' | sed 's/^/    /'
echo
# The driver's output is also kept in a local file: the head pod's copy goes
# with the cluster, and it is the only place a task failure's reason is
# printed (the TSV records just "failed").  *.log is gitignored.
log "following the log (ctrl-c stops following, not the run; ./ray-ratchet.sh --attach resumes)"
log "driver log copy: $id.log"
set +e
kubectl exec "$(head_pod)" -c ray-head -- ray job logs --address "$DASH" -f "$id" | tee "$id.log"
# The job's state from the dashboard API, not the CLI: `ray job status`
# prints through its logger to stderr, decorated, and is awkward to parse.
status=$(rayx curl -s "$DASH/api/jobs/$id" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("status", "UNKNOWN"))' 2>/dev/null || echo UNKNOWN)
set -e
log "job $id: $status"
case "$status" in
    SUCCEEDED) ;;
    RUNNING|PENDING) KEEP_CLUSTER=1; log "still running — cluster left up; ./ray-ratchet.sh --attach";;
    *) log "job did not succeed ($status); cluster left up for a look:  ./ray-ratchet.sh --attach"
       KEEP_CLUSTER=1; exit 1;;
esac
