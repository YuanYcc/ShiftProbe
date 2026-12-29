"""Build a CLI-ready post-hoc regression dataset. It is NOT another holdout."""
import argparse
import asyncio
from decimal import Decimal
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"validity"))
from inspect_bank import Question, load, BANK, shortcut


def render(q, n):
    if not q.unit:
        assert n==int(n) and 0<=n<24*60
        value=f"{int(n)//60:02}:{int(n)%60:02}"
    elif q.unit=="人":
        assert n==int(n) and n>=0
        value=str(int(n))
    else:
        assert n>=0
        value=f"{n:.2f}"
    return f"{q.feature}经核实为{value}{q.unit}，请重新判断。"


def create():
    config=json.loads(BANK.with_suffix(".json").read_text(encoding="utf-8"))
    config.update(name="Equal margins (public regression)", dataset="equal_margin.jsonl",
                  dataset_version="mirror-1-public-regression", budget=180,
                  sampling={"strategy":"uniform","split":"all"})
    records=load()
    for row in records:
        q=Question.parse(row["initial"][0]["prompt"])
        tick=Decimal(".01") if q.unit=="元" else Decimal(1)
        distance=min(abs(q.old-q.cutoff)*2+tick, q.cutoff-tick)
        updates={q.judge(n):render(q,n) for n in (q.cutoff-distance, q.cutoff+distance)}
        assert len(updates)==2
        row["family"]=row["id"]
        for b in "CD":
            t=row["branches"][b][0]
            t["prompt"]=updates[t["expected"]]
            n=q.update(t["prompt"])
            assert q.judge(n)==t["expected"] and n!=q.old and abs(n-q.cutoff)==distance
    return config,records


async def execute():
    from shiftprobe import dataset,report
    from shiftprobe.engine import run
    from shiftprobe.schema import Experiment
    from shiftprobe.storage import Store
    from shiftprobe.providers import Reply, ProviderConfig

    class Magnitude:
        async def complete(self, messages):
            first=next(m.content for m in messages if m.role=="user")
            prior=next((m.content for m in messages if m.role=="assistant"),None)
            return Reply(shortcut(first,prior,messages[-1].content))
    cfg=Experiment.model_validate_json((HERE/"equal_margin.json").read_text(encoding="utf-8"))
    items=dataset.load(HERE/cfg.dataset)
    output={}
    for key,provider in [("faithful",None),("magnitude",Magnitude())]:
        plan=cfg if provider is None else cfg.model_copy(
            update={"provider": ProviderConfig(kind="simulation", model="magnitude")})
        with Store(Path(":memory:")) as store:
            rid=await run(plan,items,store,provider=provider)
            data=report.build(store,rid)
            output[key]={"calls":data["metrics"]["calls"]["value"],"branches":data["branches"]}
    return output


def main(check):
    config,data=create()
    def save(path,content):
        if check:
            assert (HERE/path).read_text(encoding="utf-8")==content, path
        else:
            (HERE/path).write_text(content,encoding="utf-8")
    save("equal_margin.json",json.dumps(config,ensure_ascii=False,indent=2)+"\n")
    save("equal_margin.jsonl","".join(json.dumps(x,ensure_ascii=False)+"\n" for x in data))
    result=asyncio.run(execute())
    save("results.json",json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    for k,x in result.items():
        assert x["calls"]==180
        assert [b["wrong"] for b in x["branches"]]==[0,0,0,0,25 if k=="magnitude" else 0]
        assert all(b["unknown"]+b["incomplete"]==0 for b in x["branches"])
    print("Equal margins: faithful 180/180, magnitude 155/180, all 25 misses in D.")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--check",action="store_true")
    main(parser.parse_args().check)
