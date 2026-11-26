#!/usr/bin/env bash
# Retrain Model A on a newer snapshot and deploy it to the running container.
#
#   ./update_model.sh TRAIN_WATCHES TEST_WATCHES CANDIDATE_DIR [deploy options]
#
# Example, on the VM:
#   split=data/snapshots/data-20261123/split
#   ./update_model.sh "$split/train_watches.csv.gz" "$split/test_watches.csv.gz" data/candidates/data-20261123
#
# Step 1, retrain.sh, builds a checked candidate (model, metrics, manifest) and fails without
# publishing anything if training or evaluation fails. Step 2, scripts/serving/deploy.py, verifies the
# candidate, swaps it into the running service, confirms the new X-Model-SHA256 is live (or rolls
# back), and writes a record to results/deployments/. Extra arguments go to deploy.py, for example
# --url, --model-root or --timeout.
set -euo pipefail

if [ "$#" -lt 3 ]; then
  sed -n '2,7p' "$0" >&2
  exit 2
fi

repo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd "$repo_dir"
export PYTHONPATH="$repo_dir${PYTHONPATH:+:$PYTHONPATH}"
python="${PYTHON:-python3}"

train=$1 test=$2 candidate=$3
shift 3

echo "== retraining on $train"
PYTHON="$python" ./retrain.sh "$train" "$test" "$candidate"

echo "== deploying $candidate"
"$python" -m scripts.serving.deploy "$candidate" --timeout "${DEPLOY_TIMEOUT:-300}" "$@"
