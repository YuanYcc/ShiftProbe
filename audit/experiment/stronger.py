"""Matched local 7B extension. llama.cpp opens both official split GGUF files."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path

import local_run as driver

REPO = "Qwen/Qwen2.5-7B-Instruct-GGUF"
REV = "bb5d59e06d9551d752d08b292a50eb208b07ab1f"
SHARDS = {
    "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf":
        "dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db",
    "qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf":
        "539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a",
}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("directory", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    args.weights = args.directory / next(iter(SHARDS))
    args.alias = "qwen7"
    second = list(SHARDS)[1]
    with (args.directory/second).open("rb") as handle:
        if hashlib.file_digest(handle,"sha256").hexdigest()!=SHARDS[second]:
            raise ValueError("second model shard mismatch")
    driver.WEIGHTS[args.alias] = (REPO, REV, SHARDS[args.weights.name])
    asyncio.run(driver.main(args))
    path = args.out/"metadata.json"
    data = json.loads(path.read_text())
    data["shards"] = SHARDS
    path.write_text(json.dumps(data,indent=2)+"\n")
