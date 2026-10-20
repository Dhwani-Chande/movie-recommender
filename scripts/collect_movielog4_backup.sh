#!/usr/bin/env bash
set -Eeuo pipefail

# Consume only new events. The Kafka topic has seven-day retention, so start this
# collector as soon as the tunnel is available and keep the raw files unchanged.
BROKER="${KAFKA_BROKER:-localhost:9092}"
TOPIC="${KAFKA_TOPIC:-movielog4}"
OUTPUT_DIR="${KAFKA_OUTPUT_DIR:-data/raw}"
GROUP="${KAFKA_GROUP:-team4-krishna-backup}"
RETRY_SECONDS="${KAFKA_RETRY_SECONDS:-5}"

mkdir -p "$OUTPUT_DIR"
trap 'printf "\nStopping backup collector.\n" >&2; exit 0' INT TERM

while true; do
    output_file="$OUTPUT_DIR/${TOPIC}-$(date -u +%Y-%m-%d-%H%M%S).csv"
    printf 'Consuming %s from %s into %s\n' "$TOPIC" "$BROKER" "$output_file" >&2

    if kcat -b "$BROKER" -G "$GROUP" "$TOPIC" -u >> "$output_file"; then
        printf 'kcat exited; retrying in %ss\n' "$RETRY_SECONDS" >&2
    else
        status=$?
        printf 'kcat failed with status %s; retrying in %ss\n' "$status" "$RETRY_SECONDS" >&2
    fi
    sleep "$RETRY_SECONDS"
done
