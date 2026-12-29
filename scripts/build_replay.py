"""Refresh the standalone replay's embedded CSVs without changing its UI."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/ShiftProbe-Replay.html"
START = '<script id="recordings" type="application/json">'
END = "</script>"
FILES = [
    ROOT / "results/001-deepseek-flash/answers.csv",
    *(
        ROOT / "results/002-replications" / f"{name}.csv"
        for name in ("repeat1", "repeat2", "wording", "thinking", "pro")
    ),
]


def render() -> str:
    before, data = PAGE.read_text(encoding="utf-8").split(START, 1)
    _, after = data.split(END, 1)
    recordings = {path.name: path.read_text(encoding="utf-8-sig") for path in FILES}
    # A literal closing script tag in a transcript would prematurely end the data block.
    payload = json.dumps(recordings, ensure_ascii=False, indent=2).replace("<", r"\u003c")
    return f"{before}{START}\n{payload}\n{END}{after}"


if __name__ == "__main__":
    PAGE.write_text(render(), encoding="utf-8", newline="\n")
