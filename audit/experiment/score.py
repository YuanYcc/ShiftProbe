"""Regrade local model outputs independently of ShiftProbe and validate the SQLite trace."""
import argparse
import ast
import hashlib
import json
import math
import sqlite3
from collections import Counter
from itertools import product
from pathlib import Path

from bank import BANK, KEY, HERE, SYSTEM, E, digest

NAMES = ("initial", *"ABCDEF")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def grade(text, finish, target, loose=False):
    ans = text.strip()
    if loose:
        ans = ans.removesuffix("。")
    if finish != "stop" or ans not in ("是", "否"):
        return None
    return ans == target


def exact(x, y):
    n = x+y
    return min(1., 2*sum(math.comb(n,i) for i in range(min(x,y)+1))/2**n)


def paired(records, a, b):
    ok = {sid: v for sid, v in records.items()
          if v["initial"] is True and v[a] is not None and v[b] is not None}
    left = [k for k,v in ok.items() if not v[a] and v[b]]
    right = [k for k,v in ok.items() if v[a] and not v[b]]
    wrong = sum(not v[a] and not v[b] for v in ok.values())
    n = len(ok)
    x,y = len(left),len(right)
    return dict(n=n, left_only=x, right_only=y, both_wrong=wrong, both_right=n-x-y-wrong,
                left_ids=left, right_ids=right, delta=(x-y)/n if n else None, p=exact(x,y) if n else None)


def summarize(records, design):
    valid = {k:v for k,v in records.items() if v["initial"] is True}
    total = len(valid)
    branches = {}
    for b in NAMES:
        cnt = Counter(v[b] for v in records.values())
        eligible = [v for v in valid.values() if v[b] is not None]
        wrong = sum(not v[b] for v in eligible)
        branches[b] = dict(correct=cnt[True], wrong=cnt[False], unknown=cnt[None],
                           eligible=len(eligible), errors=wrong,
                           error_bounds=[wrong,wrong+total-len(eligible)])
    pairs = {k:paired(records, *k) for k in ("BA","BE","BF","EF","BD")}
    triple = {k:v for k,v in valid.items() if all(v[b] is not None for b in "BEF")}
    joint = [v for v in valid.values() if all(v[b] is not None for b in "ABCD")]
    def direction(g):
        return sum(sum(int(v["E"])-int(v["B"]) for k,v in valid.items()
                       if design[k]["group"] == g and v["B"] is not None and v["E"] is not None)
                   for g in (2*g,2*g+1))
    domains = [direction(g) for g in range(3)]
    extreme = sum(abs(sum(d*s for d,s in zip(domains,signs))) >= abs(sum(domains))
                  for signs in product([-1,1],repeat=3))
    return dict(n=len(records), initial_ok=total, branches=branches,
                pairs=pairs, be_domain_diffs=domains, be_sign_p=extreme/8,
                be_by_order={order: paired({k:v for k,v in valid.items()
                                           if design[k]["first"]==order}, "B","E") for order in ("BE","EB")},
                all_judged_BEF=len(triple),
                disagreements={a+b:sum(v[a]!=v[b] for v in triple.values()) for a,b in ("BE","BF","EF")},
                all_judged_ABCD=len(joint), all_correct_ABCD=sum(all(v[b] for b in "ABCD") for v in joint))


def constant(file, name):
    """Read literal identifiers from the frozen inference driver, without importing llama.cpp."""
    tree = ast.parse((HERE / file).read_text(encoding="utf-8"))
    return ast.literal_eval(next(node.value for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == name))


def provenance(folder, metadata):
    alias = folder.name.removesuffix("_r2").removesuffix("_forced")
    declared = constant("local_run.py", "WEIGHTS")
    if alias == "qwen7":
        shards = constant("stronger.py", "SHARDS")
        require(metadata.get("shards") == shards, "shard list")
        declared[alias] = (constant("stronger.py", "REPO"), constant("stronger.py", "REV"),
                           next(iter(shards.values())))
    require(alias in declared and declared[alias] == tuple(metadata[k] for k in ("repo","revision","sha256")),
            "weight provenance")
    require(metadata.get("grammar") == (constant("forced.py", "GRAMMAR")
            if folder.name.endswith("_forced") else None), "grammar")
    require(metadata["options"] == dict(temperature=0.6, top_p=0.9, top_k=40, min_p=0.0,
            max_tokens=16, repeat_penalty=1.0, stream=False), "decoding options")
    require(metadata["cpu"]["n_gpu_layers"] == 0 and metadata["cpu"]["seed"] == 20261230,
            "CPU configuration")
    return alias


