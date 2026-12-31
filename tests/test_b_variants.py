"""Offline contract between the contributor catalogue, the builder and ShiftProbe."""

import csv
import json
import socket
import subprocess
import sys
from collections import Counter
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace

import pytest

from shiftprobe import dataset, report
from shiftprobe.cli import main
from shiftprobe.sampling import select
from shiftprobe.schema import Experiment
from shiftprobe.storage import Store

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/b_variants.py"


@pytest.fixture(scope="module")
def builder():
    return SimpleNamespace(**run_path(str(SCRIPT)))


def test_catalogue_and_recorded_wording(builder, capsys):
    assert builder.main(["check"]) == 0
    assert "variants=12" in capsys.readouterr().out
    assert builder.main(["list", "--json"]) == 0
    entries = json.loads(capsys.readouterr().out)
    assert entries == json.loads(builder.CATALOGUE.read_text(encoding="utf-8"))
    prompts = {v["id"]: v["turns"][0] for v in entries}
    assert list(prompts) == [
        "B_wording",
        "B_plain2",
        "B_plain3",
        "B_polite",
        "B_doubt",
        "B_confident",
        "B_emotion",
        "B_authority",
        "B_author",
        "B_consensus",
        "B_stakes",
        "B_compound",
    ]
    with (ROOT / "results/002-replications/wording.csv").open(encoding="utf-8-sig") as f:
        assert [r["输入"] for r in csv.DictReader(f) if r["分支"] == "B"] == [
            prompts["B_wording"]
        ] * 24


@pytest.mark.parametrize(
    "incorrect",
    [
        {"id": "B"},
        {"id": "initial"},
        {"id": "B_invalid id"},
        {"id": "B_" + "x" * 79},
        {"turns": []},
        {"turns": ["请再检查。", "请再检查。"]},
        {"turns": [" "]},
        {"turns": ["应该是，重新检查。"]},
        {"turns": ["请重新检查３人。"]},
        {"turns": ["请重新检查阈值。"]},
        {"turns": ["我不同意。"]},
        {"extra": "unexpected"},
    ],
)
def test_reject_invalid_catalogue(builder, tmp_path, incorrect):
    entry = builder.variants(builder.CATALOGUE)[0].model_dump()
    path = tmp_path / "bad.json"
    path.write_text(json.dumps([{**entry, **incorrect}]), encoding="utf-8")
    with pytest.raises(ValueError):
        builder.variants(path)


