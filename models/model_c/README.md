# Model C artifacts

The full-data implicit-ALS model is saved in `featured-als-full-v1/`.
Training and evaluation code is in
[`scripts/model_c/`](../../scripts/model_c/).

Serving artifact:

```text
models/model_c/featured-als-full-v1/model_c.json.gz
```

## Files

| File | Contents | Used by |
| --- | --- | --- |
| `model_c.json.gz` | JSON containing ordered top-20 movie IDs for each user, global popularity fallback, and training configuration. | `service.py` and the HTTP checker. |
| `factors.npz` | Compressed NumPy arrays `user_factors` and `item_factors`. Their dot product gives a user's score for a movie. | Factor-based recommendation generation and evaluation. |
| `mapping.json.gz` | User/movie ID ordering, training-seen movies, eligible-candidate mask, fallback popularity ordering, positive-evidence user IDs, and training counts. | Converts factor array indexes to platform IDs and filters seen movies. |
| `confidence.npz` | SciPy CSR matrix of training interaction confidences. Rows follow user ordering and columns follow movie ordering in the mapping. Positive values represent interest; negative values encode explicit dislike confidence. | Reloading training inputs and reproducing the experiment. |
| `metadata.json` | Dataset checksum, artifact checksums, ALS settings, and feature weights. | Verifies files and identifies how the model was trained. |

For the full run, factor shapes are **201,651 × 32** for users and
**26,714 × 32** for movies. The confidence matrix has 825,283 stored entries.

Serving loads `model_c.json.gz`. Factor-based evaluation loads the complete
bundle and checks its files against the hashes in `metadata.json`.

## Where the results are

The full-model summary is [results/model_c/metrics.json](../../results/model_c/metrics.json).
See [the model documentation](../../docs/models/model_c.md) for training signals
and commands.

Factor arrays, the confidence matrix, and ID mappings are kept locally under
Git ignore rules.