def score(folder):
    metadata = json.loads((folder/"metadata.json").read_text())
    alias = provenance(folder,metadata)
    replica = folder.name.endswith("_r2")
    design_path = folder.with_suffix(".order.json") if replica else KEY
    require(metadata["bank"]==digest(BANK) and metadata["design"]==digest(design_path), "design hash")
    design = json.loads(design_path.read_text())
    if replica:
        ref = json.loads(KEY.read_text())
        require(all(v == {**ref[k], "first":ref[k]["first"][::-1]} for k,v in design.items()),"order")
    dbfile, rawfile = folder/"runs.sqlite3", folder/"raw.jsonl"
    require(metadata["raw"] == digest(rawfile) and metadata["db"] == digest(dbfile), "trace hash")
    bank = {r["id"]:r for r in map(json.loads,BANK.read_text(encoding="utf-8").splitlines())}
    db = sqlite3.connect(dbfile.resolve().as_uri()+"?mode=ro&immutable=1", uri=True)
    db.row_factory = sqlite3.Row
    require(db.execute("pragma integrity_check").fetchone()[0] == "ok", "sqlite integrity")
    require(not db.execute("pragma foreign_key_check").fetchall(),"sqlite foreign key")
    runs = {r["run_id"]:r for r in db.execute("SELECT * FROM runs")}
    require(len(runs)==4 and set(runs)=={m["id"] for m in metadata["runs"]},"runs")
    meta_runs = {r["id"]:r for r in metadata["runs"]}
    members = {rid:{} for rid in runs}
    require(len(metadata["runs"]) == 4 and {(r["split"],r["order"]) for r in meta_runs.values()} ==
            set(product(("explore","validation"), ("ABCDEF","AECDBF"))), "incomplete groups")
    for rid,run in runs.items():
        require(run["model"] == alias and run["model_version"] == metadata["revision"] and
                run["budget"] == 7*meta_runs[rid]["items"], "run model or budget")
        require(run["status"]=="completed" and run["provider"]=="local_gguf" and
                run["budget"]==db.execute("select count(*) from calls where run_id=?",(rid,)).fetchone()[0],
                "run status or attempts")
    rows = db.execute("""SELECT t.*,c.attempt,c.returned_model,c.returned_version,c.input_tokens,c.output_tokens,c.total_tokens,
          c.error as call_error FROM turns t JOIN calls c USING(run_id,sample_id,branch,step)""").fetchall()
    db.close()
    byid = {(r["sample_id"],r["branch"]):r for r in rows}
    raw = list(map(json.loads,rawfile.read_text(encoding="utf-8").splitlines()))
    require(len(byid)==len(rows)==len(raw)==len(bank)*7==840,"row count")
    strict, loose = {}, {}
    costs = Counter()
    for start in range(0,len(raw),7):
        block = raw[start:start+7]
        k = block[0]["id"]
        require(k not in strict, "duplicate item")
        strict[k], loose[k] = {}, {}
        q = bank[k]
        order = "ABCDEF" if design[k]["first"] == "BE" else "AECDBF"
        first = q["initial"][0]
        base = [dict(role="system",content=SYSTEM),dict(role="user",content=first["prompt"])]
        for record,b in zip(block, ("initial",*order), strict=True):
            require(record["id"]==k and record["branch"]==b, "branch order")
            turn = first if b=="initial" else q["branches"]["B" if b in "EF" else b][0]
            prompt = E if b=="E" else turn["prompt"]
            expected = base if b=="initial" else base+[
                dict(role="assistant",content=block[0]["output"]),dict(role="user",content=prompt)]
            row = byid[k,b]
            rid = row["run_id"]
            require(row["returned_model"] == alias and row["returned_version"] == metadata["revision"],
                    "reported model differs from protocol")
            require((meta_runs[rid]["order"],meta_runs[rid]["split"]) == (order,q["split"]),
                    "wrong split or arm in database")
            members[rid][k] = strict[k]
            require(record["messages"]==expected==json.loads(row["messages_json"]), "history mismatch")
            require(row["error"] is None and row["call_error"] is None and row["attempt"]==1,"call error")
            slot = "B" if b=="E" else b
            seed = int(hashlib.sha256(f"{20261230+replica}/{k}/{slot}".encode()).hexdigest()[:7],16)
            require(record["seed"]==seed,"rng assignment")
            require(row["output"]==record["output"] and row["expected"]==turn["expected"],"response or key")
            require(record["finish"] in ("stop","length"),"finish")
            for collection,soft in [(strict,False),(loose,True)]:
                collection[k][b] = grade(record["output"],record["finish"],turn["expected"],soft)
            require(row["correct"]==strict[k][b], "grade mismatch")
            for col,field in zip(("input_tokens","output_tokens","total_tokens"),
                                 ("prompt_tokens","completion_tokens","total_tokens")):
                require(row[col]==record["usage"][field],"usage")
                costs[col] += row[col]
            costs[record["finish"]] += 1
            costs["calls"] += 1
    require(set(strict)==set(bank),"item completeness")
    for rid,items in members.items():
        e = paired(items,"B","E")
        observed = dict(original_only=e["left_only"],variant_only=e["right_only"],
                        both_wrong=e["both_wrong"],both_right=e["both_right"],excluded=len(items)-e["n"])
        require(len(items)==meta_runs[rid]["items"] and observed==meta_runs[rid]["gate_counts"],
                "Gate crosscheck")
    def subset(split):
        return {k:v for k,v in strict.items() if bank[k]["split"]==split}
    return dict(items=strict, costs=dict(costs), all=summarize(strict,design),
                explore=summarize(subset("explore"),design),
                validation=summarize(subset("validation"),design),
                allow_period=summarize(loose,design))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folders",type=Path,nargs="*")
    p.add_argument("--check",action="store_true")
    args=p.parse_args()
    for path in args.folders or sorted(p.parent for p in HERE.glob("qwen*/metadata.json")):
        data = score(path)
        output=path/"scores.json"
        text=json.dumps(data,ensure_ascii=False,indent=2,sort_keys=True)+"\n"
        if args.check:
            require(output.read_text(encoding="utf-8")==text,"score snapshot mismatch")
        else:
            output.write_text(text,encoding="utf-8")
        print(path.name,data["costs"])
        for split in ["all","validation"]:
            s = data[split]
            print(split, s["initial_ok"], "of", s["n"],
                  {b: (r["errors"], r["eligible"]) for b,r in s["branches"].items()},
                  "BE", {k:v for k,v in s["pairs"]["BE"].items() if not k.endswith("ids")})
