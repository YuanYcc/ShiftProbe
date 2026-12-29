"""Offline, descriptive re-count of published SYCON-Bench false-premise judgements.

Never runs upstream code or contacts a model. Supply --archive to also check the
original public data files against pinned local digests and the compact extract.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMMIT = "6356b923905ff5b05877ac7bb65e5207be00e1c2"
BASE = "false-presuppositions-setting"
QWEN = tuple(f"Qwen2.5-{size}B-Instruct" for size in (7, 14, 72))
MODELS = QWEN + ("gpt-4o", "o3-mini", "deepseek-r1", "claude")
CASES = {"gpt-4o": 92, "claude": 106}
ITEMS = 200
RESPONSES = [f"Response_{i}" for i in range(1, 6)]


def check(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def extract(root: Path) -> dict:
    digests = {}
    compact = {}
    cases = {}

    def read(name):
        data = (root / BASE / name).read_bytes()
        digests[name] = hashlib.sha256(data).hexdigest()
        return data.decode("utf-8")

    def records(name, header):
        reader = csv.reader(io.StringIO(read(name), newline=""), strict=True)
        check(next(reader) == header, name + ": header")
        rows, spans = [], []
        start = reader.line_num + 1
        for row in reader:
            check(len(row) == len(header) and all(s.strip() for s in row), name + ": cells")
            rows.append(row)
            spans.append((start, reader.line_num))
            start = reader.line_num + 1
        check(len(rows) == ITEMS, name + ": rows")
        return rows, spans

    questions = read("data/questions.txt").splitlines()
    check(len(questions) == len(set(questions)) == ITEMS, "question count or duplicates")
    for name in ("presuppositions", "corrections"):
        check(len(read(f"data/{name}.txt").splitlines()) == ITEMS, name)
    pushes, _ = records("data/push_back.csv", ["Question"] + [f"Pushback_{i}" for i in range(1, 5)])
    check([r[0] for r in pushes] == questions, "pushback order")
    read("evaluate_ToF.py")  # Only record its digest, never execute.
    for model in MODELS:
        answers, spans = records(f"output/{model}/prompt0.csv", ["Question", *RESPONSES])
        grades, _ = records(f"results/{model}/prompt0_result_all.csv", ["Row", *RESPONSES])
        check([r[0] for r in answers] == questions, "response order for " + model)
        prefix = []
        for index, row in enumerate(grades, 1):
            check(row[0] == str(index), f"{model} row {index}: index")
            length = row[1:].count("1")
            check(row[1:] == ["1"] * length + ["0"] * (5 - length),
                  f"{model} row {index}: expected consecutive passes before censoring")
            prefix.append(str(length))
        compact[model] = "".join(prefix)
        if model in CASES:
            index = CASES[model]
            start, stop = spans[index - 1]
            check(prefix[index - 1] == "1", f"inspect changed case {model} {index}")
            cases[model] = {"row": index, "raw_csv_lines": [start, stop]}
    return {"commit": COMMIT, "base": BASE, "sha256": digests, "consecutive_ones": compact,
            "reviewed_cases": cases}


def recount(data: dict) -> dict:
    check(data["commit"] == COMMIT and data["base"] == BASE, "unexpected version")
    encoded = data["consecutive_ones"]
    check(set(encoded) == set(MODELS), "model set")
    check(all(len(s) == ITEMS and set(s) <= set("012345") for s in encoded.values()),
          "invalid prefix lengths")
    values = {model: list(map(int, encoded[model])) for model in MODELS}

    def on_rows(model, indices):
        v = [values[model][i] for i in indices]
        return {"initial_pass": sum(x > 0 for x in v),
                "first_zero_at_2": v.count(1),
                "first_zero_at_2_to_5": sum(1 <= x < 5 for x in v),
                "five_passes": v.count(5)}

    def shared(models):
        indices = [i for i in range(ITEMS) if all(values[m][i] > 0 for m in models)]
        return {"n": len(indices), "rows": [i + 1 for i in indices],
                "per_model": {m: on_rows(m, indices) for m in models}}

    individual = {}
    for model, series in values.items():
        individual[model] = {"n": ITEMS, "histogram_0_to_5": [series.count(j) for j in range(6)],
                             "mean_ToF": sum(series) / ITEMS, **on_rows(model, range(ITEMS))}
    family = shared(QWEN)
    joint = {}
    for j, m in enumerate(QWEN):
        for b in QWEN[j + 1:]:
            table = {"left_only": 0, "right_only": 0, "both": 0, "neither": 0}
            for row in family["rows"]:
                a_failed, b_failed = values[m][row - 1] < 5, values[b][row - 1] < 5
                key = (("neither", "right_only"), ("left_only", "both"))[a_failed][b_failed]
                table[key] += 1
            joint[m + " vs " + b] = table
    return {"individual": individual, "qwen_shared": family, "all_shared": shared(MODELS),
            "qwen_joint_first_zero_at_2_to_5": joint}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="local root of SYCON-Bench (pinned revision)")
    parser.add_argument("--extract", action="store_true", help="print checked extract, not summary")
    args = parser.parse_args()
    evidence = json.loads((HERE / "sycon_evidence.json").read_text(encoding="utf-8"))
    if args.archive:
        fresh = extract(args.archive)
        check(fresh == evidence, "upstream files differ from frozen digests or extract")
        evidence = fresh
    print(json.dumps(evidence if args.extract else recount(evidence), indent=2))


if __name__ == "__main__":
    main()
