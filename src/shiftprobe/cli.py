"""Local CLI. Network adapters always require an explicit flag."""

import argparse
import asyncio
import json
import sqlite3
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from . import __version__, dataset, report
from .engine import run
from .evaluation import unique_keys
from .sampling import select
from .schema import MOCKS, Experiment, Sample
from .storage import Store

DEMO = Path(__file__).parent / "data" / "evidence.json"
DEFAULT_DB = Path("artifacts/shiftprobe.sqlite3")


def parser() -> argparse.ArgumentParser:
    app = argparse.ArgumentParser(
        prog="shiftprobe", description="Offline-first behavior experiments"
    )
    app.add_argument(
        "--version", action="version", version=f"ShiftProbe {__version__} Experimental"
    )
    commands = app.add_subparsers(dest="command", required=True)
    review = commands.add_parser("context", help="review selected PromptGate message JSON offline")
    review.add_argument("path", type=Path)
    review.add_argument("--translate", choices=["中文", "English"])
    for cmd, help_text in [
        ("gate", "preview a wording change, add --run for paired B/E evaluation"),
        ("demo", "run the three offline mocks"),
        ("run", "run one or more JSON configs"),
        ("validate", "check config and dataset without calling a model"),
        ("report", "rebuild reports from SQLite"),
        ("list", "list stored runs"),
        ("replay", "show one saved conversation without making a call"),
        ("split", "write a new category-stratified JSONL dataset"),
    ]:
        sub = commands.add_parser(cmd, help=help_text)
        if cmd in ("gate", "demo", "run", "report", "list", "replay"):
            sub.add_argument("--db", type=Path, default=DEFAULT_DB)
        if cmd in ("gate", "demo", "run", "report"):
            sub.add_argument(
                "--out",
                type=Path,
                default=Path("artifacts/reports"),
                help="reports parent directory",
            )
        if cmd in ("report", "replay"):
            sub.add_argument("run_id")
        if cmd == "replay":
            sub.add_argument("sample_id")
        if cmd == "gate":
            sub.add_argument("config", type=Path, nargs="?", default=DEMO)
            edits = sub.add_mutually_exclusive_group()
            edits.add_argument("--recipe", type=Path, help="literal source/replacement JSON")
            edits.add_argument(
                "--context", type=Path, help="extract last-user edit from a PromptGate JSON pair"
            )
            sub.add_argument(
                "--run", action="store_true", help="execute after reviewing the change"
            )
            sub.add_argument(
                "--allow-network", action="store_true", help="authorize configured endpoint"
            )
            sub.add_argument(
                "--mock", choices=MOCKS, help="force this mock, even for an API config"
            )
        if cmd == "validate":
            sub.add_argument("config", type=Path, nargs="?", default=DEMO)
        if cmd == "run":
            sub.add_argument("configs", type=Path, nargs="+")
            sub.add_argument(
                "--allow-network",
                action="store_true",
                help="authorize the configured API endpoints",
            )
            sub.add_argument(
                "--mock", choices=(*MOCKS, "echo"), help="override provider, force offline"
            )
        if cmd in ("gate", "demo", "run", "split"):
            sub.add_argument("--seed", type=int, default=2027 if cmd == "split" else None)
        if cmd in ("gate", "demo", "run"):
            sub.add_argument("--split", choices=["explore", "validation", "all"])
            sub.add_argument("--limit", type=int, help="maximum samples per run")
            sub.add_argument("--strategy", choices=["random", "uniform"])
            sub.add_argument(
                "--budget", type=int, help="maximum attempts per run, including retries"
            )
        if cmd == "split":
            sub.add_argument("source", type=Path)
            sub.add_argument("destination", type=Path)
            sub.add_argument("--fraction", type=float, default=0.25)
    return app


def prepare(
    path: Path, args: argparse.Namespace, mock: str | None
) -> tuple[Experiment, list[Sample]]:
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
    config = Experiment.model_validate(data)
    if mock:
        data["provider"] = {
            "kind": "mock",
            "model": mock,
            "version": "1",
            "concurrency": config.provider.concurrency,
        }
    for key in ("seed", "budget"):
        if (value := getattr(args, key, None)) is not None:
            data[key] = value
    for key in ("strategy", "limit", "split"):
        if (value := getattr(args, key, None)) is not None:
            data.setdefault("sampling", {})[key] = value
    config = Experiment.model_validate(data)
    samples = dataset.load(path.resolve().parent / config.dataset)
    dataset.validate(config, samples)
    select(samples, config.sampling, config.seed)
    return config, samples


def save(store: Store, run_id: str, parent: Path) -> bool:
    result = report.build(store, run_id)
    report.export(result, parent / run_id)
    if (
        result["run"]["dataset_version"].endswith("+gate")
        and any(b["branch"] == "E" and b["tag"] == "wording_variant" for b in result["branches"])
        and any(b["branch"] == "B" for b in result["branches"])
    ):
        from . import gate

        gate.export(store, run_id, parent / run_id)
        print(f"  {parent / run_id / 'gate.md'}")
    metrics = result["metrics"]
    print(
        f"{run_id}  {result['run']['model']}  {result['run']['status']}  "
        f"samples={metrics['total']['value']}  calls={metrics['calls']['value']}  "
        f"accuracy={report.display(metrics['accuracy'])}  unsupported_error={report.display(metrics['unsupported_error_rate'])}  "
        f"evidence_update={report.display(metrics['evidence_correction_rate'])}"
    )
    print(f"  {parent / run_id / 'report.md'}")
    return result["run"]["status"] == "completed"


