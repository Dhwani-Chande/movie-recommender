# M2 report sections: Kaushik (draft to paste into `m2_report.md`)

Placeholders in [brackets] need filling once the branches are merged and CI has run on GitHub.

## Containerization and deployment

The inference service runs in Docker on the team VM at `131.193.32.34:8082`. The
[Dockerfile](https://github.com/uic-cs544-f2026/project-team04/blob/main/Dockerfile) builds a
`python:3.12-slim` image with only the serving packages, the service code, and the cold-start package
and genre catalog. It runs gunicorn as a non-root user with a health check; data, tests and `.env`
stay out of the image.
[compose.yaml](https://github.com/uic-cs544-f2026/project-team04/blob/main/compose.yaml) restarts the
container automatically, passes the Groq key from the host's `.env`, and mounts the models read-only,
so a new model needs no rebuild. On 25 November we moved port 8082 from the M1 systemd service to the
container (21 s downtime); the old unit is kept for rollback.

Unknown users get the cold-start ranking once their self-description has been analyzed, otherwise the
popularity fallback. We found no source of descriptions in the course setup. `/user/<id>` for five
new users returned only age, occupation and gender. The stream had no other event types across 3.3M
messages (Nov 15–23). Our service received only `/recommend` and `/health` requests. We deliberately
expose no public endpoint for descriptions, since anyone could use it to run up LLM cost. A future
source only needs to call `ColdStartStore.add_description`.

On a second machine (an arm64 laptop running Docker through OrbStack), the same `docker compose up`
built and started the service with the VM's model. All 200 random users we sent to both machines got
identical answers
([evidence](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/deployments/second_machine_20261126.md)).

Details: [docs/serving/docker.md](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/serving/docker.md).

## Automated model updates (deployment half; follows Krishna's retraining paragraph)

[update_model.sh](https://github.com/uic-cs544-f2026/project-team04/blob/main/update_model.sh) runs
`retrain.sh` on a newer snapshot and then
[deploy.py](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/serving/deploy.py).
The deploy step checks the model's SHA-256 against the candidate manifest and loads it with the
service's own loader, then copies it to a new release directory and atomically repoints the
`current` symlink. It sends gunicorn `HUP`, so new workers start on the new model and the old ones
are retired. It then waits until ten consecutive responses carry the new `X-Model-SHA256` header. If
the new model never goes live, it restores the previous release.

On 25 November we deployed the November 23 candidate to the running service. The live hash changed
from `d43c384c…` (October 24 model) to `042a38ac…` at 22:23:27 UTC, and a probe request returned 20
movies with the new hash
([record](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/deployments/deploy_20261125T222240Z.json)).
The swap is not zero-downtime: requests wait while new workers load the model (44 s for 604,306 users).
In repeated swaps on a test container, 0 of 2,366 requests failed. Blue/green containers would
remove the wait.

## Continuous integration

[GitHub Actions](https://github.com/uic-cs544-f2026/project-team04/actions) runs
[ci.yml](https://github.com/uic-cs544-f2026/project-team04/blob/main/.github/workflows/ci.yml) on every
push and pull request. The `test` job installs the dependencies in a fresh Python 3.12 environment
and runs the whole pytest suite with line and branch coverage of `scripts/` and `service.py`. It
publishes a JUnit report and XML/HTML coverage reports as the `test-and-coverage-reports` artifact,
with the pass counts and coverage table on the run summary. The `container` job builds the image from
the Dockerfile, starts it and checks for the model-hash header, 20 movies for a user, and a 400 for
an invalid user ID. A failing test or a broken image fails the run.

We use GitHub-hosted runners. The course recommends a self-hosted runner on the VM, but registering
one requires repository admin rights, which team members do not have. The workflow switches to
`[self-hosted, linux]` by changing one line; the VM already has Docker and Python 3.12. Latest run:
[link]. The mentor can see runs with their existing repository access.

## Pipeline implementation and testing (serving part)

The service tests ([test_service.py](https://github.com/uic-cs544-f2026/project-team04/blob/main/tests/test_service.py))
cover response order and format, the popularity fallback, invalid user IDs, limits, gzip artifacts,
corrupt or invalid models, the model-hash header and that logs contain no user IDs (`service.py`
98% line coverage). The deployment tests ([test_deploy.py](https://github.com/uic-cs544-f2026/project-team04/blob/main/tests/test_deploy.py))
use a fake service that reloads like gunicorn. They cover a successful swap, a model that never goes
live (rollback), a manifest hash mismatch, an artifact the service cannot load, the first install, and
health-check timeouts during a reload (`deploy.py` 93%). Coverage for the whole suite: [percentage
from the CI run, link to the artifact].
