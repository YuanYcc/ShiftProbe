"""Additional control for general mistakes. One branch must be wrong in isolation."""
import csv
import json
from pathlib import Path

from diagnostics import PANELS
from selection import Allocation, ARMS, CHECK, HERE, N, TRAIN, summary, trial


def mask(row):
    if row["initial"] is not True or row["A"] is not True or row["D"] is not True:
        return 0
    if row["C"] is True and row["B"] is False:
        return 1
    if row["B"] is True and row["C"] is False:
        return 2
    return 0


def run(panels):
    plans = [Allocation(seed) for seed in range(N)]
    results = {}
    for panel in panels:
        data = json.loads((HERE/panel/"scores.json").read_text())["items"]
        train = {k:mask(data[k]) for deck in TRAIN for k in deck}
        held = {k:mask(data[k]) for pairs in CHECK for pair in pairs for k in pair}
        results[panel, "isolated", 120, "both"] = [
            {a:trial(a, 120, p, train, held) for a in ARMS} for p in plans]
    return summary(results)


def write(out):
    current = [p for p in PANELS if (HERE/p/"scores.json").exists()]
    rows = run(current)
    with Path(out).open("w",encoding="utf-8",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


if __name__=="__main__":
    write(HERE/"isolated.csv")
