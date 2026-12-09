# Cold-start experiment

Use genuine eligible new-viewer descriptions from the approved course source. The supplied M2 data has no descriptions. Ask the TA about the source or approved alternative if the team has yet to receive it. A synthetic test checks routing, and no historical match can estimate the effect of the described treatment.

## Prepare and run

Freeze a private CSV with `user_id,description` and a single Model A release. Pick a short UTC enrollment window with a full 24 hours after it before reporting. Cohort preparation admits users absent from that artifact, assigns them with a stable keyed 50:50 split, and calls the mapper once for each treatment user. It writes only keyed user tokens and derived genres to the shared cohort file. The token ledger contains counts and errors. Treatment users without usable genres remain treatment and receive the popularity fallback. Control receives popularity. Known users use the normal model.

```bash
umask 077
: "${M3_ROOT:?Set the M3 rollout root}"
: "${M3_PROVENANCE_KEY:?Load the private serving key}"
: "${ENROLL_START:?Set an explicit future UTC start}"
: "${ENROLL_END:?Set an explicit UTC end with 24 hours left for follow-up}"
: "${MAX_LLM_CALLS:?Set the team's treatment call budget}"
python -m scripts.m3.prepare_cohort data/m3/approved-descriptions.csv "$candidate/model_a.json.gz" \
  "$M3_ROOT/models/experiment.json" data/m3/llm-usage.jsonl \
  --study cold-start-m3 --start "$ENROLL_START" --end "$ENROLL_END" --max-treatment-calls "$MAX_LLM_CALLS"
sudo chgrp 10001 "$M3_ROOT/models/experiment.json"
chmod 0640 "$M3_ROOT/models/experiment.json"
export M3_EXPERIMENT_FILE=/m3-models/experiment.json
```

Deploy the pinned candidate through the standby. Both workers in a slot read the same immutable cohort, and the request path makes no LLM calls. Keep the base release and cohort unchanged throughout enrollment. Use UTC deployment windows and keep the tested model active until enrollment ends. Every exposure records the experiment ID, arm, cohort hash, output fingerprint and actual ranking path.

## Analyze

```bash
python -m scripts.m3.experiment "$M3_ROOT/models/experiment.json" data/m3/audit.log \
  "$evaluation_snapshot/requests.csv.gz" "$evaluation_snapshot/watches.csv.gz" \
  > results/m3/experiment.json
```

Preserve coverage through 24 hours after enrollment. The analysis keeps each user’s first audited exposure, joins it to a unique valid simulator echo within two seconds, then measures whether the user starts a listed movie in the next 24 hours. Report assigned, exposed, scored, unmatched and ambiguous counts per arm, the hit-rate difference with a 95% interval, and the two-sided Fisher exact p-value. A high or imbalanced unmatched rate limits inference. Save the aggregate result and a screenshot. With no eligible cohort, describe the missing input and the TA’s guidance.
