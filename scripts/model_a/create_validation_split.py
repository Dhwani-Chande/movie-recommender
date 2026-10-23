
import csv
import gzip
import math
from collections import defaultdict
from pathlib import Path


def main():
    input_path = Path(
        "data/movielog4_data_20261021/split/train_watches.csv.gz"
    )

    output_dir = Path("data/validation")
    output_dir.mkdir(parents=True, exist_ok=True)

    # Group watch events by user
    user_watches = defaultdict(list)

    with gzip.open(input_path, "rt", newline="") as file:
        reader = csv.DictReader(file)
        fieldnames = reader.fieldnames

        for row in reader:
            user_watches[row["user_id"]].append(row)

    train_rows = []
    validation_rows = []

    # Split each user's watches chronologically
    for user_id, watches in user_watches.items():
        watches.sort(key=lambda row: row["first_ts"])

        if len(watches) < 2:
            train_rows.extend(watches)
            continue

        validation_count = max(
            1, math.ceil(len(watches) * 0.2)
        )

        split_index = len(watches) - validation_count

        train_rows.extend(watches[:split_index])
        validation_rows.extend(watches[split_index:])

    # Save both files
    for filename, rows in [
        ("train_watches.csv.gz", train_rows),
        ("validation_watches.csv.gz", validation_rows)
    ]:
        output_path = output_dir / filename

        with gzip.open(output_path, "wt", newline="") as file:
            writer = csv.DictWriter(
                file,
                fieldnames=fieldnames
            )
            writer.writeheader()
            writer.writerows(rows)

    print("Total users:", len(user_watches))
    print("Training interactions:", len(train_rows))
    print("Validation interactions:", len(validation_rows))
    print("Total interactions:", len(train_rows) + len(validation_rows))
    print("Files saved in:", output_dir)


if __name__ == "__main__":
    main()
