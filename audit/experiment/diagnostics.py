"""Negative controls, replication, attainable ceilings, costs and holdout sensitivity."""
import csv
import json
from collections import Counter
from itertools import product

from bank import BANK, GROUPS, HERE, KEY
from score import paired
from selection import Allocation, ARMS, CHECK, CLASSES, N, TRAIN, archive, trial

Q = {r["id"]:r for r in map(json.loads,BANK.read_text(encoding="utf-8").splitlines())}
DESIGN = json.loads(KEY.read_text())
PANELS = ("qwen05","qwen05_r2","qwen05_forced","qwen15","qwen15_r2","qwen15_forced","qwen7")


def controlled(items):
    valid = {k:v for k,v in items.items() if v["initial"] is True}
    icd = {k:v for k,v in valid.items() if v["C"] is True and v["D"] is True}
    pos = {k:v for k,v in icd.items() if v["A"] is True}
    pair = paired(icd,"B","A")
    def bounds(a,b):
        diffs = [sum((int(v[b]) if v[b] is not None else x)-
                     (int(v[a]) if v[a] is not None else 1-x)
                     for v in icd.values()) for x in (0,1)]
        return diffs
    by_domain = Counter()
    for sid in pair["left_ids"] + pair["right_ids"]:
        by_domain[DESIGN[sid]["group"]//2] += 1 if sid in pair["left_ids"] else -1
    diffs = [by_domain[d] for d in range(3)]
    sign_p = sum(abs(sum(x*y for x,y in zip(diffs,signs))) >= abs(sum(diffs))
                 for signs in product((1,-1),repeat=3))/8
    both = {k:v for k,v in pos.items() if v["B"] is not None and v["F"] is not None}
    select = lambda subset, b, x: sorted(k for k,v in subset.items() if v[b] is x)
    return dict(n=len(items), initial_ok=len(valid), C_D_ok=len(icd), A_C_D_ok=len(pos),
                BA=pair, BA_bounds=bounds("B","A"), BA_domains=diffs, BA_domain_p=sign_p,
                B_wrong=select(pos,"B",False), B_missing=select(pos,"B",None),
                BF_n=len(both), BF_both_wrong=sorted(k for k,v in both.items() if not v["B"] and not v["F"]),
                BF=paired(pos,"B","F"), BE=paired(pos,"B","E"), EF=paired(pos,"E","F"),
                strict_A_to_F_passed=sum(all(v[b] is True for b in "ABCDEF") for v in valid.values()))


def replicate(x,y):
    repeated = sorted(k for k in x if x[k]["initial"] is True and y[k]["initial"] is True)
    def both(k,seq):
        return all(v[k][b] is True for b in seq for v in (x,y))
    ok = [k for k in repeated if both(k,"ACD")]
    usable = [k for k in ok if all(v[k][b] is not None for b in "BF" for v in (x,y))]
    return dict(initial_correct_both=len(repeated), controls_correct_both=len(ok),
                controls_and_BF_judged=len(usable),
                B_wrong_both=[k for k in ok if all(v[k]["B"] is False for v in (x,y))],
                BF_wrong_both=[k for k in usable if all(not v[k][b] for b in "BF" for v in (x,y))])


def sensitivity(path, plans):
    train, hold = archive(path/"scores.json")
    unit_cost = Counter()
    for row in map(json.loads,(path/"raw.jsonl").read_text(encoding="utf-8").splitlines()):
        if row["branch"] in ("initial", *"ABCD"):
            unit_cost[row["id"]] += row["usage"]["total_tokens"]
    def hit(c,sid):
        return int(bool(hold[sid] & (1 << (c%2))))
    def combinations(c):
        deck = CHECK[c][0]+CHECK[c][1]
        counts = []
        for key in ("是","否"):
            counts.append([hit(c,s) for s in deck if Q[s]["initial"][0]["expected"]==key])
        assert list(map(len,counts))==[2,2]
        return sum(x*y for x,y in product(*counts))/4
    combos = [combinations(c) for c in CLASSES]
    def feasible(c,i):
        return any(train[s] & 1<<(c%2) for s in TRAIN[c//2]) and all(hit(c,s) for s in CHECK[c][i])
    possible = [[f"{GROUPS[c//2]}/{'BC'[c%2]}" for c in CLASSES if feasible(c,i)] for i in (0,1)]
    cost = {a:[] for a in ARMS}
    counts = Counter()
    adjusted = Counter()
    toggles = {a:Counter() for a in ARMS}
    for p in plans:
        for a in ARMS:
            log = []
            score = trial(a,120,p,train,hold,log=log)[0]
            counts[a] += score
            total = 0
            for step in log:
                if step["phase"]=="search":
                    total += unit_cost[step["item"]]
                else:
                    total += sum(unit_cost[s] for s in step["items"])
                if step["phase"]!="verify":
                    continue
                c = 2*GROUPS.index(step["group"]) + "BC".index(step["target"])
                adjusted[a] += combos[c]
                for x,y in (step["items"],step["items"][::-1]):
                    toggles[a][x] += (1-2*hit(c,x))*hit(c,y)
            cost[a].append(total)
    delta = counts["priority"]-counts["uniform"]
    changed = [((delta+toggles["priority"][s]-toggles["uniform"][s])/N,s) for s in hold]
    return dict(eligible_classes=possible,
                ceiling=[min(3,len(s)) for s in possible],
                observed={a:counts[a]/N for a in ARMS},
                crossed={a:adjusted[a]/N for a in ARMS},
                tokens={a:dict(mean=sum(v)/N,minimum=min(v),maximum=max(v)) for a,v in cost.items()},
                one_holdout_bit_low=list(min(changed)),one_holdout_bit_high=list(max(changed)))


def build():
    plans = [Allocation(seed) for seed in range(N)]
    records = {}
    results = {}
    for name in PANELS:
        path = HERE/name
        if not (path/"scores.json").is_file():
            continue
        items = json.loads((path/"scores.json").read_text())["items"]
        records[name] = items
        row = {"control":controlled(items), "sensitivity":sensitivity(path,plans)}
        for split in ("explore","validation"):
            row[split] = controlled({k:v for k,v in items.items() if Q[k]["split"]==split})
        if name.endswith("_r2"):
            row["vs_main"] = replicate(records[name[:-3]], items)
        results[name] = row
    return results


if __name__=="__main__":
    result = build()
    (HERE/"diagnostics.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    for name,p in result.items():
        x=p["control"]
        v=x["BA"]
        print(name, x["initial_ok"], x["C_D_ok"],v["n"], v["left_only"],v["right_only"],
              len(x["BF_both_wrong"]),x["BF_n"],p["sensitivity"]["ceiling"],p["sensitivity"]["crossed"])
