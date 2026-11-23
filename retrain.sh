#!/usr/bin/env bash
# Produce a checked Model A candidate for the deployment step.
set -euo pipefail
repo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
export PYTHONPATH="$repo_dir${PYTHONPATH:+:$PYTHONPATH}"
"${PYTHON:-python3}" -m scripts.model_a.retrain "$@"

# Deployment handoff: keep this three-argument form for local tests and CI.
# Kaushik can add an explicit deploy mode that activates the verified candidate.
