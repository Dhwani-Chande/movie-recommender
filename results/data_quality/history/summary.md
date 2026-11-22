# Data quality across windows

29 windows: 14 alert, 15 warn.

| Window start (UTC) | Lines | Overall | Unparseable | Out-of-range (worst kind) | /recommend 200 | > 800 ms | Distinct lists | Largest PSI | Flagged |
|---|---|---|---|---|---|---|---|---|---|
| 2026-11-15T06:00 | 100,000 | warn | 0.0% | 0.0% | 96.8% | 0.0% | 9.1% | 0.257 (user_occupation) | personalization_rate (warn), request_success_rate (warn) |
| 2026-11-15T12:00 | 100,000 | warn | 0.0% | 0.0% | 97.0% | 0.0% | 6.7% | 0.156 (movie_decade) | personalization_rate (warn), request_success_rate (warn), response_time[50-199] (warn) |
| 2026-11-15T18:00 | 100,000 | alert | 0.0% | 0.0% | 96.9% | 0.0% | 6.3% | 0.429 (response_time) | response_time (alert), response_time[50-199] (alert), personalization_rate (warn), request_success_rate (warn) |
| 2026-11-16T00:00 | 100,000 | alert | 0.0% | 0.0% | 96.8% | 0.0% | 7.1% | 0.304 (response_time) | response_time (alert), personalization_rate (warn), request_success_rate (warn), response_time[50-199] (warn) |
| 2026-11-16T06:00 | 100,000 | warn | 0.0% | 0.0% | 96.7% | 0.0% | 7.4% | 0.253 (user_occupation) | rating (warn), user_age (warn), watch_minute (warn), personalization_rate (warn), request_success_rate (warn), rating[2] (warn), user_age[18-24] (warn) |
| 2026-11-16T12:00 | 100,000 | warn | 0.0% | 0.0% | 97.5% | 0.0% | 6.4% | 0.132 (user_occupation) | personalization_rate (warn), request_success_rate (warn) |
| 2026-11-16T18:00 | 100,000 | alert | 0.0% | 0.0% | 97.6% | 0.0% | 5.6% | 0.412 (response_time) | response_time (alert), response_time[50-199] (alert), personalization_rate (warn), request_success_rate (warn) |
| 2026-11-17T00:00 | 100,000 | alert | 0.0% | 0.0% | 97.7% | 0.0% | 7.3% | 0.616 (response_time) | response_time (alert), response_time[50-199] (alert), personalization_rate (warn), request_success_rate (warn) |
| 2026-11-17T06:00 | 100,000 | warn | 0.0% | 0.0% | 95.5% | 0.0% | 8.7% | 0.295 (user_occupation) | personalization_rate (warn), request_success_rate (warn) |
| 2026-11-17T12:00 | 100,000 | warn | 0.0% | 0.0% | 95.7% | 0.0% | 7.7% | 0.200 (user_occupation) | personalization_rate (warn), request_success_rate (warn) |
| 2026-11-17T18:00 | 100,000 | alert | 0.0% | 0.0% | 97.3% | 0.0% | 5.9% | 0.480 (response_time) | response_time (alert), response_time[50-199] (alert), personalization_rate (warn), request_success_rate (warn) |
| 2026-11-18T00:00 | 100,000 | alert | 0.0% | 0.0% | 98.8% | 0.0% | 7.2% | 0.547 (response_time) | response_time (alert), response_time[50-199] (alert), personalization_rate (warn) |
| 2026-11-18T06:00 | 100,000 | warn | 0.0% | 0.0% | 95.8% | 0.0% | 7.6% | 0.244 (user_occupation) | rating (warn), personalization_rate (warn), request_success_rate (warn), rating[2] (warn) |
| 2026-11-18T12:00 | 100,000 | warn | 0.0% | 0.0% | 96.2% | 0.0% | 7.0% | 0.177 (user_occupation) | personalization_rate (warn), request_success_rate (warn), response_time[50-199] (warn) |
| 2026-11-18T18:00 | 100,000 | alert | 0.0% | 0.0% | 97.5% | 0.0% | 6.9% | 0.343 (response_time) | response_time (alert), personalization_rate (warn), request_success_rate (warn), response_time[50-199] (warn) |
| 2026-11-19T00:00 | 100,000 | alert | 0.0% | 0.0% | 97.8% | 0.0% | 6.9% | 0.594 (response_time) | response_time (alert), response_time[50-199] (alert), personalization_rate (warn), request_success_rate (warn) |
| 2026-11-19T06:00 | 100,000 | warn | 0.0% | 0.0% | 95.7% | 0.0% | 7.6% | 0.114 (user_occupation) | personalization_rate (warn), request_success_rate (warn) |
| 2026-11-19T12:00 | 100,000 | warn | 0.0% | 0.0% | 95.8% | 0.0% | 7.1% | 0.135 (user_occupation) | personalization_rate (warn), request_success_rate (warn), rating[2] (warn) |
| 2026-11-19T18:00 | 100,000 | alert | 0.0% | 0.0% | 97.2% | 0.0% | 5.7% | 0.406 (response_time) | response_time (alert), response_time[50-199] (alert), personalization_rate (warn), request_success_rate (warn) |
| 2026-11-20T00:00 | 100,000 | alert | 0.0% | 0.0% | 96.5% | 0.0% | 7.4% | 0.860 (response_time) | response_time (alert), response_time[50-199] (alert), personalization_rate (warn), request_success_rate (warn) |
| 2026-11-20T06:00 | 100,000 | warn | 0.0% | 0.0% | 97.4% | 0.0% | 8.8% | 0.283 (user_occupation) | rating (warn), personalization_rate (warn), request_success_rate (warn), rating[2] (warn) |
| 2026-11-20T12:00 | 100,000 | warn | 0.0% | 0.0% | 97.5% | 0.0% | 6.1% | 0.135 (user_occupation) | personalization_rate (warn), request_success_rate (warn) |
| 2026-11-20T18:00 | 100,000 | alert | 0.0% | 0.0% | 96.3% | 0.0% | 6.0% | 0.353 (response_time) | response_time (alert), response_time[50-199] (alert), personalization_rate (warn), request_success_rate (warn) |
| 2026-11-21T00:00 | 100,000 | alert | 0.0% | 0.0% | 98.4% | 0.0% | 6.6% | 0.733 (response_time) | response_time (alert), response_time[50-199] (alert), personalization_rate (warn) |
| 2026-11-21T06:00 | 100,000 | warn | 0.0% | 0.0% | 94.8% | 0.0% | 8.0% | 0.245 (user_occupation) | response_time (warn), personalization_rate (warn), request_success_rate (warn), response_time[50-199] (warn) |
| 2026-11-21T12:00 | 100,000 | warn | 0.0% | 0.0% | 96.0% | 0.0% | 7.0% | 0.187 (movie_decade) | personalization_rate (warn), request_success_rate (warn) |
| 2026-11-21T18:00 | 100,000 | alert | 0.0% | 0.0% | 96.7% | 0.0% | 6.8% | 0.660 (response_time) | response_time (alert), response_time[50-199] (alert), personalization_rate (warn), request_success_rate (warn) |
| 2026-11-22T00:00 | 100,000 | alert | 0.0% | 0.0% | 98.5% | 0.0% | 7.0% | 1.209 (response_time) | response_time (alert), response_time[50-199] (alert), personalization_rate (warn) |
| 2026-11-22T06:00 | 100,000 | warn | 0.0% | 0.0% | 96.7% | 0.0% | 6.7% | 0.122 (rating) | rating (warn), personalization_rate (warn), request_success_rate (warn), response_time[50-199] (warn) |
