# Data quality report

Overall: **ALERT**

- Reference window: 2026-10-14T16:18:09+00:00 to 2026-10-30T21:58:38+00:00 (M1 reference: 12 x 25k raw-log lines sampled across 2026-10-14..10-30; catalog = 2026-10-24 snapshot)
- Current window: 2026-11-22T06:52:01+00:00 to 2026-11-22T06:54:49.092260+00:00 (fault-injection demo: live window with truncated lines, rating drift, out-of-range ratings, a new action type)
- Current window counts: 100,588 lines, 97,706 events, 2,882 unparseable, 80 with invalid values, 657 /recommend calls, 36,627 users

| Severity | Check | Metric | Value | Threshold | Detail |
|---|---|---|---|---|---|
| alert | drift | `event_kind` | 0.2812 | PSI - noise floor: warn > 0.1, alert > 0.25 | reference 300,000 vs current 100,588 observations; noise floor 0.000 |
| alert | drift | `rating` | 8.6701 | PSI - noise floor: warn > 0.1, alert > 0.25 | reference 1,603 vs current 489 observations; noise floor 0.011 |
| alert | schema | `parse_failure_rate` | 0.028652 | warn > 0.001, alert > 0.01 | Kafka lines that do not parse: bad_field_count=2,440, unknown_action=241, bad_watch_path=201 |
| alert | schema | `violation_rate[rate]` | 0.140598 | warn > 0.001, alert > 0.01 | rate events with out-of-range values: rate.rating.out_of_range=80 |
| alert | shift | `rating[1]` | 261.594 | x3 warn, x10 alert | share 0.312% -> 81.595% |
| alert | shift | `rating[4]` | 0 | x3 warn, x10 alert | share 50.530% -> 0.000% |
| alert | shift | `rating[5]` | 0 | x3 warn, x10 alert | share 20.274% -> 0.000% |
| warn | schema | `request_success_rate` | 0.95586 | warn < 0.98, alert < 0.9 | /recommend calls answered with status 200: 200=628, 0=29 |
| warn | shift | `event_kind[failure]` | 0.028652 | absent from reference | new category: 2,882 observations (2.87%) |
| ok | drift | `request_status` | 0.0092 | PSI - noise floor: warn > 0.1, alert > 0.25 | reference 1,344 vs current 657 observations; noise floor 0.002 |
| ok | drift | `response_time` | 0.0012 | PSI - noise floor: warn > 0.1, alert > 0.25 | reference 1,344 vs current 657 observations; noise floor 0.002 |
| ok | drift | `watch_minute` | 0.0947 | PSI - noise floor: warn > 0.1, alert > 0.25 | reference 297,053 vs current 96,480 observations; noise floor 0.000 |
| ok | drift | `watch_movie_known` | 0.0001 | PSI - noise floor: warn > 0.1, alert > 0.25 | reference 297,053 vs current 96,480 observations; noise floor 0.000 |
| ok | schema | `over_latency_budget_rate` | 0 | warn > 0.01, alert > 0.05 | status-200 answers slower than 800 ms |
| ok | schema | `personalization_rate` | 0.159236 | warn < 0.1 | successful answers that differ from the most common list (54 distinct lists in 628 answers) |
| ok | schema | `violation_rate[request]` | 0 | warn > 0.001, alert > 0.01 | request events with out-of-range values: none |
| ok | schema | `violation_rate[watch]` | 0 | warn > 0.001, alert > 0.01 | watch events with out-of-range values: none |
| skipped | drift | `movie_decade` |  | >= 100 per window | too few observations (reference 200, current 0) |
| skipped | drift | `movie_genre` |  | >= 100 per window | too few observations (reference 428, current 0) |
| skipped | drift | `user_age` |  | >= 100 per window | too few observations (reference 200, current 0) |
| skipped | drift | `user_gender` |  | >= 100 per window | too few observations (reference 200, current 0) |
| skipped | drift | `user_occupation` |  | >= 100 per window | too few observations (reference 200, current 0) |
| skipped | schema | `api_schema_error_rate` |  |  | no data in this window |
| skipped | schema | `api_schema_error_rate` |  |  | no data in this window |
| skipped | schema | `api_unavailable_rate` |  |  | no data in this window |
| skipped | schema | `api_unavailable_rate` |  |  | no data in this window |

## Examples of rejected input

- `bad_field_count`: `2026-11-22T06:52:01,34198`; `2026-11-22T06:52:01,48518`; `2026-11-22T06:52:02,12642`
- `bad_watch_path`: `2026-11-22T06:52:01,103281,GET /data/m/the+shawshank+redemption+1994/abc.mpg`; `2026-11-22T06:52:02,468067,GET /data/m/the+shawshank+redemption+1994/abc.mpg`; `2026-11-22T06:52:03,130352,GET /data/m/the+dark+knight+2008/abc.mpg`
- `rate.rating.out_of_range`: `user 56901 at 2026-11-22T06:52:03: rating: out_of_range (11)`; `user 541780 at 2026-11-22T06:52:05: rating: out_of_range (11)`; `user 598386 at 2026-11-22T06:52:07: rating: out_of_range (11)`
- `unknown_action`: `2026-11-22T06:52:02,590335,GET /describe/I mostly watch horror`; `2026-11-22T06:52:03,139456,GET /describe/I mostly watch horror`; `2026-11-22T06:52:04,259258,GET /describe/I mostly watch horror`
