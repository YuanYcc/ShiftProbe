"""Secondary batch. Keep the first protocol and driver unchanged."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path

import local_run as driver


def seed2(item, branch):
    stream = "B" if branch == "E" else branch
    return int(hashlib.sha256(f"20261231/{item}/{stream}".encode()).hexdigest()[:7], 16)


def reversed_order():
    design = json.loads(driver.KEY.read_text())
    for row in design.values():
        row["first"] = row["first"][::-1]
    return json.dumps(design, sort_keys=True, indent=2) + "\n"


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("alias", choices=driver.WEIGHTS)
    p.add_argument("weights", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    path = args.out.with_suffix(".order.json")
    with path.open("x", encoding="utf-8") as f:
        f.write(reversed_order())
    driver.KEY = path
    driver.draw_seed = seed2
    asyncio.run(driver.main(args))
