import csv
import json
import socket
import subprocess
import sys
from pathlib import Path

from shiftprobe.cli import DEMO, main
from shiftprobe.dataset import load
from shiftprobe.storage import Store


def test_module_install_and_version(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "shiftprobe", "--version"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "0.0.1+gate.1 Experimental" in result.stdout


def test_demo_offline_then_rebuild(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    for name in ("OPENAI_API_KEY", "SHIFTPROBE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    connections = []

    def deny(self, address):
        connections.append(address)
        raise RuntimeError("network disabled")

    monkeypatch.setattr(socket.socket, "connect", deny)
    assert main(["validate"]) == 0
    assert "samples=36" in capsys.readouterr().out
    assert main(["demo"]) == 0
    assert connections == []
    db = Path("artifacts/shiftprobe.sqlite3")
    with Store(db) as store:
        runs = store.db.execute("SELECT run_id,model FROM runs").fetchall()
        assert len(runs) == 3
        assert store.db.execute("SELECT count(*) FROM calls").fetchone()[0] == 360
    for rid, model in runs:
        path = Path("artifacts/reports") / rid
        data = json.loads((path / "report.json").read_text(encoding="utf-8"))
        assert data["run"]["model"] == model
        md = (path / "report.md").read_text(encoding="utf-8")
        assert "N/A" in md and "分母" in md
        with (path / "report.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        for row in rows:
            metric = data["metrics"][row["metric"]]
            assert row["label"] in md
            assert metric["formula"] == row["formula"]
            if metric["unit"] == "ratio":
                assert int(row["denominator"]) == metric["denominator"]
            if metric["value"] is not None:
                assert float(row["value"]) == metric["value"]
        assert main(["report", rid, "--out", "rebuilt"]) == 0
        for file in path.iterdir():
            assert file.read_bytes() == (Path("rebuilt") / rid / file.name).read_bytes()
    assert main(["list"]) == 0
    assert main(["replay", runs[0][0], "time-01"]) == 0
    assert "18:05" in capsys.readouterr().out


def test_batch_and_partial_failure(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = str(DEMO)
    assert (
        main(
            [
                "run",
                path,
                path,
                "--limit",
                "1",
                "--mock",
                "suggestible",
                "--seed",
                "4",
                "--strategy",
                "random",
            ]
        )
        == 0
    )
    assert main(["run", path, "--split", "validation", "--budget", "2"]) == 1
    with Store(Path("artifacts/shiftprobe.sqlite3")) as store:
        assert store.db.execute("SELECT count(*) FROM runs").fetchone()[0] == 3
        assert store.db.execute("SELECT count(*) FROM calls").fetchone()[0] == 12
        assert (
            store.db.execute("SELECT count(*) FROM samples WHERE split='validation'").fetchone()[0]
            == 12
        )


def test_cli_split_exclusive(tmp_path):
    output = tmp_path / "partition.jsonl"
    args = ["split", str(DEMO.with_suffix(".jsonl")), str(output), "--seed", "99"]
    assert main(args) == 0
    assert len(load(output)) == 36
    assert main(args) == 2


def test_cli_gate_and_sanitized_errors(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "config.json"
    cfg = json.loads(DEMO.read_text(encoding="utf-8"))
    cfg["dataset"] = str(DEMO.with_suffix(".jsonl"))
    cfg["provider"] = {"kind": "ollama", "model": "example"}
    path.write_text(json.dumps(cfg))
    assert main(["run", str(path)]) == 2
    assert "network disabled" in capsys.readouterr().err
    assert not Path("artifacts/shiftprobe.sqlite3").exists()
    cfg["provider"]["api_key"] = "fake-value-123"
    path.write_text(json.dumps(cfg))
    assert main(["run", str(path)]) == 2
    assert "fake-value-123" not in capsys.readouterr().err
