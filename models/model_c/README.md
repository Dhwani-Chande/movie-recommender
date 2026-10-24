# Model C artifacts

The latest full-data implicit-ALS model is saved in `featured-als-20261024-v1/`.
Training and evaluation code is in
[`scripts/model_c/`](../../scripts/model_c/).

Serving artifact:

```text
models/model_c/featured-als-20261024-v1/model_c.json.gz
```

## Files

| File | Contents | Used by |
| --- | --- | --- |
| `model_c.json.gz` | JSON containing ordered top-20 movie IDs for each user, global popularity fallback, and training configuration. | `service.py` and the HTTP checker. |
| `factors.npz` | Compressed NumPy arrays `user_factors` and `item_factors`. Their dot product gives a user's score for a movie. | Factor-based recommendation generation and evaluation. |
| `mapping.json.gz` | User/movie ID ordering, training-seen movies, eligible-candidate mask, fallback popularity ordering, positive-evidence user IDs, and training counts. | Converts factor array indexes to platform IDs and filters seen movies. |
| `confidence.npz` | SciPy CSR matrix of training interaction confidences. Rows follow user ordering and columns follow movie ordering in the mapping. Positive values represent interest; negative values encode explicit dislike confidence. | Reloading training inputs and reproducing the experiment. |
| `metadata.json` | Dataset checksum, artifact checksums, ALS settings, and feature weights. | Verifies files and identifies how the model was trained. |

The latest run uses 242,053 users, 1,291,260 watch pairs, and 894,745 ratings.
Earlier runs are preserved in `featured-als-full-v1/` (October 21) and
`featured-als-20261023-v1/` (October 23).

Serving loads `model_c.json.gz`. Factor-based evaluation loads the complete
bundle and checks its files against the hashes in `metadata.json`.

## Where the results are

The latest summary is [October 24 metrics](../../results/model_c/snapshot-20261024-v1/metrics.json).
See [the model documentation](../../docs/models/model_c.md) for training signals
and commands.

Factor arrays, the confidence matrix, and ID mappings are kept locally under
Git ignore rules.
