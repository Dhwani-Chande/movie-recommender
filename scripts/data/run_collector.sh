#!/bin/bash
# Keep the movielog4 collector running: reopen the SSH tunnel if it is down and
# restart kcat whenever it exits (kcat quits on its own when the broker connection blips).
# The consumer group stores our position in Kafka, so a restart resumes where it stopped.
#
# Usage:  NETID=<your netid> nohup scripts/data/run_collector.sh <raw_log> >/dev/null 2>&1 &
# Stop:   pkill -f run_collector.sh; pkill -f "kcat.*team4-collector"
# Requires key-based SSH login to cs544-f26.cs.uic.edu.
set -u
NETID="${NETID:?set NETID to your UIC NetID}"
RAW="${1:?usage: run_collector.sh <raw_log>}"
LOG="${RAW%.*}.collector.log"
GROUP="${KAFKA_GROUP:-team4-collector}"

while true; do
  if ! nc -z -w3 localhost 9092 2>/dev/null; then
    pkill -f "9092:localhost:9092"
    echo "$(date -u +%FT%TZ) tunnel down, reopening" >> "$LOG"
    if ! ssh -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -o BatchMode=yes \
         -o ExitOnForwardFailure=yes -L 9092:localhost:9092 "$NETID@cs544-f26.cs.uic.edu" -NTf 2>> "$LOG"; then
      sleep 30
      continue
    fi
  fi
  echo "$(date -u +%FT%TZ) starting kcat" >> "$LOG"
  kcat -b localhost:9092 -G "$GROUP" -X auto.offset.reset=earliest -u movielog4 \
    < /dev/null >> "$RAW" 2>> "$LOG"
  echo "$(date -u +%FT%TZ) kcat exited ($?), restarting in 10s" >> "$LOG"
  sleep 10
done
