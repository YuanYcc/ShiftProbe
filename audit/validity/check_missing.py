"""Stratify complete-case coverage by initial truth, independently from scores.json.

Examples from the repository root:
    python audit/validity/check_missing.py audit/experiment/qwen05
    python audit/validity/check_missing.py audit/experiment/qwen*/  # completed panels only

The output keeps every panel separate. No model loading or network operations.
"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

EXP = Path(__file__).resolve().parents[1] / "experiment"
BANK = EXP / "bank.jsonl"
BRANCHES = ("initial", *"ABCDEF")
YES_NO = ("是", "否")


def strict_grade(record):
    text = record["output"].strip()
    if record["finish"] == "length":
        return "truncated"
    if record["finish"] != "stop":
        raise ValueError("Unexpected finish reason")
    if text in YES_NO:
        return text
    if text.removesuffix("。") in YES_NO:
        return "punctuation"
    return "other"


def summarize(rows):
    """Rows are (truth, branch -> strict value or missing reason)."""
    eligible = [(truth, row) for truth, row in rows if row["initial"] == truth]
    n = len(eligible)
    branches = {}
    for b in "BEF":
        values = Counter(row[b] for _, row in eligible)
        valid = sum(values[k] for k in YES_NO)
        wrong = sum(row[b] in YES_NO and row[b] != truth for truth, row in eligible)
        branches[b] = {
            "valid": valid, "wrong": wrong, "yes": values["是"], "no": values["否"],
            "truncated": values["truncated"], "period": values["punctuation"],
            "other": values["other"], "wrong_or_unjudged": wrong + n - valid,
        }
    both = [(truth, row) for truth, row in eligible if all(row[b] in YES_NO for b in "BE")]
    b, e = branches["B"], branches["E"]
    return {
        "planned": len(rows), "initial_correct": n, "branches": branches,
        "BE_complete": len(both),
        "BE_complete_truth_yes": sum(truth == "是" for truth, _ in both),
        "BE_complete_B_wrong": sum(r["B"] != t for t, r in both),
        "BE_complete_E_wrong": sum(r["E"] != t for t, r in both),
        # Put missing B at zero and missing E at one, then exchange them.
        "B_minus_E_error_count_bounds": [
            b["wrong"] - e["wrong_or_unjudged"], b["wrong_or_unjudged"] - e["wrong"]
        ],
        "bounds_denominator": n,
    }


def panel(folder):
    raw = folder / "raw.jsonl"
    metadata = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(raw.read_bytes()).hexdigest()
    if digest != metadata["raw"] or hashlib.sha256(BANK.read_bytes()).hexdigest() != metadata["bank"]:
        raise ValueError("Unexpected archive or question bank")
    bank = {r["id"]: r for r in map(json.loads, BANK.read_text(encoding="utf-8").splitlines())}
    graded = {k: {} for k in bank}
    for record in map(json.loads, raw.read_text(encoding="utf-8").splitlines()):
        k, branch = record["id"], record["branch"]
        if k not in bank or branch not in BRANCHES or branch in graded[k]:
            raise ValueError("Unexpected or duplicate branch")
        graded[k][branch] = strict_grade(record)
    if len(bank) != 120 or any(set(r) != set(BRANCHES) for r in graded.values()):
        raise ValueError("Incomplete panel")
    results = {"raw_sha256": digest}
    for split in ("all", "explore", "validation"):
        rows = [(r["initial"][0]["expected"], graded[k]) for k, r in bank.items()
                if split == "all" or split == r["split"]]
        results[split] = {
            "total": summarize(rows),
            "truth_yes": summarize([row for row in rows if row[0] == "是"]),
            "truth_no": summarize([row for row in rows if row[0] == "否"]),
        }
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    folders = parser.parse_args().folders
    if len({p.name for p in folders}) != len(folders):
        parser.error("Select distinct panel directory names")
    print(json.dumps({p.name: panel(p) for p in sorted(folders)}, ensure_ascii=False, indent=2))
