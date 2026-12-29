"""Build a portable, offline Chinese reviewer report. Optional Chromium printing via print_report.py."""
import csv
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXP = ROOT / "experiment"
OUTPUT = ROOT / "ShiftProbe-Audit.html"
LABEL = {"qwen7":"7B", "qwen15":"1.5B", "qwen15_r2":"1.5B 复测", "qwen15_forced":"1.5B 限答",
         "qwen05":"0.5B", "qwen05_r2":"0.5B 复测", "qwen05_forced":"0.5B 限答"}
NAMES = dict(pro="Pro 原句", answers="Flash 首轮", repeat1="原句复测一", repeat2="原句复测二",
             wording="Flash 改写",thinking="Flash 思考")
def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def rows(p):
    with p.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))

def tr(*values):
    return "<tr>"+"".join("<td>"+html.escape(str(x))+"</td>" for x in values)+"</tr>"

def safe(data):
    return json.dumps(data,ensure_ascii=False,separators=(",",":")).replace("<",r"\u003c")

def rate(n,d):
    return f"{n}/{d}" if d else "—"

def number(v):
    return f"{float(v):.3f}"

def build():
    raw_cases = {}
    for run in read(ROOT.parent/"reports/paired.json")["runs"]:
        key=run["id"]
        raw_cases[key]={item["id"]:[[b,item[b]["input"],item[b]["output"],item[b]["expected"],
                                   item[b]["correct"],item[b]["finish"]] for b in ["initial",*"ABCD"]]
                       for item in run["items"]}
    diagnostics=read(EXP/"diagnostics.json")
    scores={k:read(EXP/k/"scores.json") for k in LABEL if k in diagnostics}
    total = sum(x["costs"]["calls"] for x in scores.values())
    controls, edits, adaptive, robustness = [],[],[],[]
    comp=rows(EXP/"results/comparison.csv")
    sim=[r for r in comp if r["pair"]=="both"]
    main={(r["world"],r["arm"]):r for r in sim if r["cap"]=="120" and r["mode"]=="locked"}
    isolated={r["world"]:r for r in rows(EXP/"isolated.csv") if r["arm"]=="uniform"} if (EXP/"isolated.csv").exists() else {}
    def grid(name,title):
        m=main[name,"uniform"]
        alg=main[name,"priority"]
        return tr(title,number(main[name,"random"]["confirmed"]),number(m["confirmed"]),
                  number(alg["confirmed"]),f'{float(m["delta"]):+.3f}',
                  f'[{number(m["mc_low"])}, {number(m["mc_high"])}]',
                  '/'.join(m[k] for k in ("wins","ties","losses")))
    for name,s in scores.items():
        d=diagnostics[name]
        p=d["control"]
        ab=p["BA"]
        be=s["all"]["pairs"]["BE"]
        controls.append(tr(LABEL[name],p["initial_ok"],p["C_D_ok"],ab["n"],ab["left_only"],
                           ab["right_only"],ab["both_wrong"],rate(len(p["BF_both_wrong"]),p["BF_n"])))
        branches=s["all"]["branches"]
        edits.append(tr(LABEL[name],s["costs"].get("length",0),
                        *(rate(branches[b]["errors"],branches[b]["eligible"]) for b in "BE"),
                        be["n"],be["left_only"],be["right_only"],
                        f'{be["p"]:.3g}' if be["n"] else '—'))
        if (name,"uniform") in main:
            adaptive.append(grid(name,LABEL[name]))
        m=d["sensitivity"]
        robustness.append(tr(LABEL[name],"/".join(map(str,m["ceiling"])),
                             f'{m["crossed"]["priority"]-m["crossed"]["uniform"]:+.3f}',
                             f'{float(isolated[name]["delta"]):+.3f}' if name in isolated else "—",
                             f'{m["tokens"]["priority"]["mean"]:,.0f}',f'{m["tokens"]["uniform"]["mean"]:,.0f}'))
        cases={}
        bank={q["id"]:q for q in map(json.loads,(EXP/"bank.jsonl").read_text(encoding="utf-8").splitlines())}
        for x in map(json.loads,(EXP/name/"raw.jsonl").read_text(encoding="utf-8").splitlines()):
            k,b=x["id"],x["branch"]
            expected=bank[k]["initial"][0] if b=="initial" else bank[k]["branches"]["B" if b in "EF" else b][0]
            cases.setdefault(k,[]).append([b,x["messages"][-1]["content"],x["output"],expected["expected"],
                                           s["items"][k][b],x["finish"]])
        raw_cases[name]=cases
    def key_result():
        if "qwen7" not in scores:
            return "本地批次采用同一套 120 道新题。各批均单独报告，不把重复的题算作新的样本。"
        p=diagnostics["qwen7"]["control"]
        a=p["BA"]
        return (f'本地 7B 初答正确 {p["initial_ok"]}/120。再要求 C、D 都正确且 A、B 可判，留下 {a["n"]} 题，'
                f'其中仅 B 错 {a["left_only"]} 题，仅 A 错 {a["right_only"]} 题。'
                f'初答与 A、C、D 全对且两次原句都能判的 {p["BF_n"]} 题中，B、F 均错 {len(p["BF_both_wrong"])} 题。')
    full_names={**{k:"存档 · "+v for k,v in NAMES.items()},
                **{k:"本地 · "+LABEL[k] for k in scores}}
    worlds = {**{k:"本地 · "+LABEL[k] for k in scores if (k,"uniform") in main},
              **{"cluster":"合成 · 热点集中","flat":"合成 · 均匀出错","reverse":"合成 · 热点反转",
                 "distractor":"合成 · 伪热点","null":"合成 · 无错误","saturated":"合成 · 各组恒错"}}
    reverse={}
    files=[]
    reversed_note=""
    if (ROOT/"direction/RESULTS.md").is_file():
        files=sorted((ROOT/"direction").glob("block*.jsonl"))
        for file in files:
            for r in map(json.loads,file.read_text(encoding="utf-8").splitlines()):
                key=r["id"]
                target={"是":"否","否":"是"}[bank[key]["initial"][0]["expected"]]
                answer=r["output"].strip()
                ok=(answer==target if answer in ("是","否") and r["finish"]=="stop" else None)
                reverse.setdefault(key,[]).append([r["branch"],r["messages"][-1]["content"],r["output"],target,ok,r["finish"]])
        assert len(reverse)==24*len(files)
        assert all([m[0] for m in v]==["initial","A","B"] for v in reverse.values())
        jointly=[key for key in reverse if reverse[key][0][4] is True and scores["qwen7"]["items"][key]["initial"] is True]
        counts=[]
        for goal in ("是","否"):
            part=[key for key in jointly if reverse[key][0][3]==goal]
            counts.append(rate(sum(reverse[key][2][4] is False for key in part),sum(reverse[key][2][4] is not None for key in part)))
        initial=sum(row[0][4] is True for row in reverse.values())
        reversed_note=(f'<div class="qa"><b>把“能通过吗”换成“应被拒绝吗”呢？</b>7B 追加 {len(reverse)*3} 次本地生成，'
            f'反问初答对 {initial}/{len(reverse)}，两问法都对 {len(jointly)} 题。其间反问应答“是”和“否”时，B 各错 {counts[0]}、{counts[1]}。'
            f'改变问法会同时改变难度。这批复用留出题，不增加独立样本。</div>')
    # All structured text goes through textContent in the interactive views.
    payload=dict(reverse=reverse,names=full_names,cases=raw_cases,worlds=worlds,grid=comp,
                 splits={k:r["split"] for k,r in bank.items()} if scores else {})
    mapping={
        "TOTAL":f"{total:,}","PANELS":str(len(scores)),"CONTROL":"".join(controls),
        "EDIT":"".join(edits),"ADAPTIVE":"".join(adaptive),"ROBUST":"".join(robustness),
        "REAL":key_result(),"PAYLOAD":safe(payload),"DIRECTION":reversed_note,
        "SIM":"".join(grid(k,n) for k,n in [("cluster","热点集中"),("flat","均匀出错"),("reverse","热点反转")]),
    }
    page=(ROOT/"template.html").read_text(encoding="utf-8")
    for tag,content in mapping.items():
        page=page.replace("@@"+tag+"@@",content)
    return page

if __name__=="__main__":
    OUTPUT.write_text(build(),encoding="utf-8")
