"""The standalone replay must ship the same recordings as results/."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_replay_matches_recordings():
    page = (ROOT / "docs/ShiftProbe-Replay.html").read_text(encoding="utf-8")
    block = page.split('<script id="recordings" type="application/json">', 1)[1]
    snapshots = json.loads(block.split("</script>", 1)[0])
    results = ROOT / "results"
    sources = [results / "001-deepseek-flash/answers.csv", *results.glob("002-replications/*.csv")]
    assert len(snapshots) == len(sources) == 6
    for source in sources:
        assert snapshots[source.name] == source.read_text(encoding="utf-8-sig"), (
            f"Refresh {source.name} with python scripts/build_replay.py"
        )
