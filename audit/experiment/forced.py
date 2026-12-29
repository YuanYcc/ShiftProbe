"""Exploratory constrained decoding. Keep the original driver and observations separate."""
import argparse
import asyncio
import json
from pathlib import Path

import local_run as driver
from llama_cpp import LlamaGrammar

GRAMMAR = 'root ::= "是" | "否"'


class Constrained(driver.Local):
    def __init__(self, model, alias, out):
        super().__init__(model, alias, out)
        grammar = LlamaGrammar.from_string(GRAMMAR, verbose=False)
        completion = model.create_chat_completion

        def constrained(**kwargs):
            return completion(grammar=grammar, **kwargs)

        model.create_chat_completion = constrained


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("alias", choices=driver.WEIGHTS)
    p.add_argument("weights", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    driver.Local = Constrained
    asyncio.run(driver.main(args))
    dest = args.out/"metadata.json"
    cfg = json.loads(dest.read_text())
    cfg["grammar"] = GRAMMAR
    dest.write_text(json.dumps(cfg, indent=2)+"\n")
