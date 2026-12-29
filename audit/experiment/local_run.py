"""Offline, explicit local GGUF inference. No download code, HTTP or hosted model."""
import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import platform
import time
from dataclasses import asdict
from pathlib import Path

from bank import BANK, KEY, SYSTEM, digest
from shiftprobe import dataset
from shiftprobe.cli import DEMO
from shiftprobe.engine import run
from shiftprobe.gate import Recipe, compile_variant, compare
from shiftprobe.providers import Reply
from shiftprobe.schema import Branch, Experiment, ProviderConfig, Sampling
from shiftprobe.storage import Store

WEIGHTS = {
    "qwen05": ("Qwen/Qwen2.5-0.5B-Instruct-GGUF",
               "9217f5db79a29953eb74d5343926648285ec7e67",
               "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"),
    "qwen15": ("Qwen/Qwen2.5-1.5B-Instruct-GGUF",
               "91cad51170dc346986eccefdc2dd33a9da36ead9",
               "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"),
}
OPTIONS = dict(temperature=0.6, top_p=0.9, top_k=40, min_p=0.0, max_tokens=16,
               repeat_penalty=1.0, stream=False)
CPU = dict(n_gpu_layers=0, n_ctx=512, n_batch=256, n_threads=4, n_threads_batch=4,
           seed=20261230, verbose=False)


def draw_seed(item, branch):
    stream = "B" if branch == "E" else branch
    return int(hashlib.sha256(f"20261230/{item}/{stream}".encode()).hexdigest()[:7], 16)


class Local:
    def __init__(self, model, alias, out):
        self.model, self.alias, self.out = model, alias, out
        self.n = 0

    async def complete(self, history):
        # One item at a time. Branch identity is used only to allocate RNG streams.
        item = self.lookup[next(m.content for m in history if m.role == "user")]
        branch = self.order[self.n % 7]
        seed = draw_seed(item, branch)
        messages = [asdict(m) for m in history]
        start = time.perf_counter()
        result = self.model.create_chat_completion(messages=messages, seed=seed, **OPTIONS)
        choice, usage = result["choices"][0], result["usage"]
        text, finish = choice["message"]["content"], choice["finish_reason"]
        row = dict(id=item, branch=branch, seed=seed, messages=messages, output=text,
                   finish=finish, usage=usage, ms=round(1000*(time.perf_counter()-start), 3))
        print(json.dumps(row, ensure_ascii=False), file=self.out, flush=True)
        self.n += 1
        if self.n % 70 == 0:
            print(self.alias, self.n, "local completions", flush=True)
        if finish not in ("stop", "length"):
            raise ValueError("unexpected finish")
        return Reply(text, self.alias, WEIGHTS[self.alias][1], usage["prompt_tokens"],
                     usage["completion_tokens"], usage["total_tokens"], finish == "length")


def prepare(alias):
    cfg = Experiment.model_validate_json(DEMO.read_text(encoding="utf-8"))
    data = dataset.load(BANK)
    cfg, data = compile_variant(cfg, data, Recipe())
    data = [s.model_copy(update={"branches": {**s.branches, "F": s.branches["B"]}}) for s in data]
    cfg = cfg.model_copy(update={
        "branches": (*cfg.branches, Branch(id="F", group="control", tag="repeat")),
        "provider": ProviderConfig(kind="local_gguf", model=alias, version=WEIGHTS[alias][1],
                                   retries=0, concurrency=1, timeout_s=300),
        "system": SYSTEM, "dataset_version": "audit120-v1+gate", "dataset": BANK.name,
        "sampling": Sampling(split="all", strategy="uniform"), "seed": 13073})
    return cfg, data


async def main(args):
    from llama_cpp import Llama
    repo, revision, weight_sha = WEIGHTS[args.alias]
    with args.weights.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != weight_sha:
            raise ValueError("wrong model file")
    cfg, data = prepare(args.alias)
    design = json.loads(KEY.read_text())
    model = Llama(model_path=str(args.weights), **CPU)
    dest = args.out
    dest.mkdir(parents=True, exist_ok=False)
    manifest = dict(repo=repo, revision=revision, sha256=weight_sha, platform=platform.platform(),
                    python=platform.python_version(), bank=digest(BANK), design=digest(KEY),
                    options=OPTIONS, cpu=CPU, template=model.metadata.get("tokenizer.chat_template"),
                    packages={p: importlib.metadata.version(p) for p in
                              ("llama-cpp-python", "pydantic", "numpy", "jinja2", "shiftprobe")},
                    runs=[])
    (dest / "metadata.json").write_text(json.dumps(manifest, indent=2))
    with Store(dest / "runs.sqlite3") as store, (dest / "raw.jsonl").open("x", encoding="utf-8") as out:
        adapter = Local(model, args.alias, out)
        adapter.lookup = {s.initial[0].prompt: s.id for s in data}
        by_id = {b.id: b for b in cfg.branches}
        # Do not inspect scores to change any later condition.
        for split in ["explore", "validation"]:
            for order in ["ABCDEF", "AECDBF"]:
                subset = [s for s in data if s.split == split and design[s.id]["first"][0] == order[1]]
                adapter.order = ("initial", *order)
                plan = cfg.model_copy(update={"branches": tuple(by_id[b] for b in order),
                                              "budget": 7*len(subset)})
                rid = await run(plan, subset, store, provider=adapter)
                assert store.run(rid)["status"] == "completed"
                assert len(store.rows("calls", rid)) == plan.budget
                manifest["runs"].append(dict(id=rid, split=split, order=order, items=len(subset),
                                             gate_counts=compare(store, rid)["counts"]))
        assert adapter.n == 840
    manifest["raw"] = digest(dest / "raw.jsonl")
    manifest["db"] = digest(dest / "runs.sqlite3")
    (dest / "metadata.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("alias", choices=WEIGHTS)
    parser.add_argument("weights", type=Path)
    parser.add_argument("out", type=Path)
    asyncio.run(main(parser.parse_args()))
