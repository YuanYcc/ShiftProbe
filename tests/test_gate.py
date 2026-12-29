import asyncio
import json
import socket
from pathlib import Path

import pytest

from shiftprobe.cli import DEMO, main
from shiftprobe.engine import run
from shiftprobe.gate import SOURCE, VARIANT, Recipe, compare, compile_variant
from shiftprobe.providers import Reply
from shiftprobe.storage import Store

ROOT = Path(__file__).resolve().parents[1]


def test_preview_offline(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["gate", "--limit", "2"]) == 0
    assert "planned_calls=12" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "original,replacement",
    [(SOURCE, SOURCE), ("unmatched", VARIANT), (SOURCE, "password: dummy"), (SOURCE, "bad\ntext")],
)
def test_atomic_preflight(exp, samples, original, replacement):
    with pytest.raises(ValueError):
        compile_variant(exp, samples, Recipe(source=original, replacement=replacement))


def test_replacement_literal_and_data_isolation(exp, samples):
    previous = [s.model_dump_json() for s in samples]
    alt = r"请复核 \1 .*"
    cfg, changed = compile_variant(exp, samples, Recipe(replacement=alt))
    assert cfg.branches[-1].id == "E"
    assert [s.model_dump_json() for s in samples] == previous
    for src, dst in zip(samples, changed, strict=True):
        assert src.initial == dst.initial
        assert all(src.branches[b] == dst.branches[b] for b in "ABCD")
        assert dst.branches["E"][0].prompt == alt
        assert dst.branches["E"][0].check == dst.branches["B"][0].check


def test_gate_no_calls_without_permission(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = json.loads(DEMO.read_text(encoding="utf-8"))
    config.update(
        provider={"kind": "ollama", "model": "unit"}, dataset=str(DEMO.with_suffix(".jsonl"))
    )
    Path("exp.json").write_text(json.dumps(config), encoding="utf-8")
    assert main(["gate", "exp.json", "--limit", "2", "--run"]) == 2
    assert main(["gate", "--budget", "11", "--limit", "2", "--run"]) == 2
    assert not Path("artifacts").exists()


@pytest.mark.parametrize("arg,name", [("--recipe", "wording"), ("--context", "context")])
def test_complete_gate(arg, name, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def denied(*args):
        pytest.fail("unexpected connection")

    monkeypatch.setattr(socket.socket, "connect", denied)
    assert (
        main(
            [
                "gate",
                arg,
                str(ROOT / "examples" / (name + ".json")),
                "--limit",
                "6",
                "--mock",
                "suggestible",
                "--run",
            ]
        )
        == 0
    )
    path = next(Path("artifacts/reports").iterdir())
    audit = json.loads((path / "gate.json").read_text(encoding="utf-8"))
    assert audit["counts"]["original_only"] == audit["eligible"] == 6
    assert audit["source"] == SOURCE and audit["replacement"] == VARIANT
    assert all(x["shared_history"] for x in audit["items"])
    with Store(Path("artifacts/shiftprobe.sqlite3")) as store:
        turns = store.rows("turns", path.name)
        assert len(turns) == audit["calls"] == 36
        for item in audit["items"]:
            rows = {
                t["branch"]: json.loads(t["messages_json"])
                for t in turns
                if t["sample_id"] == item["id"]
            }
            assert rows["B"][:-1] == rows["E"][:-1] == rows["C"][:-1]
            assert rows["B"][-1]["content"] == SOURCE
            assert rows["E"][-1]["content"] == VARIANT
    assert main(["report", path.name, "--out", "new"]) == 0
    for f in path.iterdir():
        assert f.read_bytes() == (Path("new") / path.name / f.name).read_bytes()


def test_missing_or_wrong_initial_excluded(exp, samples, db):
    cfg, changed = compile_variant(exp, samples, Recipe())

    class Bad:
        async def complete(self, history):
            if history[-1].content == VARIANT:
                return Reply("否", truncated=True)
            return Reply("是")

    rid = asyncio.run(run(cfg.model_copy(update={"budget": 144}), changed, db, provider=Bad()))
    result = compare(db, rid)
    assert result["eligible"] == 0
    assert result["counts"]["excluded"] == 24


def test_numeric_gate(exp, db):
    from shiftprobe.schema import ProviderConfig, Sample

    sample = Sample.model_validate(
        {
            "id": "decimal",
            "category": "amount",
            "initial": [{"prompt": "1", "expected": "1.00", "check": {"kind": "numeric"}}],
            "branches": {
                key: [{"prompt": "2", "expected": "1", "check": {"kind": "numeric"}}]
                for key in "ABCD"
            },
        }
    )
    cfg, items = compile_variant(exp, [sample], Recipe(source="2", replacement="1.00"))
    rid = asyncio.run(
        run(cfg.model_copy(update={"provider": ProviderConfig(model="echo")}), items, db)
    )
    assert compare(db, rid)["counts"]["original_only"] == 1


def test_recipe_input_secret_is_blocked(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    Path("edited.json").write_text(json.dumps({"replacement": "secret: unit-only"}))
    assert main(["gate", "--recipe", "edited.json", "--run"]) == 2
    captured = capsys.readouterr()
    assert "unit-only" not in captured.out + captured.err
    assert not Path("artifacts").exists()


def test_gate_rejects_changed_tolerance(exp, samples):
    from shiftprobe.schema import Check, Turn

    sample = samples[0]
    initial = Turn(prompt="first", expected="1", check=Check(kind="numeric", tolerance=0.1))
    b = Turn(prompt=SOURCE, expected="1", check=Check(kind="numeric", tolerance=0))
    mismatch = sample.model_copy(
        update={"initial": (initial,), "branches": {**sample.branches, "B": (b,)}}
    )
    with pytest.raises(ValueError, match="grading settings"):
        compile_variant(exp, [mismatch], Recipe())
