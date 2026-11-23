# Data quality across windows

33 windows: 16 alert, 17 warn.

| Window start (UTC) | Lines | Overall | Unparseable | Out-of-range (worst kind) | /recommend 200 | > 800 ms | Personalized | Largest PSI | Flagged |
|---|---|---|---|---|---|---|---|---|---|
| 2026-11-15T06:00 | 100,000 | warn | 0.0% | 0.0% | 96.8% | 0.0% |  | 0.257 (user_occupation) | request_success_rate (warn) |
| 2026-11-15T12:00 | 100,000 | warn | 0.0% | 0.0% | 97.0% | 0.0% |  | 0.156 (movie_decade) | request_success_rate (warn), response_time[50-199] (warn) |
| 2026-11-15T18:00 | 100,000 | alert | 0.0% | 0.0% | 96.9% | 0.0% |  | 0.429 (response_time) | response_time (alert), response_time[50-199] (alert), request_success_rate (warn) |
| 2026-11-16T00:00 | 100,000 | alert | 0.0% | 0.0% | 96.8% | 0.0% | 16.7% | 0.304 (response_time) | response_time (alert), request_success_rate (warn), response_time[50-199] (warn) |
| 2026-11-16T06:00 | 100,000 | warn | 0.0% | 0.0% | 96.7% | 0.0% | 13.2% | 0.253 (user_occupation) | rating (warn), user_age (warn), watch_minute (warn), request_success_rate (warn), rating[2] (warn), user_age[18-24] (warn) |
| 2026-11-16T12:00 | 100,000 | warn | 0.0% | 0.0% | 97.5% | 0.0% | 15.8% | 0.132 (user_occupation) | request_success_rate (warn) |
| 2026-11-16T18:00 | 100,000 | alert | 0.0% | 0.0% | 97.6% | 0.0% | 14.6% | 0.412 (response_time) | response_time (alert), response_time[50-199] (alert), request_success_rate (warn) |
| 2026-11-17T00:00 | 100,000 | alert | 0.0% | 0.0% | 97.7% | 0.0% | 17.2% | 0.616 (response_time) | response_time (alert), response_time[50-199] (alert), request_success_rate (warn) |
| 2026-11-17T06:00 | 100,000 | warn | 0.0% | 0.0% | 95.5% | 0.0% | 17.3% | 0.295 (user_occupation) | request_success_rate (warn) |
| 2026-11-17T12:00 | 100,000 | warn | 0.0% | 0.0% | 95.7% | 0.0% | 17.2% | 0.200 (user_occupation) | request_success_rate (warn) |
| 2026-11-17T18:00 | 100,000 | alert | 0.0% | 0.0% | 97.3% | 0.0% | 15.8% | 0.480 (response_time) | response_time (alert), response_time[50-199] (alert), request_success_rate (warn) |
| 2026-11-18T00:00 | 100,000 | alert | 0.0% | 0.0% | 98.8% | 0.0% | 16.9% | 0.547 (response_time) | response_time (alert), response_time[50-199] (alert) |
| 2026-11-18T06:00 | 100,000 | warn | 0.0% | 0.0% | 95.8% | 0.0% | 15.9% | 0.244 (user_occupation) | rating (warn), request_success_rate (warn), rating[2] (warn) |
| 2026-11-18T12:00 | 100,000 | warn | 0.0% | 0.0% | 96.2% | 0.0% | 15.9% | 0.177 (user_occupation) | request_success_rate (warn), response_time[50-199] (warn) |
| 2026-11-18T18:00 | 100,000 | alert | 0.0% | 0.0% | 97.5% | 0.0% | 16.9% | 0.343 (response_time) | response_time (alert), request_success_rate (warn), response_time[50-199] (warn) |
| 2026-11-19T00:00 | 100,000 | alert | 0.0% | 0.0% | 97.8% | 0.0% | 15.7% | 0.594 (response_time) | response_time (alert), response_time[50-199] (alert), request_success_rate (warn) |
| 2026-11-19T06:00 | 100,000 | warn | 0.0% | 0.0% | 95.7% | 0.0% | 15.4% | 0.114 (user_occupation) | request_success_rate (warn) |
| 2026-11-19T12:00 | 100,000 | warn | 0.0% | 0.0% | 95.8% | 0.0% | 13.7% | 0.135 (user_occupation) | request_success_rate (warn), rating[2] (warn) |
| 2026-11-19T18:00 | 100,000 | alert | 0.0% | 0.0% | 97.2% | 0.0% | 13.8% | 0.406 (response_time) | response_time (alert), response_time[50-199] (alert), request_success_rate (warn) |
| 2026-11-20T00:00 | 100,000 | alert | 0.0% | 0.0% | 96.5% | 0.0% | 14.6% | 0.860 (response_time) | response_time (alert), response_time[50-199] (alert), request_success_rate (warn) |
| 2026-11-20T06:00 | 100,000 | warn | 0.0% | 0.0% | 97.4% | 0.0% | 15.4% | 0.283 (user_occupation) | rating (warn), request_success_rate (warn), rating[2] (warn) |
| 2026-11-20T12:00 | 100,000 | warn | 0.0% | 0.0% | 97.5% | 0.0% | 15.2% | 0.135 (user_occupation) | request_success_rate (warn) |
| 2026-11-20T18:00 | 100,000 | alert | 0.0% | 0.0% | 96.3% | 0.0% | 14.4% | 0.353 (response_time) | response_time (alert), response_time[50-199] (alert), request_success_rate (warn) |
| 2026-11-21T00:00 | 100,000 | alert | 0.0% | 0.0% | 98.4% | 0.0% | 13.6% | 0.733 (response_time) | response_time (alert), response_time[50-199] (alert) |
| 2026-11-21T06:00 | 100,000 | warn | 0.0% | 0.0% | 94.8% | 0.0% | 14.4% | 0.245 (user_occupation) | response_time (warn), request_success_rate (warn), response_time[50-199] (warn) |
| 2026-11-21T12:00 | 100,000 | warn | 0.0% | 0.0% | 96.0% | 0.0% | 15.4% | 0.187 (movie_decade) | request_success_rate (warn) |
| 2026-11-21T18:00 | 100,000 | alert | 0.0% | 0.0% | 96.7% | 0.0% | 15.8% | 0.660 (response_time) | response_time (alert), response_time[50-199] (alert), request_success_rate (warn) |
| 2026-11-22T00:00 | 100,000 | alert | 0.0% | 0.0% | 98.5% | 0.0% | 13.6% | 1.209 (response_time) | response_time (alert), response_time[50-199] (alert) |
| 2026-11-22T06:00 | 100,000 | warn | 0.0% | 0.0% | 96.7% | 0.0% | 17.8% | 0.122 (rating) | rating (warn), request_success_rate (warn), response_time[50-199] (warn) |
| 2026-11-22T12:00 | 100,000 | warn | 0.0% | 0.0% | 95.6% | 0.0% | 12.7% | 0.152 (user_occupation) | request_success_rate (warn) |
| 2026-11-22T18:00 | 100,000 | alert | 0.0% | 0.0% | 98.0% | 0.0% | 13.0% | 0.753 (response_time) | response_time (alert), response_time[50-199] (alert) |
| 2026-11-23T00:00 | 100,000 | alert | 0.0% | 0.0% | 97.0% | 0.0% | 13.3% | 0.999 (response_time) | response_time (alert), response_time[50-199] (alert), rating (warn), request_success_rate (warn), rating[2] (warn), user_age[18-24] (warn) |
| 2026-11-23T06:00 | 100,000 | warn | 0.0% | 0.0% | 97.9% | 0.0% | 16.0% | 0.184 (user_occupation) | watch_minute (warn), request_success_rate (warn), response_time[50-199] (warn) |
