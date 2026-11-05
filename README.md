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

### What Milestone 1 is graded on

**100 points.** Two of them catch teams out every year, so plan for them now:

- **At least 2,000 successful requests** in the 24 hours before or after you submit. Successful means
  a well-formed answer inside the time limit, counted from the `status 200` lines in your own topic.
  A service that only goes up the night before will not clear this.
- **At least 10% of answers must be personalized**, meaning not the same list for every user. Returning
  one popularity ranking to everybody scores zero on that line even though every request returns 200.

The report also needs a comparison of **at least two different models** across four qualities,
accuracy, training cost, inference cost, and model size, each defined as metric, data, and
operationalization, with an argument for which one you would put in production.

Keep **meeting notes** from the start. The notes have to say who was doing what, by when. Notes
without a due date on each task lose the full 10 points for that section, however well written.

The full breakdown:

| Points | What |
|---|---|
| 10 | The data used and the learning technique selected are described, with an explanation of why the approach suits the problem |
| 10 | A link to the implementation of the learning step, matching the description |
| 20 | Metrics for all four qualities, each in the three steps of metric, data and operationalization, with results reported for every candidate compared |
| 10 | An argument for which of the compared models should go to production, referring to the measurements |
| 10 | The prediction service described, including how a ranking is computed from the model |
| 10 | A link to the implementation of the prediction service, matching the description |
| 10 | Team organization: communication channels, processes, and meeting notes that say who was doing what by when |
| 10 | At least 2,000 recommendation requests answered successfully in the 24-hour window |
| 10 | At least 10% of answers in that window personalized |
| **100** | |

The last two rows are measured from `movielog4` rather than from the report.

## Working here

Everyone on the team has push access. Keep all project code, experiments and reports in this
repository, since milestone grading reads it.
