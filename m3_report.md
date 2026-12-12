# Milestone 3 Report, Team 4

Lakshmi Sravya Rachakonda, Dhwani Auvnish Chande, Krishna Patel, Kaushik Prabhakar. All times are UTC unless noted.

## Model updates and availability

We retrain with [`retrain.sh`](https://github.com/uic-cs544-f2026/project-team04/blob/main/retrain.sh), which writes a model and a [manifest](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/m3/provenance.md) of its code and data. [`m3_switch.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/serving/m3_switch.py) then deploys it without downtime: Nginx sits in front of [two model containers](https://github.com/uic-cs544-f2026/project-team04/blob/main/compose.m3.yaml), blue and green, and keeps sending traffic to the old one while the new one loads. Traffic moves only after the new container returns five valid lists, each under 800 ms and with the expected model hash. If the public check then fails, traffic goes back to the old container.

In a [local rehearsal](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/switch_rehearsal_20261209.json) of one switch and one rollback, all 587 test requests were answered correctly in time (slowest: 422 ms). In Milestone 2, the same kind of update held requests for 44 seconds.

**Production updates.** We made three updates on the VM, all within 72 hours of submitting. Each model was trained on newer data than the one before it ([records](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/updates_20261212.json)).

| Update | Switched at (Chicago time) | Trained on data through (Chicago time) | Model hash | Failed requests | Slowest request |
| --- | --- | --- | --- | ---: | ---: |
| 1 | December 11, 4:25 AM | December 8, 8:00 AM | `5efea6c6…` | 7 of 1,715 | 604 ms |
| 2 | December 11, 6:17 PM | December 10, 10:00 PM | `a8c03258…` | 15 of 3,710 | 608 ms |
| 3 | December 11, 8:23 PM | December 11, 6:00 PM | `6cbdbfb4…` | 0 of 3,084 | 180 ms |

The last two columns come from Kafka and cover one minute before each switch to five minutes after. The linked records use UTC, which is six hours ahead.

The failures in updates 1 and 2 were 504 errors in the minutes after the switch. The likely cause is Python's garbage collector. Its first full pass over the loaded model paused a worker for about 1.3 seconds in our test, and Nginx gives up after 600 ms. [`gunicorn.conf.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/gunicorn.conf.py) now excludes the model from garbage collection. We have deployed twice since then, the [mitigation](#mitigation) and update 3, and no requests failed around either switch.

Moving port 8082 from the Milestone 2 container to Nginx took the service down for about four seconds, and setting up the experiment on December 11 restarted the live container three times, for about a minute each. Both are included in the availability below.

**Availability.** In the 72 hours to 10:20 PM Chicago time on December 11, we answered **99.94%** of the simulator's 1,982,318 requests correctly and on time, with at least one such answer in all 4,320 minutes. The 95th-percentile response time was 102 ms ([results](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/availability_20261212.json), [code](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/m3/availability.py)). An earlier window, to December 10, 14:40, gave [99.93%](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/availability_20261210.json).

## Monitoring

[`monitor.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/m3/monitor.py) reads our Kafka topic continuously and refreshes a dashboard every 30 seconds ([setup](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/m3/monitoring.md)).

| What we monitor | How |
| --- | --- |
| Availability | Requests in the last five minutes that the simulator logged as a valid list in under 800 ms, out of all requests it made. This counts failures our own server never sees. |
| Online accuracy | The Milestone 2 metric: a request is a hit if the user starts a recommended movie within 24 hours. Shown for the most recent hour with a full 24 hours of follow-up. Rewatches don't count, so we load the users' full watch history first. |
| Cost | VM cost per 1,000 requests, plus LLM tokens at the provider's prices. Live requests never call the LLM, because there are no self descriptions. The only LLM use was about 600 calls to prepare the cold-start experiment, all on Groq's free tier. |
| Data drift | PSI over the last six hours against the Milestone 1 reference, for ratings, request status and event types. |

**Alerts** go to a webhook when one of these happens:

* **Fewer than 95% of requests succeed for five minutes.** The requirement is 70%, so this leaves time to act. In November we averaged 96.4% even with a connection bug we have since fixed, so 95% should rarely fire without cause.
* **No new Kafka data for five minutes.** Without it we can't tell whether the service is up.
* **The standby container stops responding.** The service is still up, but we could not roll back.

Alerts appear as notifications on Sravya's computer.

**Access.** The dashboard runs on our VM at [http://131.193.32.34:18090](http://131.193.32.34:18090), with the raw numbers at [`/metrics.json`](http://131.193.32.34:18090/metrics.json), and needs no login. It reads Kafka through the course server. Until late on December 11, Chicago time, it ran on Sravya's computer, which is where the screenshots below come from.

**A real alert.** At 17:38 on December 10 the stale-data alert fired on its own. The dashboard's feed kept dropping while Sravya's computer slept, and each time it resumed it re-read every message, including the later watch chunks it never uses, so it could not catch up. It stayed about a day behind until the evening of December 11, Chicago time, when we made the resumed feed skip those chunks too; it then caught up at about 80 times real time. The service itself was not affected (see Availability). We then moved the dashboard to the VM, where it restarts on its own after a crash or reboot.

![Live dashboard, December 10](results/m3/monitor_live_20261210.png)

The live dashboard on December 10. Request status shows the most drift (0.193), but it's an improvement: 2.7% of requests failed in the reference period, and almost none do now.

![Live dashboard, evening of December 11](results/m3/monitor_live_20261212.png)

The same dashboard at 8:18 PM Chicago time on December 11 (02:18 UTC in the image), after it caught up. Event kind now shows a large drift (3.2), because the feed now skips the later watch chunks that the reference period still counts. The LLM count is zero because the dashboard counts only the service's own LLM calls; the experiment's calls were made separately.

## Experiment

**Question.** Does our cold-start solution recommend better movies to new users than the popularity list?

**How we split users.** Only users the model has no list for are included. A keyed hash of the user ID [assigns each one](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/m3/cohort.py) to a group, half to each, so a user always stays in the same group. The control group gets the popularity list. The treatment group gets popular movies from up to three genres picked by the LLM. If it picks none, the user gets the popularity list but still counts as treatment. Both groups use the same model version throughout.

**How we measure quality.** For each user we take the first recommendation in the experiment and check whether they start one of the recommended movies within 10 hours. [The analysis](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/m3/experiment.py) matches our service log to the simulator's record in Kafka and drops any answer it can't match to exactly one request.

**Statistical test.** Each user counts once and the outcome is yes or no, so we compare two independent proportions with a two-sided Fisher's exact test, which holds for any group size. We also report the difference with a 95% interval. In November, 75.5% of users with at most one earlier movie had a hit, so detecting a five-point difference needs about 1,200 users per group (80% power).

**No self descriptions.** The user API returns only age, occupation and gender, as the course staff confirmed.

**What the treatment group used.** Each user's profile became one line, like "I am 24 years old and work as a college/grad student". Gender was left out. Our M2 prompt replies with no genres when a description says nothing about taste, so for this test we [changed it](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/m3/prepare_throttled.py) to pick genres likely to suit that age and occupation. The Fairness section treats both as sensitive, so we used this prompt only for the experiment.

**Enrollment.** We prepared 1,100 users, 553 in control and 547 in treatment, and all 547 got genres from gpt-oss-20b. Enrollment ran on December 11 from 5:40 to 11:40 AM Chicago time on model `5efea6c6`, with one restart of about a minute at 5:53. We shortened the follow-up from 24 hours to 10. One manual test request had no record in Kafka, so the analysis dropped it.

**Results.** 6 control and 11 treatment users were exposed and scored. Hit rate: control 66.7% (4 of 6), treatment 81.8% (9 of 11), a difference of +15.2 points (95% CI −22.7 to 54.1), Fisher p = 0.58 ([result](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/experiment_20261211.json)).

![Experiment result](results/m3/experiment_result_20261211.png)

**What we learned.**
* We had to choose users ahead of time, from the previous day's traffic, and most never came back. In one three-hour period only 32 of 3,679 new users made a second request. A model deployed at 4:24 AM Chicago time also learned 839 of our 1,100 users, which left 261 eligible.
* The test reached 17 users, and a five-point difference needs about 1,200 per group. The result is inconclusive.
* Groq's free tier allows 8,000 tokens a minute and 1,000 requests a day. Our first run hit the limit within seconds, so we added pauses and retries.
* Genres have to be ready on a user's very first request. Calling the LLM live for about 20 new users a minute is over the free limit. Age and occupation form only a few hundred combinations, so computing genres once per combination would stay within it.

## Provenance

With provenance enabled, every recommendation gets an ID, returned in the `X-Recommendation-ID` header, and a [log entry](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/m3/provenance.py). The entry holds the time, a keyed hash of the user ID, a hash of the list, which path produced it (model, cold start or popularity), and hashes of the model and its manifest. From there:

| Question | Answered by |
| --- | --- |
| Which model made it? | The model's SHA-256 in the log entry |
| Which pipeline code trained that model? | The Git commit in the manifest, plus a checksum of each training file. [`--require-committed`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/model_a/retrain.py) stops a production model from being trained on uncommitted code. |
| Which data was it trained on? | The snapshot name and the SHA-256 of both data files in the manifest |

We log hashes instead of user IDs and lists so the log does not expose what a person watches.

**Example.** Recommendation `35b498fd…` was served in production at 10:26:00 UTC on December 11, which is 4:26 AM Chicago time. Looking up its ID in the log, and then the manifest the log entry points to, gives ([full trace](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/provenance_production_20261211.json)):

| Question | Answer |
| --- | --- |
| Model | `5efea6c6…`, deployed in update 1. The list came from the user's own ranking, not the popularity fallback. |
| Pipeline code | Commit [`376b13f`](https://github.com/uic-cs544-f2026/project-team04/commit/376b13f274f53e2eeff50a554517fe88e71b204d) |
| Training data | Snapshot `data-20261208-1400Z`, training file `8551e560…`. Its newest watch is from December 8, 13:59:57. |

Kafka keeps only seven days of messages, so this snapshot has no watches between November 23, 19:37 and December 4, 03:40.

## Incident response

Our [plan](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/m3/incident_response.md) covers who responds, how we communicate, and how we recover:

* **Notice:** one of the alerts above fires.
* **Who acts:** Kaushik restores the service. Sravya checks the data collector and dashboard. Dhwani is backup, and takes over if nobody acknowledges within five minutes.
* **Communicate:** the responder posts the start time, impact and current model in the team channel.
* **Recover:** stop any deployment in progress. Restart the standby if only that is down, or roll back if the live model is bad.
* **Close:** confirm in Kafka that requests succeed again, then post what happened.

**Drill.** On December 10 we cut the live dashboard off from Kafka on purpose, leaving the service alone ([record](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/drill_20261210.json)). Monitoring noticed, alerted Sravya, and showed when it was fixed:

```
15:31:44  feed stopped on purpose
15:37:05  alert on Sravya's computer: "Team 4 M3 firing: kafka_telemetry_stale"
15:37:08  feed restarted
15:38:05  alert on Sravya's computer: "Team 4 M3 recovered: kafka_telemetry_stale"
```

![Dashboard during the drill](results/m3/drill_alert_20261210.png)

The alert took just over five minutes, as designed. We also [rehearsed losing the standby container](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/incident_rehearsal_20261209.json) on a local copy: the alert came within a second, and the live container kept answering.

## Fairness

### Process

We followed the data from collection to the served list and asked at each step who could end up with worse recommendations ([notes](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/m3/fairness.md)).

| Step | What could go wrong | Who is affected |
| --- | --- | --- |
| Collection | Most users are similar. Of 3,300 user lookups from our [data quality history](https://github.com/uic-cs544-f2026/project-team04/tree/main/results/data_quality/history), 83% were men and 83% were aged 25 to 34. Under 4% were 50 or older. | Women and older users, whose tastes count for less |
| Training | Popularity is 75% of Model A's score, so majority taste dominates. | Anyone with unusual taste |
| Retraining | Users who joined after the last training run have no list of their own. | Users who are new to the model |
| Serving | Extra work for one group could push its answers past 800 ms. | New users, if cold start were slow |

**Harms.** A poor list costs a user little, and recommending a movie to one person doesn't take it from another. The main harm is unequal quality: the service works well for some groups and poorly for others.

**Protected attributes.** The user API gives age and gender. Model A uses neither, but it can still treat groups differently through what they watch. Occupation can stand in for income, so we treat it as sensitive too.

**Goals that conflict.**
* *Equal treatment and relevance.* Giving everyone the same list is perfectly equal, but ignores what people like.
* *Average and group accuracy.* Retraining for the best average can leave a small group behind unnoticed, which is why we measure groups separately.
* *Cold start and neutrality.* With no self descriptions, age and gender are among the few facts we have about a new user. Choosing genres from them would turn protected attributes into model inputs and could reinforce stereotypes.

### Requirements

| Requirement | Measure | If it isn't met |
| --- | --- | --- |
| **1. Recommendations work equally well for every group.** | The 24-hour hit rate differs by at most 5 points between groups, by past activity and by age. | Retrain more often so active users get their own lists, and test ranking changes on the worse-off group before release. |
| **2. Every group gets an answer in time.** | The share of users whose first request is answered in under 800 ms differs by at most 2 points between groups, by past activity and by gender. | Keep slow work such as LLM calls out of the request, and give every group the same fast fallback. |

### What we found

We checked requirement 1 by past activity, on all 477,352 users who got a timely answer between November 19 and 21 ([code](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/m3/history_equity.py), [results](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/fairness_history_depth_20261123.json)). "Earlier movies" counts those a user started before their first recommendation in that period.

| Earlier movies | Users | Hit rate | Started any movie | Got the most common list |
| --- | ---: | ---: | ---: | ---: |
| 0–1 | 97,154 | **75.5%** | 97.6% | 99.9% |
| 2–4 | 134,896 | 60.8% | 87.3% | 99.0% |
| 5–9 | 95,040 | 47.9% | 79.3% | 92.9% |
| 10 or more | 150,262 | **37.6%** | 73.6% | 62.5% |

**By past activity, requirement 1 is not met.** Users with at most one earlier movie had hits 75.5% of the time, against 48.4% for everyone else, a 27-point gap. We expected new users to be worse off, but our most active users are.

Three things help explain it:

1. **New users are more likely to watch something.** Counting only users who started a movie, the gap falls to 17 points (77.4% and 60.5%).
2. **Almost everyone got the same list.** One list went to 86% of users, including 63% of the most active ones. The live model was trained in October, so it most likely had no list for anyone who joined later.
3. **Our data undercounts active users.** We keep only the first time a user watches a movie, so rewatching a recommended movie never counts as a hit. This affects users with long histories most.

**A newer model narrowed the gap but didn't close it.** We repeated the check for December 6–8, after the November 23 model went live ([results](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/fairness_history_depth_20261208.json)):

| | November 19–21 | December 6–8 |
| --- | ---: | ---: |
| Hit rate, 0–1 earlier movies | 75.5% | 76.9% |
| Hit rate, 2 or more | 48.4% | 61.2% |
| **Gap** | **27.1 points** | **15.6 points** |
| Hit rate, 10 or more | 37.6% | 57.2% |
| Most active users who got the most common list | 62.5% | 0.5% |

The model is probably not the only reason. We have no data for November 24 to December 3, so some rewatches in December look like first watches and count as hits.

The improvement also wears off as the model ages. The share of answers that were the one common list rose from [21.9% on December 4 to 28.6% on December 10](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/list_sharing_20261210.json), which is why we should retrain regularly.

**By age, requirement 1 is met.** For a 2% sample of the same users (9,606), we looked up age and gender in the user API ([code](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/m3/fairness.py), [results](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/fairness_demographic_20261123.json)). Hit rates differed by 2.1 points at most. The smaller groups have wide intervals, so we can't rule out a gap above 5 points for them.

| Age | Users | Hit rate | 95% interval |
| --- | ---: | ---: | ---: |
| Under 18 | 124 | 53.2% | 44.5–61.8% |
| 18–24 | 756 | 54.0% | 50.4–57.5% |
| 25–44 | 8,286 | 55.3% | 54.3–56.4% |
| 45–64 | 203 | 53.7% | 46.8–60.4% |
| 65 and over | 141 | 54.6% | 46.4–62.6% |

**Requirement 2 is met.** In the same sample, 96.5% of women and 97.1% of men got a timely first answer. By past activity it was [96.8% for users with at most one earlier movie and 97.0% for the rest](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/fairness_history_20261123.json).

## Feedback loops

### Process

We traced the cycle from recommendations to watches to the next model, and listed what the model assumes at each step ([notes](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/m3/feedback.md)).

| We assume | But in reality |
| --- | --- |
| A watch shows what the user likes | Users can only pick from what they see, and we choose part of it |
| A movie nobody watches is unpopular | It may never have been shown |
| A user's past genres are their taste | They partly reflect our earlier lists |

### Two possible loops

**1. Popular movies stay popular.** We recommend the most-watched movies, which gets them watched more, so the next model ranks them higher still. Over time the rest of our 26,855 movies would almost never be shown. *Mitigation:* reserve one place in the list for a movie outside the most popular. We built this one (see [Mitigation](#mitigation)).

**2. Users get stuck in a genre.** Someone who watches two thrillers gets more thrillers, watches those, and looks like a thriller fan to the next model. Their lists narrow even if their taste didn't. *Mitigation:* require several genres in each list, and track how many genres each user is shown and watches.

### What we found

We checked the first loop. We took the 20 movies watched by the most users on November 16–18 and measured their share over the next three days ([results](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/feedback_baseline.json)). We then measured the same 20 again in December, after the November 23 model went live ([results](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/feedback_20261208.json)).

| Share going to those 20 movies | November 19–21 | December 6–8 |
| --- | ---: | ---: |
| Places in the lists we served | **99.2%** | **83.7%** |
| First movies users then started | **53.1%** | **55.0%** |
| Different movies in our lists | 62 | 5,092 |

**The conditions for this loop are there.** In both periods our lists were far more concentrated than what people watch. Nearly half the time, users started with a movie outside those 20, though we gave such movies few places.

**Giving more users their own list helped.** Our lists became much more varied once the newer model replaced the single shared list described under [Fairness](#fairness). What users watch first barely changed, so we see no sign that our lists are narrowing it.

These numbers don't separate the effect of our lists from users' own preference for popular movies.

## Security

### Process

We drew the [data flows](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/m3/security.md) in our system and asked what an attacker could do at each point where data crosses into it.

| Data flow | Threat | What protects us now | Gap |
| --- | --- | --- | --- |
| Kafka → training data | Fake watches that promote a movie | Format checks; each user counts once per movie | **No check for unusual volume** |
| Training data → model | Altered data | SHA-256 of the data in each manifest | None found |
| Model → service | A swapped or corrupt model | Hash check before and after each switch | None found |
| Internet → `/recommend` | Reading other users' lists; flooding | User ID format check | **No login or rate limit** |
| Service → LLM | Prompt injection; running up cost | Only known genres accepted; no public input | Small, as no descriptions exist |

### Two issues

**1. Fake watches that push a movie up (an attack on the model).** Popularity is 75% of Model A's score, so an attacker controlling many accounts could stream one movie on all of them and get it recommended to everyone. It would survive retraining, because the fake watches stay in our data. Counting each user once per movie means the attacker needs many accounts rather than one busy one. *Mitigation:* before each retraining, flag movies whose hourly share of watches jumps. Have a person review them, and retrain without any watches found to be fake.

**2. Anyone can read any user's recommendations.** Port 8082 is open to the internet with no login, and user IDs are just numbers. Model A leaves out movies a user has already watched, so a popular movie missing from a list hints that they have seen it. The same opening lets someone flood the service until real requests miss the 800 ms limit. *Mitigation:* accept requests only from the course simulator's address, and limit the request rate in Nginx.

### What we found

We checked for the first issue in the November data ([code](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/m3/watch_integrity.py), [results](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/watch_integrity_20261123.json)). For each movie and hour on November 19–21, we compared its share of all watches with its share at the same time of day on November 16–18. We flagged a movie if it had at least 100 watches that hour, at least 1% of the total, and at least three times its usual share.

**We found no sign of an attack.** Across 927,880 watches and 312,639 movie-hours, nothing was flagged. The largest share any movie reached was 10.6%.

The check would miss an attack that built up slowly, stayed under 1%, or was already under way on November 16.

## Mitigation

**Issue.** Popular movies stay popular, the first [feedback loop](#feedback-loops).

**Fix.** [`discovery.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/m3/discovery.py) changes the last of the 20 places in a list. If it holds one of the 20 most popular movies, we replace it with the most-watched movie outside that group that the user hasn't seen. The first 19 places never change, so the cost to any user is small. It applies only to users who have their own list.

**Offline result.** We built the model with and without the fix and tested both on the [same data](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/mitigation_replay_20261123.json). The fix changed 134,859 of 604,306 lists (22%).

| | Before | After |
| --- | ---: | ---: |
| Share of places held by the top 20 movies | 79.4% | 78.2% |
| Macro Recall@20 | 48.99% | 48.93% |
| Correct recommendations | 508,141 | 507,468 |

**Production result.** We deployed the fix at 6:50 PM Chicago time on December 11 ([record](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/updates_20261212.json)), on the same base model that was already live (update 2). We compared 30 minutes before and after, counting users who have their own list and giving each one hour to start a recommended movie ([before](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/mitigation_before_20261212.json), [after](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/mitigation_after_20261212.json)).

| | Before (6:19–6:49 PM) | After (6:51–7:21 PM) |
| --- | ---: | ---: |
| Users | 17,501 | 16,941 |
| Share of places held by the top 20 movies | 60.1% | 58.8% |
| Hit rate within one hour | 49.7% | 49.4% |
| 95th-percentile response time | 117 ms | 125 ms |

The top 20 lost 1.3 points of their share, close to the offline result. The hit rate fell by 0.25 points (95% interval −1.3 to +0.8), which is too small to tell apart from chance. The response times also reflect the garbage collection fix, which went out in the same deployment. Any effect on the loop itself would only show after several rounds of retraining. The fix is still live as part of update 3.

**Tradeoff.** The fix costs a little accuracy, 673 fewer correct recommendations (0.13%), for a 1.1-point drop in concentration. The effect is small because it changes one place out of 20. A stronger version would change more places and cost more accuracy. The fix adds no work at request time, because lists are computed before any request arrives.

## Use of AI tools

Krishna used Codex to help implement, test and document the local tools and to verify the November analyses.

Dhwani used Claude to help debug the cold-start experiment scripts and draft the experiment section.

Sravya used an AI coding assistant to help write and run the data collection, availability, fairness and monitoring scripts and their tests, and to draft parts of this report.

Kaushik used Claude to train and deploy the three updates, find and fix the 504 errors, measure the mitigation in production, and draft those parts of this report.
