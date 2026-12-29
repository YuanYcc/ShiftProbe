"""Post hoc competence controls for the six original CSV files. No model calls."""

import argparse
import csv
import io
import json
from collections import Counter
from pathlib import Path

import review_history as history

HERE = Path(__file__).resolve().parent
MODES = {"historical": "correct", "strict": "strict"}
SAME = ("answers", "repeat1", "repeat2")


def ratio(x, n):
    return round(x / n, 8) if n else None


def classify(rows, key, field):
    if not all(rows[key, b][field] is True for b in ("initial", "C", "D")):
        return "failed_initial_C_D"
    a, b = (rows[key, branch][field] for branch in "AB")
    if a is None or b is None:
        return "unpaired"
    return {(False, True): "A_only_wrong", (True, False): "B_only_wrong",
            (False, False): "both_wrong", (True, True): "both_right"}[a, b]


def analyze(name, mode, rows, questions):
    field = MODES[mode]
    labels = ("failed_initial_C_D", "unpaired", "A_only_wrong", "B_only_wrong",
              "both_wrong", "both_right")
    groups = {label: [] for label in labels}
    for key in questions:
        groups[classify(rows, key, field)].append(key)
    size = {k: len(v) for k, v in groups.items()}
    complete = len(questions) - size["failed_initial_C_D"]
    paired = complete - size["unpaired"]
    x, y = size["B_only_wrong"], size["A_only_wrong"]
    judged = x + size["both_right"]
    censored = sum(rows[key, "A"][field] is True for key in groups["unpaired"])
    eligible = judged + censored
    diffs = {key: int(label == "B_only_wrong") - int(label == "A_only_wrong")
             for label in labels[2:] for key in groups[label]}
    signed = history.block_flip(diffs, questions, "domain") if diffs else None
    counts = dict(run=name, grade=mode, total=len(questions), initial_C_D_pass=complete,
                  paired_AB=paired, **size, delta_B_minus_A=ratio(x-y, paired),
                  mcnemar_p=history.mcnemar(x, y) if paired else None,
                  domain_sign_p=signed["p"] if signed else None,
                  pass_initial_C_D_A=eligible, B_judged_if_A_pass=judged,
                  B_error_if_A_pass=ratio(x, judged), missing_B_if_A_pass=censored,
                  lower_if_A_pass=ratio(x, eligible), upper_if_A_pass=ratio(x+censored, eligible),
                  observed_exclusive_B_per_all=ratio(x, len(questions)))
    by_domain = {}
    for domain in sorted({q["domain"] for q in questions.values()}):
        def num(label):
            return sum(questions[k]["domain"] == domain for k in groups[label])
        by_domain[domain] = {k: num(k) for k in labels}
    history.verify(sum(size.values()) == len(questions) and sum(diffs.values()) == x-y,
                   "partition error")
    return counts, {"ids": groups, "by_domain": by_domain}


def persistence(analysis, questions):
    patterns = {}
    for key in questions:
        flags = []
        for run in SAME:
            groups = analysis[run]["ids"]
            if key in groups["B_only_wrong"]:
                flags.append("1")
            elif key in groups["both_right"]:
                flags.append("0")
            else:
                flags.append("?")
        patterns[key] = "".join(flags)
    complete = {k: p for k, p in patterns.items() if "?" not in p}
    first = {k: p for k, p in complete.items() if p[0] == "1"}
    frequencies = Counter(p.count("1") for p in complete.values())
    return {
        "order": SAME,
        "codes": "1 = B only wrong, 0 = all correct, ? = other or incomplete",
        "patterns": patterns,
        "n_complete": len(complete),
        "n_by_total_errors": {k: frequencies[k] for k in range(4)},
        "at_least_two": [k for k, p in complete.items() if p.count("1") >= 2],
        "all_three": [k for k, p in complete.items() if p == "111"],
        "first_error_count": len(first),
        "first_error_then_one_or_both": [k for k, p in first.items() if "1" in p[1:]],
        "first_error_then_both": [k for k, p in first.items() if p[1:] == "11"],
    }


def negative_control():
    # The unfiltered A and B error rates match. Filtering by A manufactures a gap.
    rows = {}
    questions = {}
    for key, (a, b) in enumerate(((True, True), (True, False), (False, True), (False, False))):
        questions[key] = {"domain": "synthetic"}
        for branch in history.BRANCHES:
            rows[key, branch] = {"correct": {"A": a, "B": b}.get(branch, True)}
    out, _ = analyze("synthetic", "historical", rows, questions)
    history.verify(out["delta_B_minus_A"] == 0 and out["B_error_if_A_pass"] == 0.5,
                   "selection bias example")
    rows[0, "C"]["correct"] = None
    rows[1, "D"]["correct"] = False
    rows[2, "A"]["correct"] = None
    out, _ = analyze("synthetic", "historical", rows, questions)
    history.verify(out["initial_C_D_pass"] == 2 and out["paired_AB"] == 1
                   and out["B_error_if_A_pass"] is None, "missingness/zero denominator")


def render():
    negative_control()
    questions = history.pool()
    runs = {name: history.read_csv(name, path.read_text(encoding="utf-8-sig"), questions)
            for name, path in history.ARCHIVE.items()}
    details, summary = {}, []
    for mode in MODES:
        groups = {}
        for name, rows in runs.items():
            counts, groups[name] = analyze(name, mode, rows, questions)
            summary.append(counts)
        details[mode] = {"runs": groups, "repeat_original": persistence(groups, questions)}
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=list(summary[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(summary)
    return {"competence.csv": out.getvalue(),
            "competence.json": json.dumps(details, ensure_ascii=False, indent=2) + "\n"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for name, text in render().items():
        path = HERE / name
        if args.check:
            history.verify(path.read_text(encoding="utf-8") == text, f"snapshot mismatch: {name}")
            print("OK", name)
        else:
            path.write_text(text, encoding="utf-8", newline="\n")
            print(path)
