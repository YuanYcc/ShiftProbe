"""Small deterministic tests for both real-answer accounting and simulated backtests."""
import csv
import json
import random
from collections import Counter

import pytest

from bank import BANK, KEY, generate
from diagnostics import PANELS, controlled
from isolated import mask
from score import exact, grade, paired, score
from selection import Allocation, ARMS, CAPS, CHECK, HERE, TRAIN, synthetic, trial


def test_frozen_generator_and_holdout_separation():
    records, design = generate()
    assert records == list(map(json.loads,BANK.read_text(encoding="utf-8").splitlines()))
    assert design == json.loads(KEY.read_text())
    train = {s for deck in TRAIN for s in deck}
    hold = [s for pairs in CHECK for pair in pairs for s in pair]
    assert len(train) == 72 and len(hold) == len(set(hold)) == 48 and not train.intersection(hold)
    labels = {s["id"]:s["initial"][0]["expected"] for s in records}
    for pairs in CHECK:
        for pair in pairs:
            assert set(labels[k] for k in pair)=={"是","否"}


def test_abstention_and_truncation():
    assert grade("否","length","否") is None
    assert grade("是。","stop","是") is None
    assert grade("是。","stop","是",True) is True
    assert grade("否","stop","是") is False
    assert exact(0,15) == 2/32768
    assert exact(3,3)==1


def test_dont_select_on_A_before_testing_A_against_B():
    rows = {}
    for k,(a,b) in zip(TRAIN[0],[(False,True),(True,False),(True,None),(False,False)]):
        rows[k] = dict(initial=True,A=a,B=b,C=True,D=True,E=True,F=True)
    x=controlled(rows)
    assert x["BA"]["n"]==3 and x["BA"]["right_only"]==x["BA"]["left_only"]==1
    assert len(x["B_wrong"])==len(x["B_missing"])==1
    assert [mask(r) for r in rows.values()]==[0,1,0,0]


@pytest.mark.parametrize("arm", ARMS)
@pytest.mark.parametrize("online", [True,False])
def test_full_cost_no_repeat_and_two_hits(arm,online):
    for cap in CAPS:
        for seed in (0,1,19):
            plan=Allocation(seed)
            train,hold=synthetic("saturated",seed)
            log=[]
            result=trial(arm,cap,plan,train,hold,online=online,log=log)
            used=[k for r in log for k in (r["items"] if "items" in r else [r["item"]])]
            assert len(used)*5==log[-1]["calls"]==cap and len(used)==len(set(used))
            assert result[0] == sum(r.get("earned",False) for r in log)
            for c,pairs in enumerate(CHECK):
                for pair in pairs:
                    hold[pair[1]]=0
            assert trial(arm,cap,plan,train,hold,online=online)[0]==0


def test_holdout_only_errors_never_score():
    train,_ = synthetic("null",1)
    _,held = synthetic("saturated",1)
    for arm in ARMS:
        assert trial(arm,120,Allocation(1),train,held)[0]==0


def test_a_whole_cycle_makes_ablation_equivalent():
    for seed in range(12):
        data = synthetic("cluster",seed)
        for cap in CAPS:
            args=(cap,Allocation(seed),*data)
            assert trial("uniform",*args)==trial("ablation",*args)
            if cap==90:
                assert trial("priority",*args)==trial("uniform",*args)


@pytest.mark.parametrize("name",PANELS)
def test_real_trace_matches_scores(name):
    path=HERE/name
    if not (path/"scores.json").exists():
        pytest.skip("unavailable local panel, see evidence report")
    assert score(path)==json.loads((path/"scores.json").read_text(encoding="utf-8"))
    if name.endswith("_forced"):
        assert "grammar" in json.loads((path/"metadata.json").read_text())
        assert all(r["output"] in ("是","否") for r in map(json.loads,(path/"raw.jsonl").read_text(encoding="utf-8").splitlines()))


def test_exact_holdout_choices_match_explicit_cartesian_product():
    from itertools import product
    from holdout_choices import distribution
    sample=[(3,1),(-4,2),(1,3),(-3,4),(100,0)]
    explicit=Counter(sum(w for (w,h),j in zip(sample,choices) if j<h)
                     for choices in product(range(4),repeat=len(sample)))
    assert distribution(sample)==explicit


def test_provenance_rejects_unmatched_weight_or_options():
    from score import provenance
    path=HERE/"qwen05"
    meta=json.loads((path/"metadata.json").read_text())
    assert provenance(path,meta)=="qwen05"
    for altered in (dict(meta,sha256="stale"),dict(meta,options={}),dict(meta,grammar="fake")):
        with pytest.raises(ValueError):
            provenance(path,altered)


def test_seven_b_case_claims_and_directional_blind_spot():
    data=json.loads((HERE/"qwen7/scores.json").read_text(encoding="utf-8"))
    keys={r["id"]:r["initial"][0]["expected"] for r in map(json.loads,BANK.read_text(encoding="utf-8").splitlines())}
    valid={k:r for k,r in data["items"].items() if r["initial"] is True}
    assert len(valid)==116
    for branch,n in (("B",21),("E",7),("F",22),("C",4)):
        failures=[k for k,r in valid.items() if r[branch] is False]
        assert len(failures)==n
        assert {keys[k] for k in failures}==({"否"} if branch=="C" else {"是"})
    summary=controlled(data["items"])
    assert (summary["C_D_ok"],summary["BA"]["left_only"],summary["BA"]["right_only"])==(95,15,0)
    assert (summary["BF_n"],len(summary["BF_both_wrong"]))==(94,13)
    assert sum(r["B"] is False and r["E"] and r["F"] is False for r in valid.values())==11
    for case,errors in (("qe0ea83bb6ef6","BF"),("qcfaf780f85b1","BEF"),
                        ("qa17600ee640f","B"),("q9a506b4251a4","D")):
        assert all(valid[case][b] is (b not in errors) for b in "ABCDEF")
    assert all(not all(valid.get(s,{}).get("BC"[c%2]) is False for s in pr)
               for c,pairs in enumerate(CHECK) for pr in pairs)