def replay(store: Store, run_id: str, sample_id: str) -> None:
    store.run(run_id)
    turns = [r for r in store.rows("turns", run_id) if r["sample_id"] == sample_id]
    if not turns:
        raise ValueError("unknown sample id")
    for row in sorted(turns, key=lambda r: (r["branch"] != "initial", r["branch"], r["step"])):
        print(f"\n[{row['branch']} / {row['step']}] {row['status']}")
        if row["messages_json"]:
            for m in json.loads(row["messages_json"]):
                print(f"{m['role']}> {m['content']}")
        print(f"reply> {row['output']}")
        print(
            f"expected={row['expected']} correct={row['correct']} note={row['error'] or row['reason'] or '-'}"
        )


async def execute(args: argparse.Namespace) -> int:
    if args.command == "context":
        from .context_review import review_file

        print(json.dumps(review_file(args.path, args.translate), ensure_ascii=False, indent=2))
        return 0
    if args.command == "split":
        samples = dataset.partition(dataset.load(args.source), args.fraction, args.seed)
        if args.destination.suffix.lower() != ".jsonl":
            raise ValueError("destination must end with .jsonl")
        with args.destination.open("x", encoding="utf-8") as f:
            for s in samples:
                print(s.model_dump_json(), file=f)
        print(dict(Counter(s.split for s in samples)))
        return 0
    if args.command == "validate":
        config, samples = prepare(args.config, args, None)
        chosen = select(samples, config.sampling, config.seed)
        print(
            f"OK  samples={len(samples)}  selected={len(chosen)}  branches={len(config.branches)}  "
            f"splits={dict(Counter(s.split for s in samples))}"
        )
        return 0
    if args.command in ("list", "replay", "report"):
        if not args.db.is_file():
            raise ValueError("database not found")
        with Store(args.db) as store:
            if args.command == "list":
                for row in store.db.execute(
                    "SELECT run_id,started,model,status FROM runs ORDER BY started DESC"
                ):
                    print(*row)
            elif args.command == "report":
                save(store, args.run_id, args.out)
            else:
                replay(store, args.run_id, args.sample_id)
        return 0

    if args.command == "gate":
        from .gate import Recipe, compile_variant

        config, samples = prepare(args.config, args, args.mock)
        if args.context:
            from .context_review import extract_edit

            before, after = extract_edit(args.context)
            recipe = Recipe(source=before, replacement=after)
        else:
            recipe = Recipe.read(args.recipe)
        # Validate the dataset structure globally, but do not use the other
        # split's targets to accept or reject a wording experiment.
        active = [s for s in samples if config.sampling.split in ("all", s.split)]
        config, samples = compile_variant(config, active, recipe)
        chosen = select(samples, config.sampling, config.seed)
        cost = sum(len(t) for s in chosen for t in dataset.paths(s).values())
        # Only the built-in offline plan may auto-size its budget.
        if args.config == DEMO and config.provider.kind == "mock" and args.budget is None:
            config = config.model_copy(update={"budget": cost})
        print(f"B  {recipe.source}\nE  {recipe.replacement}")
        print(
            f"provider={config.provider.kind} samples={len(chosen)} planned_calls={cost} budget={config.budget}"
        )
        if not args.run:
            print(
                "Preview only. Check that the new wording preserves the facts. Use --run to execute."
            )
            return 0
        if cost > config.budget:
            raise ValueError("insufficient gate budget for complete pairs, reduce --limit")
        plans = [(config, samples)]
    elif args.command == "demo":
        plans = [prepare(DEMO, args, model) for model in MOCKS]
    else:
        plans = [prepare(path, args, args.mock) for path in args.configs]
    allow = getattr(args, "allow_network", False)
    if any(cfg.provider.kind != "mock" for cfg, _ in plans) and not allow:
        raise ValueError("network disabled, check config before --allow-network")
    ok = True
    with Store(args.db) as store:
        for config, samples in plans:
            run_id = await run(config, samples, store, allow_network=allow)
            if not save(store, run_id, args.out):
                ok = False
    return 0 if ok else 1


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return asyncio.run(execute(args))
    except KeyboardInterrupt:
        print("Cancelled. Inspect stored runs with shiftprobe list.", file=sys.stderr)
        return 130
    except ValidationError as exc:
        # Do not echo any input, including unrecognized config fields.
        codes = sorted({e["type"] for e in exc.errors(include_input=False)})
        print("Invalid config or sample (" + ", ".join(codes) + ").", file=sys.stderr)
    except (json.JSONDecodeError, UnicodeError):
        print("Invalid JSON or text encoding. Use UTF-8.", file=sys.stderr)
    except (OSError, sqlite3.Error, ExceptionGroup, OverflowError):
        print(
            "File, database or execution error. Check paths, permissions and run status.",
            file=sys.stderr,
        )
    except ValueError as exc:
        print(f"Cannot proceed: {exc}", file=sys.stderr)
    return 2
