"""The offline lab must agree with the published runs and actual paired mock."""

import json
import runpy
from pathlib import Path

from shiftprobe.gate import compare
from shiftprobe.storage import Store

ROOT = Path(__file__).resolve().parents[1]


def test_lab_rebuild_and_provenance():
    lab = ROOT / "docs/ShiftProbe-Lab.html"
    content = lab.read_text(encoding="utf-8")
    assert runpy.run_path(str(ROOT / "scripts/build_lab.py"))["render"]() == content
    payload = json.loads(
        content.split('<script id="archive" type="application/json">')[1].split("</script>")[0]
    )
    assert len(payload["runs"]) == 6
    assert sum(len(r["items"]) * 5 for r in payload["runs"]) == 720
    assert payload["mock"]["provider"] == "mock" and payload["mock"]["eligible"] == 6
    assert "请求ID" not in content


def test_paired_example_matches_saved_database(tmp_path):
    directory = ROOT / "reports/gate"
    audit = json.loads((directory / "gate.json").read_text(encoding="utf-8"))
    db = tmp_path / "demo.sqlite3"
    db.write_bytes((directory / "demo.sqlite3").read_bytes())
    with Store(db) as store:
        assert store.db.execute("pragma integrity_check").fetchone()[0] == "ok"
        assert compare(store, audit["run_id"]) == audit
