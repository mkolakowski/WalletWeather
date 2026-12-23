#!/bin/sh
# Run the ai-tags benchmark (#417) against local models in Docker, CPU-only.
#
#   sh run.sh [--cpus 4] [--limit N] [--prompt v1|v2] [--no-think] MODEL...
#
# For each model: start Ollama (pinned image) capped at --cpus, pull the model,
# run bench.py in a stock python container on the same network, then read the
# Ollama container's peak memory and the model's licence. Results go to
# results/<arch>-<model>.json and one line per model to results/<arch>.jsonl.
# Models stay in the ww-ai-bench-models volume for a re-run; `sh run.sh --clean`
# removes it. Nothing here touches WalletWeather's own containers or data.
set -eu
cd "$(dirname "$0")"

OLLAMA_IMAGE=ollama/ollama:0.40.25
PYTHON_IMAGE=python:3.12-slim
NET=ww-ai-bench
VOL=ww-ai-bench-models
CTR=ww-ai-bench-ollama
cpus=4 limit=0 think="" prompt=v1

if [ "${1:-}" = --clean ]; then
    docker rm -f "$CTR" >/dev/null 2>&1 || true
    docker network rm "$NET" >/dev/null 2>&1 || true
    docker volume rm "$VOL" >/dev/null 2>&1 || true
    echo "run.sh: removed the benchmark's container, network and models"; exit 0
fi
while [ $# -gt 0 ]; do
    case $1 in
        --cpus) cpus=$2; shift ;;
        --limit) limit=$2; shift ;;
        --no-think) think=--no-think ;;
        --prompt) prompt=$2; shift ;;
        -*) echo "run.sh: don't know $1" >&2; exit 64 ;;
        *) break ;;
    esac
    shift
done
[ $# -gt 0 ] || { echo "usage: sh run.sh [--cpus 4] [--limit N] [--no-think] MODEL..." >&2; exit 64; }

arch=$(uname -m); [ "$arch" = aarch64 ] && arch=arm64; [ "$arch" = x86_64 ] && arch=amd64
mkdir -p results
docker network inspect "$NET" >/dev/null 2>&1 || docker network create "$NET" >/dev/null

for model in "$@"; do
    slug=$(echo "$model" | tr ':/' '--'); [ "$prompt" = v1 ] || slug="$slug-$prompt"
    echo "== $model on $arch, $cpus CPUs"
    # A fresh container per model, so its peak memory is that model's alone.
    docker rm -f "$CTR" >/dev/null 2>&1 || true
    docker run -d --name "$CTR" --network "$NET" --cpus "$cpus" \
        -e OLLAMA_NUM_PARALLEL=1 -e OLLAMA_KEEP_ALIVE=30m \
        -v "$VOL":/root/.ollama "$OLLAMA_IMAGE" >/dev/null
    until docker exec "$CTR" ollama list >/dev/null 2>&1; do sleep 1; done
    docker exec "$CTR" ollama pull "$model" >/dev/null 2>&1 || { echo "run.sh: can't pull $model, skipped"; continue; }
    size=$(docker exec "$CTR" ollama list | awk -v m="$model" '$1==m || $1==m":latest" {print $3 $4}')
    licence=$(docker exec "$CTR" ollama show --license "$model" 2>/dev/null | grep -m1 -v '^[[:space:]]*$' | sed 's/^[[:space:]]*//' | cut -c1-80 || true)

    docker run --rm --network "$NET" -v "$PWD":/bench -w /bench "$PYTHON_IMAGE" \
        python3 bench.py --base-url "http://$CTR:11434/v1" --model "$model" \
        --limit "$limit" --prompt "$prompt" $think --label "$arch, $cpus CPUs" --out "results/$arch-$slug.json" \
        2>"results/$arch-$slug.log" | tail -1 > results/.last

    peak=$(docker exec "$CTR" cat /sys/fs/cgroup/memory.peak 2>/dev/null || echo 0)
    docker run --rm -v "$PWD":/bench -w /bench "$PYTHON_IMAGE" python3 -c '
import json, sys
s = json.load(open("results/.last"))
s.update(peak_memory_gb=round(int(sys.argv[1]) / 2**30, 2), model_size=sys.argv[2], licence=sys.argv[3])
print(json.dumps(s))' "$peak" "$size" "$licence" >> "results/$arch.jsonl"
    tail -1 "results/$arch.jsonl"
done
docker rm -f "$CTR" >/dev/null 2>&1 || true
rm -f results/.last
