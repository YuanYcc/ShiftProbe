"""Build the offline review workbench from audited recordings and a real mock export."""

import json
from pathlib import Path

from shiftprobe.context_review import review_file
from shiftprobe.promptgate import translate_text

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/ShiftProbe-Lab.html"


def render() -> str:
    rows = json.loads((ROOT / "reports/paired.json").read_text(encoding="utf-8"))
    mock = json.loads((ROOT / "reports/gate/gate.json").read_text(encoding="utf-8"))
    sample = review_file(ROOT / "examples/context.json", "English")
    assert sample["original"][-1]["text"] == mock["source"]
    assert sample["final"][-1]["text"] == mock["replacement"]
    assert mock["provider"] == "mock" and mock["calls"] == 36
    gloss = {
        item[k]["input"]
        for run in rows["runs"]
        for item in run["items"]
        for k in ("initial", "A", "B", "C", "D")
    }
    payload = {
        "runs": rows["runs"],
        "mock": mock,
        "sample": sample,
        "english": {text: translate_text(text, "English") for text in sorted(gloss)},
    }
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    return (
        Path(__file__)
        .with_name("lab.html")
        .read_text(encoding="utf-8")
        .replace("__DATA_BLOCK__", data)
    )


if __name__ == "__main__":
    PAGE.write_text(render(), encoding="utf-8", newline="\n")