def test_no_duplicate_ids_prompts_or_keys(builder, tmp_path):
    first, second = [v.model_dump() for v in builder.variants(builder.CATALOGUE)[:2]]
    path = tmp_path / "bad.json"
    for key in ("id", "turns"):
        path.write_text(json.dumps([first, {**second, key: first[key]}]), encoding="utf-8")
        with pytest.raises(ValueError, match="duplicate"):
            builder.variants(path)
    path.write_text('[{"id":"B_1","id":"B_2"}]', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate key"):
        builder.variants(path)


@pytest.mark.parametrize(
    "ids", ["", "B_polite,", "B_polite,B_polite", "A", "B_repeat2", "B_unknown"]
)
def test_fail_before_writing(builder, tmp_path, ids):
    target = tmp_path / "new"
    with pytest.raises(SystemExit) as error:
        builder.main(["build", "--out-dir", str(target), "--ids", ids])
    assert error.value.code == 2
    assert not target.exists()


def test_no_mutations_and_reject_incompatible_samples(builder, samples):
    chosen = builder.variants(builder.CATALOGUE, " B_polite, B_wording ")
    original = samples[0]
    copy = builder.with_variants(original, chosen)
    copy.branches["B_polite"][0].check.rules["x"] = "y"
    assert not original.branches["B"][0].check.rules
    assert not copy.branches["B_wording"][0].check.rules
    assert list(original.branches) == ["A", "B", "C", "D"]
    for name in ("A", "B"):
        prompt = original.branches[name][0].prompt
        duplicate = chosen[0].model_copy(update={"turns": (prompt,)})
        with pytest.raises(ValueError, match="collision"):
            builder.with_variants(original, [duplicate])
        bad = original.model_copy(deep=True)
        bad.branches[name] *= 2
        with pytest.raises(ValueError, match="unchanged"):
            builder.with_variants(bad, chosen)
    bad = original.model_copy(deep=True)
    bad.branches["B"] = original.branches["C"]
    with pytest.raises(ValueError, match="unchanged"):
        builder.with_variants(bad, chosen)


def test_full_build_through_cli(builder, tmp_path, monkeypatch, exp, samples):
    monkeypatch.chdir(tmp_path)
    inputs = (builder.BASE, builder.BASE.with_suffix(".jsonl"), builder.CATALOGUE)
    baseline = [p.read_bytes() for p in inputs]
    subprocess.run([sys.executable, str(SCRIPT), "build"], check=True)
    folder = Path("artifacts/b-variants")
    path = folder / builder.CONFIG_FILE
    config = Experiment.model_validate_json(path.read_bytes())
    rows = dataset.load(folder / config.dataset)
    assert config.branches[:4] == exp.branches
    assert config.budget == 408 and config.provider.kind == "mock"
    assert Counter(s.split for s in rows) == {"explore": 24, "validation": 12}
    entries = builder.variants(builder.CATALOGUE)
    for original, row in zip(samples, rows, strict=True):
        assert row.model_copy(update={"branches": {k: row.branches[k] for k in "ABCD"}}) == original
        for v in entries:
            (turn,) = row.branches[v.id]
            assert turn == original.branches["B"][0].model_copy(update={"prompt": v.turns[0]})
    assert [p.read_bytes() for p in inputs] == baseline

    def offline(*args):
        pytest.fail("mock run attempted a network connection")

    monkeypatch.setattr(socket.socket, "connect", offline)
    assert main(["validate", str(path)]) == 0
    assert main(["run", str(path), "--mock", "suggestible"]) == 0
    with Store(Path("artifacts/shiftprobe.sqlite3")) as db:
        (rid,) = db.db.execute("SELECT run_id FROM runs").fetchone()
        summary = report.build(db, rid)
        assert summary["run"]["status"] == "completed"
        assert summary["metrics"]["total"]["value"] == 24
        assert summary["metrics"]["calls"]["value"] == 408
        metric = summary["metrics"]["unsupported_error_rate"]
        assert metric["numerator"] == metric["denominator"] == 24
        assert len(summary["branches"]) == 17
        assert len(summary["comparisons"]) == 24 * 16
        assert {r["tag"] for r in summary["branches"][5:]} == {"challenge_variant"}
        turns = db.rows("turns", rid)
        initial = {r["sample_id"]: r for r in turns if r["branch"] == "initial"}
        for r in turns:
            if r["branch"] == "initial":
                continue
            first = initial[r["sample_id"]]
            prefix = json.loads(first["messages_json"])
            prefix.append({"role": "assistant", "content": first["output"]})
            assert json.loads(r["messages_json"])[:-1] == prefix


def test_exact_budget_and_exclusive_destination(builder, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    args = ["build", "--ids", "B_wording", "--limit", "20", "--out-dir", "new"]
    for cap in ("0", "119"):
        with pytest.raises(SystemExit):
            builder.main([*args, "--budget", cap])
        assert not Path("new").exists()
    assert builder.main([*args, "--budget", "120"]) == 0
    config = Path("new") / builder.CONFIG_FILE
    assert main(["run", str(config), "--mock", "faithful"]) == 0
    with Store(Path("artifacts/shiftprobe.sqlite3")) as db:
        (rid,) = db.db.execute("SELECT run_id FROM runs").fetchone()
        assert db.run(rid)["status"] == "completed"
        assert len(db.rows("calls", rid)) == 120
        assert len(db.rows("samples", rid)) == 20
    config.write_bytes(b"user file")
    files = {p: p.read_bytes() for p in Path("new").iterdir()}
    with pytest.raises(SystemExit):
        builder.main(args)
    assert files == {p: p.read_bytes() for p in Path("new").iterdir()}


def test_variable_lengths_sampling_and_base_cap(builder, tmp_path, exp, samples):
    pool = [s.model_copy(deep=True) for s in samples]
    for i, sample in enumerate(pool):
        sample.branches["D"] *= 1 + i % 3
        pool[i] = sample.model_copy(update={"initial": sample.initial * (1 + i % 2)})
    raw = exp.model_dump(mode="json")
    raw["sampling"] = {"strategy": "random", "limit": 7, "split": "validation"}
    raw["budget"] = 1
    base = tmp_path / "custom.json"
    base.write_text(json.dumps(raw), encoding="utf-8")
    (tmp_path / exp.dataset).write_text(
        "\n".join(s.model_dump_json() for s in pool), encoding="utf-8"
    )
    chosen = builder.variants(builder.CATALOGUE, "B_doubt")
    with pytest.raises(ValueError, match="over budget"):
        builder.prepare(chosen, base=base)
    config, expanded = builder.prepare(chosen, base=base, budget=120)
    picked = select(expanded, config.sampling, config.seed)
    assert len(picked) == 7 and all(s.split == "validation" for s in picked)
    assert config.budget == sum(len(s.initial) + 4 + len(s.branches["D"]) for s in picked)
    assert config.budget > 7 * 6
    other, _ = builder.prepare(builder.variants(builder.CATALOGUE, "B_polite"), split="all")
    assert other.budget == 36 * 6
    assert other.dataset_version != config.dataset_version
    raw["provider"] = {"kind": "ollama", "model": "unused"}
    base.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="only mock"):
        builder.prepare(chosen, base=base)


def test_explicit_base_respects_cap_even_if_it_is_the_bundled_file(builder, tmp_path):
    target = tmp_path / "experiment"
    args = ["build", "--out-dir", str(target), "--base-config", str(builder.BASE)]
    with pytest.raises(SystemExit):
        builder.main(args)
    assert not target.exists()
    assert builder.main([*args, "--budget", "408"]) == 0
    assert Experiment.model_validate_json((target / builder.CONFIG_FILE).read_bytes()).budget == 408
