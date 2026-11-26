# Cold start

New users have no watch history, so Model A can only give them the global
popularity list. Cold start turns a new user's self-description into a few
genres with an LLM and ranks popular movies in those genres instead.

- Code: [`scripts/cold_start/`](../scripts/cold_start/)
- Tests: [`tests/cold_start/`](../tests/cold_start/)

## How it works

1. **Catalog (offline, once per model update).** `build_catalog.py` takes the
   most-watched movies in the training watches and looks up their genres from
   `/movie/<id>`. The result is `models/cold_start/genre_catalog.json`.
2. **Description to genres (background).** `ColdStartStore.add_description`
   sends the description to the LLM on a worker thread. The model may only
   answer with up to three genres from the catalog's genre list; anything else
   is dropped. Errors, timeouts and unusable answers produce no genres.
3. **Ranking (per request).** `ColdStartStore.rank(user_id)` reads the cached
   genres and orders catalog movies by number of matching genres, then by
   popularity, padding to 20 with popular movies. It returns `None` when the
   user has no usable genres, so the service keeps its normal fallback.

The LLM is never called while answering `/recommend`, so cold start cannot
push a response past the 800 ms limit.

## LLM settings

| Setting | Default |
| --- | --- |
| `COLD_START_MODEL` | `groq/openai/gpt-oss-20b` (any LiteLLM model string works) |
| Output limit | 300 tokens, low reasoning effort (gpt-oss reasons before answering) |
| `GROQ_API_KEY` | Read from the environment or the repository's `.env` file, which Git ignores |
| Timeout | 5 s per call |
| Description limit | 500 characters, control characters removed |

Every call logs the model, number of genres, prompt and completion tokens, and
latency (never the description). `ColdStartStore.usage()` totals calls,
failures and tokens for cost evaluation.

## Prompt injection

Descriptions are untrusted text. They go only in the user message, the system
prompt tells the model not to follow instructions in them, and the reply is
filtered against a fixed genre list, so an injected answer can at most select
real genres.

## Service integration

`service.py` loads the catalog at startup (`COLD_START_CATALOG`, default
`models/cold_start/genre_catalog.json`) and keeps the store in
`app.config["COLD_START"]`. For users without a Model A list, `/recommend`
returns `cold_start.rank(user_id)` if it has one and the popularity fallback
otherwise. The request log records `fallback=cold_start` for these answers. If
the catalog file is missing, the service starts without cold start.

When a new user's self-description arrives, the component that receives it
calls:

```python
app.config["COLD_START"].add_description(user_id, description)
```

Where descriptions arrive in production is still being confirmed with the TA;
only this call depends on it. There is deliberately no public endpoint for
submitting descriptions, since anyone could use it to run up LLM cost.

The cache lives in each Gunicorn worker's memory, so each worker analyzes a
description it receives. The container needs `scripts/cold_start/`,
`models/cold_start/genre_catalog.json`, and `GROQ_API_KEY` in its environment.

## Building the catalog

With the metadata API tunnel open on port 8085:

```bash
python3 -m scripts.cold_start.build_catalog \
  --train data/movielog4_data_20261024/split/train_watches.csv.gz \
  --top 500 --delay 0.05
```

## Tests

```bash
python3 -m unittest discover -s tests/cold_start -v
```

The tests replace the LLM with a fake, so they need no API key or network.
