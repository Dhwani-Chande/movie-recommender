# Results

[Latest Model B metrics](model_b/data_20261024.json): October 24 VM macro/micro Recall@20,
training/export time, warm Flask test-client latency, artifact size, and checksums.
The artifact is `models/model_b/model_b.json.gz`.

[Latest Model C metrics](model_c/snapshot-20261024-v1/metrics.json): training size/settings, Hit Rate@20,
Recall@20, NDCG@20, catalog coverage, training time, inference time, and size.

Metric values are fractions: `0.050153` means **5.02%**. Times specify seconds
or milliseconds; memory is in MiB. Model files and reload metadata are in
`models/model_c/featured-als-20261024-v1/`. Earlier results remain in
`model_c/metrics.json` (October 21) and `model_c/snapshot-20261023-v1/metrics.json`.
