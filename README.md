# CS 544 Group Project - Team 4

Movie Recommendation System

CS 544 Machine Learning in Production, UIC, Fall 2026.

## Team

| Name | NetID | GitHub |
|---|---|---|
| Dhwani Auvnish Chande | dchan35 | [@Dhwani-Chande](https://github.com/Dhwani-Chande) |
| Kaushik Sanjay Prabhakar | kprab | [@kaushik-3009](https://github.com/kaushik-3009) |
| Lakshmi Sravya Rachakonda | lrach | [@Sravya1802](https://github.com/Sravya1802) |
| Krishna Riteshkumar Patel | kpate649 | [@krishna-2009](https://github.com/krishna-2009) |

Instructor: Saeid Tizpaz Niari ([@Tizpaz](https://github.com/Tizpaz)) - TA: Srivatsa Kamballa ([@Srivatsa03](https://github.com/Srivatsa03))

## Your Kafka stream

Your team's topic is **`movielog4`**.

Use that exact name. A zero-padded `movielog04` also exists on the broker, it is an empty
leftover from an earlier term, and reading it will look like the stream is broken.

The broker is bound to localhost on the course server, so open an SSH tunnel first:

```
ssh -o ServerAliveInterval=60 -L 9092:localhost:9092 <NetID>@cs544-f26.cs.uic.edu -NTf
kcat -b localhost:9092 -t movielog4 -C -o -10 -e
```

Close it with `lsof -ti:9092 | xargs kill -9`.

Every message is `<timestamp>,<userid>,<action>`:

```
2026-10-14T16:22:49,284590,GET /data/m/alien+1979/2.mpg
2026-10-14T16:23:11,671093,GET /rate/the+matrix+1999=4
```

The first form is a watch event, one line per streamed chunk. The second is a rating, and ratings
are rare, roughly one message in 3,000, so do not build a model that needs many of them per user.

Each team topic carries about 400 messages per minute, near 2.9M events a day.

**Retention is 7 days.** The stream is a rolling week, not a full history, and anything older is
gone. Start writing what you consume into your own store in week one.

## Milestone 1

Serve an ordered, comma-separated list of up to 20 movie IDs, highest recommendation first, on a
single line:

```
GET http://131.193.32.34:8082/recommend/<userid>
```

The grader waits at most **800ms** per request. When your answer parses, it comes back in your own
Kafka topic as `<time>,<userid>,recommendation request <server>, status 200, result:
<recommendations>, <responsetime>`.

## Your VM

```
ssh <NetID>@131.193.32.34
```

Ubuntu 24.04, 4 vCPU, 16 GB RAM, 50 GB disk. Log in with your NetID and password. Everyone on the
team has sudo, so install what you need. The simulator calls port **8082** on this machine, so that
is where your recommendation service has to listen.

The DNS name `team04.cs544.cs.uic.edu` is still being set up and does not resolve yet, so use the IP
address for now.

### Model B artifact

The trained Model B JSON is larger than GitHub's normal 100 MB file limit. Compress it before
committing:

```bash
gzip -c models/model_b.json > models/model_b.json.gz
```

`service.py` accepts either `models/model_b.json` or the compressed `models/model_b.json.gz`
artifact. The compressed artifact is the synchronized model copy used by the VM deployment.

### Shared Model B evaluation

Use Sravya's shared `data/split/` files for comparison with Model A. The evaluator computes
macro-averaged recall@20: it counts each user's unique test movies once, excludes movies already
seen by that user in training, and gives every evaluated user equal weight. On the VM, the files
are located at `~/project-team04/data/split/`.

```bash
cd ~/project-team04
source .venv/bin/activate
python scripts/train_model_b.py \
  --train data/split/train_watches.csv.gz \
  --output models/model_b.json
python scripts/evaluate_model_b.py \
  --train data/split/train_watches.csv.gz \
  --test data/split/test_watches.csv.gz \
  --model models/model_b.json
```

Full project description, including the later milestones:
https://github.com/mlip-cmu/s2024/blob/main/assignments/project.md

## Working here

Everyone on the team has push access. Keep all project code, experiments and reports in this
repository, since milestone grading reads it.
