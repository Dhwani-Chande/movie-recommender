# Container deployment, model updates and CI

- Image: [`Dockerfile`](../../Dockerfile), [`.dockerignore`](../../.dockerignore)
- Service definition: [`compose.yaml`](../../compose.yaml)
- Model deployment: [`scripts/serving/deploy.py`](../../scripts/serving/deploy.py), tests in
  [`tests/test_deploy.py`](../../tests/test_deploy.py)
- CI: [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml)

## Image

`python:3.12-slim` with only the serving packages from
[`requirements-serve.txt`](../../requirements-serve.txt) (Flask, gunicorn, and the LLM client used
by cold start). Training data, tests, results, the Model B/C artifacts and `.env` are excluded.
`scripts/` and `models/` are copied whole, so the cold-start package and its genre catalog are in
the image as soon as they are in the repository. The container runs gunicorn as PID 1 under a
non-root user and has a health check on `/health`.

The model is not taken from the image in production. `compose.yaml` mounts a model root
(`MODEL_ROOT`, default `./deploy/models`, ignored by Git) at `/models`, and sets
`MODEL_PATH=/models/current/model_a.json.gz`. `GROQ_API_KEY` for cold start comes from `.env` on the
host through `env_file`; it is never copied into the image.

## First start on the VM

Install Docker Engine and the compose plugin (standard Docker apt repository for Ubuntu 24.04), then
`sudo usermod -aG docker $USER` and log in again. Stop the old systemd service so port 8082 is free:

```bash
systemctl --user disable --now movie-recommendations.service
```

Install the first model and start the container:

```bash
python3 -m scripts.serving.deploy --install-only models/model_a/model_a_20261024.json.gz
docker compose up -d --build
curl -i http://localhost:8082/recommend/1
```

`docker compose logs -f recommender` shows the request log (endpoint, status, latency, fallback; no
user IDs).

## Updating the model without rebuilding

```bash
python3 -m scripts.serving.deploy data/candidates/data-20261123
```

The argument is a candidate directory from `retrain.sh` (`model_a.json.gz` with `manifest.json`) or a
single model file. The script:

1. checks the model's SHA-256 against the manifest and loads it with the service's own loader, so a
   corrupt or invalid artifact is rejected before anything changes;
2. copies it to `deploy/models/releases/<UTC time>-<sha prefix>/`;
3. atomically repoints the `current` symlink (relative, so it also resolves inside the container);
4. runs `docker compose kill -s HUP recommender`. Gunicorn starts new workers, which load the model
   `current` now points to, and retires the old workers;
5. polls `/health` until 10 responses in a row carry the new `X-Model-SHA256` header, then sends a
   probe request.

If the new hash does not appear within `--timeout` seconds (default 120), `current` is pointed back
at the previous release and the service is reloaded again. Each run writes a record to
`results/deployments/deploy_<time>.json` with the hash before and after, the release names and the
probe response. These records are the evidence that an updated model reached the running service.

### Measured behavior

On the VM (test container on port 18082, swapping the October 23 and 24 models while sending
requests continuously): every swap was confirmed by hash, and 0 of 2,366 requests failed. Workers
take about 16–17 s to load the October model, and gunicorn retires the old workers as soon as the new
ones start, so requests arriving in that window wait for the load (worst observed 17.5 s). This is a
short interruption rather than true zero downtime. A blue/green setup (second container, switch the
port once it is healthy) would remove it.

**Production update, 25 November 2026.** The November 23 Model A candidate (retrained with
`retrain.sh` on the `data-20261123` split; 604,306 users; Macro Recall@20 0.4899) was deployed to the
live service with `python -m scripts.serving.deploy <candidate>`. The live `X-Model-SHA256` changed
from `d43c384c…` (October 24 model) to `042a38ac…` at 22:23:27 UTC, and the probe request returned 20
movies with the new hash. The record is
[`results/deployments/deploy_20261125T222240Z.json`](../../results/deployments/deploy_20261125T222240Z.json).
The larger model takes 44 s to load, which is how long requests were held during this swap. In the
three minutes after it, all 1,504 simulator requests returned 200 (median handling time 0.05 ms,
max 4 ms), and the container used 2.2 GB of memory.

The switch of port 8082 from the old systemd service to the container on 25 November 2026 took 21 s
(22:10:35–22:10:56 UTC). The old unit is disabled but kept; to roll back, run `docker compose down`
and `systemctl --user enable --now movie-recommendations.service`.

### Retrain and deploy in one command

[`update_model.sh`](../../update_model.sh) runs both steps: `retrain.sh` (on the model-pipeline
branch) builds and checks a candidate from a newer snapshot, then `deploy.py` swaps it into the
running service. If retraining fails, nothing is deployed; if the new model does not go live, the
previous one is restored.

```bash
split=data/snapshots/data-20261123/split
./update_model.sh "$split/train_watches.csv.gz" "$split/test_watches.csv.gz" data/candidates/data-20261123
```

Tested on the VM against a separate container on port 18082 with a 150,000-row slice of the
November 23 split: the candidate was built (Macro Recall@20 0.468 on the slice), deployed, and
confirmed live by its hash.

## Serving from a second machine

The same setup runs unchanged on any machine with Docker. On 26 November we ran it on a team
member's laptop (arm64, Docker through OrbStack):

1. Copy the model the VM serves into the laptop's `deploy/models/` (`scp` the files in
   `deploy/models/current/` into `deploy/models/releases/<name>/`, then
   `ln -sfn releases/<name> deploy/models/current`).
2. `docker compose build && docker compose up -d`. Docker needs about 2.5 GiB of memory, because
   both workers load the model at the same time.
3. Send the same requests to `localhost:8082` and to `131.193.32.34:8082` and compare the answers
   and `X-Model-SHA256` headers.

All 200 random users got identical answers from both machines
([evidence and screenshot](../../results/deployments/second_machine_20261126.md)).

We could not route the VM's own port 8082 to the laptop: the VM's SSH server disables port
forwarding (`AllowTcpForwarding no`), and the laptop sits behind a home router the VM cannot reach.

## Continuous integration

The workflow runs on every push and pull request on GitHub-hosted `ubuntu-24.04` runners with
Python 3.12, the same version as the container. The `test` job installs the dependencies in a fresh
virtual environment and runs the whole pytest suite with line and branch coverage of `scripts/` and
`service.py`. It uploads a JUnit report and an XML and HTML coverage report as the
`test-and-coverage-reports` artifact, and writes the pass counts and coverage table to the run
summary. The `container` job builds the image from the Dockerfile, starts it, and checks that it
returns a 64-character model hash header, 20 movies for a user, and a 400 for an invalid user ID.

The course recommends a self-hosted runner on the VM. Registering one needs a repository admin, which
team members are not, so the workflow uses GitHub's runners. To switch once an admin has registered a
runner on the VM (Settings → Actions → Runners → New self-hosted runner; install it as a service with
`sudo ./svc.sh install && sudo ./svc.sh start`), change both `runs-on` lines to
`[self-hosted, linux]`. The VM already has Docker and `python3-venv`, and the container job uses port
18082 so it cannot collide with production.
