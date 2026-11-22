#!/bin/bash
# Profile movielog4 at regular intervals across Kafka's 7-day retention, then tabulate
# every window against the reference profile.
#
# Usage: scripts/data/quality_history.sh <out_dir> [hours_between=6] [messages_per_window=100000]
#   Needs the Kafka (9092) and, unless API is empty, the metadata API (8085) tunnels.
#   Environment: PYTHON (python3), KAFKA_BROKER (localhost:9092), KAFKA_TOPIC (movielog4),
#                API (http://localhost:8085; empty skips API checks), SAMPLE (100 users and movies per window),
#                CATALOG (training snapshot watches.csv.gz, optional),
#                REFERENCE (results/data_quality/reference_profile.json)
# Windows already profiled in <out_dir> are skipped, so a rerun only adds new ones.
set -euo pipefail

cd "$(dirname "$0")/../.."
OUT="${1:?usage: quality_history.sh <out_dir> [hours_between] [messages_per_window]}"
STEP_HOURS="${2:-6}"
MESSAGES="${3:-100000}"
PYTHON="${PYTHON:-python3}"
BROKER="${KAFKA_BROKER:-localhost:9092}"
TOPIC="${KAFKA_TOPIC:-movielog4}"
API="${API-http://localhost:8085}"
SAMPLE="${SAMPLE:-100}"
REFERENCE="${REFERENCE:-results/data_quality/reference_profile.json}"
mkdir -p "$OUT"

utc() { "$PYTHON" -c "import sys,datetime; print(datetime.datetime.fromtimestamp(int(sys.argv[1]) / 1000, datetime.timezone.utc).strftime(sys.argv[2]))" "$@"; }

oldest_ms=$(kcat -b "$BROKER" -t "$TOPIC" -C -o beginning -c 1 -e -q -f '%T\n')
now_ms=$(( $(date +%s) * 1000 ))
step_ms=$(( STEP_HOURS * 3600 * 1000 ))
start_ms=$(( (oldest_ms / step_ms + 1) * step_ms ))  # first aligned boundary still in retention

api_args=()
[ -n "$API" ] && api_args=(--api "$API" --sample-users "$SAMPLE" --sample-movies "$SAMPLE")
catalog_args=()
[ -n "${CATALOG:-}" ] && catalog_args=(--catalog "$CATALOG")

for (( t = start_ms; t + 600000 < now_ms; t += step_ms )); do
  name="$(utc "$t" %Y%m%dT%H%MZ)"
  profile="$OUT/profile_$name.json"
  if [ -s "$profile" ]; then continue; fi
  echo "$(date -u +%FT%TZ) profiling $MESSAGES messages from $name" >&2
  kcat -b "$BROKER" -t "$TOPIC" -C -o "s@$t" -c "$MESSAGES" -e -q \
    | "$PYTHON" -m scripts.data.check_quality profile - ${api_args[@]+"${api_args[@]}"} ${catalog_args[@]+"${catalog_args[@]}"} \
        --label "movielog4, $MESSAGES messages from $(utc "$t" %Y-%m-%dT%H:%MZ)" --out "$profile.tmp"
  mv "$profile.tmp" "$profile"
done

"$PYTHON" -m scripts.data.check_quality summarize --reference "$REFERENCE" "$OUT"/profile_*.json \
  --out "$OUT/summary.md" --json "$OUT/summary.json"
