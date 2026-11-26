# Second machine: the same container on a laptop (26 Nov 2026)

The service image was built and run on a second machine, a team member's laptop, with no changes to
the code or configuration. It served the same model as the VM, and all 200 users we checked got
identical answers from both machines.

| | Team VM (production) | Laptop (second machine) |
|---|---|---|
| CPU architecture | x86-64 | arm64 (Apple Silicon) |
| OS | Linux | macOS 27, Docker 29.8.2 via OrbStack 2.2.5 (Linux VM, 2.5 GiB memory) |
| Code | `kaushik/m2-service` | same branch, commit `0be8948` |
| How it was started | `docker compose up -d` | `docker compose build && docker compose up -d` |
| Model (`X-Model-SHA256`) | `042a38ac…2b284d78` (Nov 23 model) | same file, copied from the VM's `deploy/models/current` |

The image was built on the laptop for arm64 from the same `Dockerfile`; nothing in it is tied to the
VM.

## What we checked (02:50 UTC)

- The container reported healthy 29 s after start. Both gunicorn workers loaded the model:
  ```
  [2026-11-26 02:50:18 +0000] [1] [INFO] Listening at: http://0.0.0.0:8082 (1)
  2026-11-26 02:50:47 INFO service model_loaded sha256=042a38ac…2b284d78 users=604306 load_ms=28599.034
  2026-11-26 02:50:47 INFO service model_loaded sha256=042a38ac…2b284d78 users=604306 load_ms=28604.574
  ```
- `/recommend/1` returned 200 with 20 movies and the same model hash on both machines
  ([laptop and VM side by side](screenshots/second_machine_terminal.png)).
- `/recommend/abc` returned 400.
- 200 user IDs drawn at random (seed 544) from 1–700,000 were sent to both machines
  ([results](second_machine_20261126.json)): 200 of 200 answers were identical, all with status 200, 20
  movies and one model hash. The laptop answered in 4.3 ms (median), 6.0 ms (95th percentile).

## Memory

With Docker's default 2 GiB on the laptop, the first start hit the memory limit: both workers load
the model at the same time, and the system killed one of them. Gunicorn started a replacement and
the service became healthy after 36 s. After we raised the limit to 2.5 GiB the start was clean. The
running service uses about 1.7 GiB. The VM has 16 GB.
