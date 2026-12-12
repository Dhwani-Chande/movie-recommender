import json, sys
from collections import defaultdict
from pathlib import Path
from scripts.data.api_client import MetadataClient
from scripts.data.kafka_parser import RecommendationEvent, iter_events
from scripts.m3.build_cohort_input import build_rows, write_csv
from service import load_model

model_path, output, limit = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
known = load_model(model_path)[0]["recommendations"]
count, last = defaultdict(int), {}
for event in iter_events(sys.stdin):
    if isinstance(event, RecommendationEvent) and event.user_id not in known:
        count[event.user_id] += 1
        last[event.user_id] = event.timestamp
del known
active = sorted((u for u in count if count[u] >= 2), key=lambda u: last[u], reverse=True)
rows, stats = build_rows(active, MetadataClient("http://localhost:8085").get_user, limit)
write_csv(output, rows)
print(json.dumps({"new_users": len(count), "active_2plus": len(active), **stats}))
