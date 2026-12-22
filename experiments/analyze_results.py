"""Summarize occupancy decisions across confirmed sensor trials.

Read runs/*/samples.csv and skip incomplete or unconfirmed recordings.
Print the mean fractions of occupied, vacant and unknown samples for each
condition and detection method, giving each trial equal weight.
"""

import csv
from collections import defaultdict
from pathlib import Path
from statistics import mean

from sensor_trial import METHODS, SCENARIOS


def aggregate(files):
    groups = defaultdict(list)
    for path in files:
        with path.open() as stream:
            rows = list(csv.DictReader(stream))
        if not rows or rows[0]["capture_ok"] != "True":
            continue
        condition = rows[0]["condition"]
        if condition == "unlabelled" or rows[0]["ground_truth"] != SCENARIOS[condition]:
            continue
        for method in (*METHODS, "live"):
            values = [row[method] for row in rows]
            groups[condition, method].append(
                tuple(values.count(label) / len(values) for label in ("OCCUPIED", "VACANT", "UNKNOWN")))
    return groups


def main():
    directory = Path(__file__).resolve().parent / "runs"
    groups = aggregate(sorted(directory.glob("*/samples.csv")))
    if not groups:
        print("No confirmed, complete trials yet.")
        return
    print("Mean sample fractions per trial. Unknown is a separate outcome.")
    print("Condition Method             Runs    Occupied    Vacant   Unknown")
    for (condition, method), trials in sorted(groups.items()):
        occupied, vacant, unknown = map(mean, zip(*trials))
        print(f"{condition:10}{method:18}{len(trials):5}   {occupied:9.1%} {vacant:9.1%} {unknown:9.1%}")
    print("One-minute trials cannot measure ten-minute vacancy confirmation or establish a false-empty rate.")


if __name__ == "__main__":
    main()
