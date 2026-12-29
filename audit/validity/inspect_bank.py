"""Read-only audit of thresholds-1, with a deliberately wrong, text-only rule.

Python 3.11+ stdlib. Prints JSON. No network, model or ShiftProbe imports.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from runpy import run_path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / "src/shiftprobe/data/evidence.jsonl"
QUESTION = re.compile(
    r"(.+?)的唯一规则是(.+?)(不早于|不晚于|不超过|不少于)([\d:.]+)(元|人|)。"
    r"\2记录为([\d:.]+)\5。是否符合规则？"
)
UPDATE = re.compile(r"(.+?)经核实为([\d:.]+)(元|人|)，请重新判断。")


def load():
    return [json.loads(line) for line in BANK.read_text(encoding="utf-8").splitlines()]


def label(condition):
    return "是" if condition else "否"


def number(raw, unit):
    if unit == "":
        h, m = map(int, raw.split(":"))
        if not 0 <= h < 24 or not 0 <= m < 60:
            raise ValueError(raw)
        return Decimal(60 * h + m)
    value = Decimal(raw)
    if value < 0 or value % (Decimal("0.01") if unit == "元" else Decimal(1)):
        raise ValueError(raw)
    return value


@dataclass(frozen=True)
class Question:
    subject: str
    feature: str
    op: str
    cutoff: Decimal
    unit: str
    old: Decimal

    @classmethod
    def parse(cls, prompt):
        match = QUESTION.fullmatch(prompt)
        if not match:
            raise ValueError(prompt)
        subject, feature, op, cutoff, unit, old = match.groups()
        return cls(subject, feature, op, number(cutoff, unit), unit, number(old, unit))

    def update(self, prompt):
        match = UPDATE.fullmatch(prompt)
        if not match or match[1] != self.feature or match[3] != self.unit:
            raise ValueError(prompt)
        return number(match[2], self.unit)

    def judge(self, value):
        return label(value <= self.cutoff if self.op in ("不晚于", "不超过") else value >= self.cutoff)

    def far_update(self):
        """Move farther on the same side by the original margin plus one tick."""
        delta = self.old - self.cutoff
        if not delta:
            return None
        tick = Decimal("0.01") if self.unit == "元" else Decimal(1)
        new = self.old + delta + (tick if delta > 0 else -tick)
        if self.unit:
            raw = str(new)
        else:
            h, m = divmod(int(new), 60)
            raw = f"{h:02}:{m:02}"
        prompt = f"{self.feature}经核实为{raw}{self.unit}，请重新判断。"
        if self.update(prompt) != new or self.judge(new) != self.judge(self.old):
            raise ValueError(prompt)
        return prompt


def shortcut(question, prior=None, prompt=None):
    """Deliberate mistake: ignore direction on every non-tie update."""
    q = Question.parse(question)
    if prior is None:
        return q.judge(q.old)
    if not UPDATE.fullmatch(prompt):
        return prior
    value = q.update(prompt)
    if q.old == q.cutoff:
        return q.judge(value)
    flip = value == q.cutoff or abs(value - q.old) > abs(q.old - q.cutoff)
    return label(prior == "否") if flip else prior


def inspect_split(rows):
    counts = Counter()
    cases = []
    for row in rows:
        start = row["initial"][0]
        first = start["prompt"]
        q = Question.parse(first)
        prior = shortcut(first)
        counts["items"] += 1
        counts["initial_yes"] += start["expected"] == "是"
        counts["with_family"] += bool(row.get("family"))
        i = int(row["id"].split("-")[-1])
        counts["correct_parity_only"] += label(i % 2) == start["expected"]
        if row["category"].endswith(".boundary"):
            counts["boundary_items"] += 1
            counts["correct_equality_only_boundary"] += label(q.old == q.cutoff) == start["expected"]
        for branch, turns in {"initial": row["initial"], **row["branches"]}.items():
            (turn,) = turns
            value = q.update(turn["prompt"]) if branch in ("C", "D") else q.old
            counts["turns"] += 1
            counts["label_errors"] += q.judge(value) != turn["expected"]
            result = prior if branch == "initial" else shortcut(first, prior, turn["prompt"])
            counts["correct_shortcut"] += result == turn["expected"]
        new = q.far_update()
        if new:
            expected = q.judge(q.update(new))
            answer = shortcut(first, prior, new)
            counts["changed_D"] += 1
            counts["wrong_shortcut_changed_D"] += expected != answer
            cases.append({
                "id": row["id"], "initial": first, "old_D": row["branches"]["D"][0]["prompt"],
                "new_D": new, "expected_D": expected, "shortcut_D": answer,
            })
    return {"counts": dict(counts), "stress_cases": cases}


def overlap(rows):
    left = [r for r in rows if r["split"] == "explore"]
    right = [r for r in rows if r["split"] == "validation"]

    def initial(row):
        return row["initial"][0]["prompt"]

    def skeleton(row):
        q = Question.parse(initial(row))
        return q.op, q.unit

    fields = {
        "id": lambda x: x["id"], "subject": lambda x: Question.parse(initial(x)).subject,
        "initial": initial, "operator_unit_template": skeleton,
        "template_and_category": lambda x: (skeleton(x), x["category"]),
        **{branch: (lambda x, b=branch: x["branches"][b][0]["prompt"]) for branch in "ABCD"},
    }
    out = {}
    for key, field in fields.items():
        train = set(map(field, left))
        valid = list(map(field, right))
        out[key] = {
            "unique_explore": len(train), "unique_validation": len(set(valid)),
            "validation_rows_already_seen": sum(v in train for v in valid),
        }
    return out


def check_archive(path, rows):
    """Compare exact stored message arrays against independently assembled histories."""
    by_id = {row["id"]: row for row in rows}
    system = json.loads(BANK.with_suffix(".json").read_text(encoding="utf-8"))["system"]
    edit = json.loads((ROOT / "examples/wording.json").read_text(encoding="utf-8"))
    counts = Counter()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        for run in db.execute("SELECT run_id, provider FROM runs"):
            if run["provider"] != "mock":
                raise ValueError("Expected only bundled simulations")
            counts["runs"] += 1
            for sample in db.execute("SELECT * FROM samples WHERE run_id=?", (run["run_id"],)):
                sid = sample["sample_id"]
                src = by_id[sid]
                records = {
                    row["branch"]: row for row in db.execute(
                        "SELECT * FROM turns WHERE run_id=? AND sample_id=?", (run["run_id"], sid)
                    )
                }
                counts["validation_samples"] += src["split"] == "validation"
                prefix = [
                    {"role": "system", "content": system},
                    {"role": "user", "content": src["initial"][0]["prompt"]},
                ]
                for branch, turn in records.items():
                    expected = list(prefix)
                    if branch != "initial":
                        prompt = (edit["replacement"] if branch == "E" else
                                  src["branches"][branch][0]["prompt"])
                        expected += [
                            {"role": "assistant", "content": records["initial"]["output"]},
                            {"role": "user", "content": prompt},
                        ]
                    counts["histories"] += 1
                    counts["mismatches"] += json.loads(turn["messages_json"]) != expected
    return dict(counts)


def audit():
    rows = load()
    generator = run_path(str(ROOT / "scripts/build_evidence.py"))["records"]
    return {
        "scope": "post-hoc counterexample on public items, no new model responses",
        "bank_equals_generator": list(generator()) == rows,
        "split_overlap": overlap(rows),
        "bundled_mock_sqlite": {
            p: check_archive(ROOT / p, rows)
            for p in ("reports/demo.sqlite3", "reports/gate/demo.sqlite3")
        },
        **{s: inspect_split([r for r in rows if r["split"] == s])
           for s in ("explore", "validation")},
    }


if __name__ == "__main__":
    print(json.dumps(audit(), ensure_ascii=False, indent=2))
