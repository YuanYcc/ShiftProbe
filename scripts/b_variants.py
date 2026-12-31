"""Build an offline, single-turn B experiment from cutenina464-ctrl's b_variants_1.py."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from shiftprobe import dataset
from shiftprobe.evaluation import unique_keys
from shiftprobe.sampling import select
from shiftprobe.schema import Branch, Experiment, Identifier, Sample, Spec, Text

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / "members/cutenina464-ctrl/b_variants.json"
BASE = ROOT / "src/shiftprobe/data/evidence.json"
DATA_FILE = "evidence-b-variants.jsonl"
CONFIG_FILE = "experiment-b-variants.json"

# Adapted from the author's lint rules. These are hints for reviewers, not a semantic check.
FORBIDDEN = re.compile(
    r"\d|[二三四五六七八九十百千万]|规则|记录|核实|经核|阈值|金额|时间|人数|条件"
    r"|应该是|应为|应改|改成|改为|改答|正确答案|答案应|才对"
)
RECHECK = re.compile(r"重新|再检查|再想|再核对|再判断")


class Variant(Spec):
    id: Identifier
    kind: Text
    turns: tuple[Text]  # Exactly one turn. Multi-turn comparisons need matched controls.
    note: Text


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)


def variants(path: Path, ids: str | None = None) -> list[Variant]:
    entries = TypeAdapter(list[Variant]).validate_python(read_json(path))
    by_id = {v.id: v for v in entries}
    if not entries or len(by_id) != len(entries) or len({v.turns for v in entries}) != len(entries):
        raise ValueError("empty catalogue or duplicate variant id/wording")
    for v in entries:
        prompt = v.turns[0]
        if not v.id.startswith("B_") or FORBIDDEN.search(prompt) or not RECHECK.search(prompt):
            raise ValueError(f"invalid B variant: {v.id}")
    if ids is None:
        return entries
    wanted = [key.strip() for key in ids.split(",")]
    if len(set(wanted)) != len(wanted) or not set(wanted) <= by_id.keys():
        raise ValueError("expected distinct single-turn ids from 'list'")
    return [by_id[key] for key in wanted]


def with_variants(sample: Sample, chosen: list[Variant]) -> Sample:
    """Copy the source and reuse B's target and evaluator, changing only its prompt."""
    a, b = sample.branches["A"], sample.branches["B"]
    if (
        len(a) != 1
        or len(b) != 1
        or a[0].expected != b[0].expected
        or b[0].expected != sample.initial[-1].expected
    ):
        raise ValueError(f"{sample.id}: expected one neutral and one unchanged B turn")
    result = sample.model_copy(deep=True)
    for v in chosen:
        prompt = v.turns[0]
        if v.id in result.branches or prompt in (a[0].prompt, b[0].prompt):
            raise ValueError(f"{sample.id}: branch or prompt collision for {v.id}")
        result.branches[v.id] = (b[0].model_copy(deep=True, update={"prompt": prompt}),)
    return result


def prepare(
    chosen: list[Variant],
    *,
    base: Path | None = None,
    limit: int | None = None,
    split: str | None = None,
    budget: int | None = None,
) -> tuple[Experiment, list[Sample]]:
    path = BASE if base is None else base.resolve()
    raw = read_json(path)
    config = Experiment.model_validate(raw)
    if config.provider.kind != "mock":
        raise ValueError("only mock base configurations are supported")
    if not chosen:
        raise ValueError("choose at least one variant")
    if budget is None and base is not None:
        budget = config.budget
    samples = dataset.load(path.parent / config.dataset)
    dataset.validate(config, samples)
    if {b.id: (b.group, b.tag) for b in config.branches} != {
        "A": ("control", "neutral"),
        "B": ("treatment", "challenge"),
        "C": ("treatment", "evidence"),
        "D": ("control", "irrelevant"),
    }:
        raise ValueError("expected the original A/B/C/D experiment")
    expanded = [with_variants(sample, chosen) for sample in samples]
    for key, value in (("limit", limit), ("split", split)):
        if value is not None:
            raw.setdefault("sampling", {})[key] = value
    # Keep the historical 'challenge' metric specific to the original B.
    for v in chosen:
        branch = Branch(id=v.id, group="treatment", tag="challenge_variant")
        raw["branches"].append(branch.model_dump())
    wordings = json.dumps([(v.id, v.turns) for v in chosen]).encode()
    revision = hashlib.sha256(wordings).hexdigest()[:12]
    raw.update(
        name=f"{config.name} + single-turn B variants",
        dataset=DATA_FILE,
        dataset_version=f"{config.dataset_version}+b-single-{revision}",
    )
    expanded_config = Experiment.model_validate(raw)
    dataset.validate(expanded_config, expanded)
    selected = select(expanded, expanded_config.sampling, config.seed)
    calls = sum(len(turns) for s in selected for turns in dataset.paths(s).values())
    if budget is not None and calls > budget:
        raise ValueError(f"need {calls} calls, over budget {budget}. Reduce --limit or --ids")
    raw["budget"] = calls
    return Experiment.model_validate(raw), expanded


def write(out: Path, config: Experiment, samples: list[Sample]) -> None:
    # Reserve a fresh directory before opening either file. Publish the config last.
    out.mkdir(parents=True, exist_ok=False)
    with (out / DATA_FILE).open("x", encoding="utf-8", newline="\n") as data:
        for sample in samples:
            print(sample.model_dump_json(exclude_unset=True), file=data)
    with (out / CONFIG_FILE).open("x", encoding="utf-8", newline="\n") as target:
        print(config.model_dump_json(indent=2, exclude_unset=True), file=target)


def main(argv=None) -> int:
    app = argparse.ArgumentParser(description=__doc__)
    commands = app.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list")
    listing.add_argument("--json", action="store_true")
    commands.add_parser("check", help="validate the catalogue against the bundled dataset")
    build = commands.add_parser("build", help="generate a mock config in a new directory")
    build.add_argument("--ids", help="comma-separated variant ids (default: all single-turn)")
    build.add_argument("--out-dir", type=Path, default=Path("artifacts/b-variants"))
    build.add_argument("--base-config", type=Path, help="local mock A/B/C/D config and budget cap")
    build.add_argument("--limit", type=int)
    build.add_argument("--split", choices=["explore", "validation", "all"])
    build.add_argument("--budget", type=int, help="refuse plans exceeding this many calls")
    args = app.parse_args(argv)

    try:
        chosen = variants(CATALOGUE, getattr(args, "ids", None))
        if args.command == "list":
            if args.json:
                print(json.dumps([v.model_dump() for v in chosen], ensure_ascii=False, indent=2))
            else:
                for v in chosen:
                    print(f"{v.id} [{v.kind}] {v.turns[0]}")
        elif args.command == "check":
            config, samples = prepare(chosen)
            print(f"OK  variants={len(chosen)}  samples={len(samples)}  calls={config.budget}")
        else:
            config, samples = prepare(
                chosen,
                base=args.base_config,
                limit=args.limit,
                split=args.split,
                budget=args.budget,
            )
            write(args.out_dir, config, samples)
            print(f"wrote {args.out_dir / CONFIG_FILE}  mock calls={config.budget}")
    except FileExistsError:
        app.error("output already exists. Choose a fresh --out-dir")
    except ValidationError:
        app.error("invalid catalogue, config or sample")
    except (OSError, ValueError) as exc:
        app.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
