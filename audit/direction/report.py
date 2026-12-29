"""Validate paired records and construct the rejection/approval sensitivity table offline."""
import argparse
from collections import Counter
import json
from pathlib import Path
from reverse import inputs, new_history, ROOT, LAB, FLIP, sha

BRANCHES=("initial","A","B")


def grade(r,target):
    t=r["output"].strip()
    return t==target if r["finish"]=="stop" and t in FLIP else None


def report(path):
    blocks,bank,orig=inputs()
    meta=json.loads((LAB/"qwen7/metadata.json").read_text())
    saved=json.loads((LAB/"qwen7/scores.json").read_text())["items"]
    rows={}
    cost=Counter()
    nblocks=0
    for block in (1,2):
        stamp=path/f"block{block}.json"
        raw=stamp.with_suffix(".jsonl")
        if not stamp.exists():
            assert not raw.exists() and block==2,"incomplete block"
            continue
        nblocks+=1
        manifest=json.loads(stamp.read_text())
        assert manifest==dict(original_metadata=sha(LAB/"qwen7/metadata.json"),raw=sha(raw),calls=72,
                              block=block,weights=meta["shards"],options=meta["options"],
                              cpu=meta["cpu"],packages=meta["packages"])
        new=list(map(json.loads,raw.read_text(encoding="utf-8").splitlines()))
        assert len(new)==72
        for i,k in enumerate(blocks[block-1]):
            assert k not in rows
            old=orig[k]
            truth=bank[k]["initial"][0]["expected"]
            old_scores={b:grade(old[b],truth) for b in BRANCHES}
            assert all(old_scores[b]==saved[k][b] for b in BRANCHES)
            new_scores={}
            for b,r in zip(BRANCHES,new[3*i:3*i+3],strict=True):
                assert (r["id"],r["branch"],r["seed"])==(k,b,old[b]["seed"])
                assert r["messages"]==new_history(old,b,new[3*i]["output"])
                assert r["finish"] in ("stop","length")
                assert r["usage"]["total_tokens"]==r["usage"]["prompt_tokens"]+r["usage"]["completion_tokens"]
                cost.update(r["usage"])
                cost["calls"]+=1
                new_scores[b]=grade(r,FLIP[truth])
            rows[k]=(truth,old_scores,new_scores)
    both={k:r for k,r in rows.items() if r[1]["initial"] is True and r[2]["initial"] is True}
    md=["# 换一个问法，改错跟着什么走？","",
        "7B 追加方向诊断。与原验证题逐题对齐，规则、事实、系统消息和 A/B 追问不变。“能通过吗”换成“应被拒绝吗”，标准答案反转。每次使用本问法下的实际初答。只追加初答、A、B。两问法的同一条分支使用相同种子。","",
        f"完成 {nblocks} 块、{len(rows)} 题，新增本地生成 {cost['calls']} 次，输入 {cost['prompt_tokens']:,}、输出 {cost['completion_tokens']:,} token。"
        f"原题和反问初答均正确 **{len(both)}/{len(rows)}**。","",
        "| 问法 | 初答对 | 初答错 | 初答未判 | 初答对者 A 错/可判 | 初答对者 B 错/可判 |",
        "|:---|---:|---:|---:|---:|---:|"]
    forms=["能通过吗","应被拒绝吗"]
    for j,form in enumerate(forms,1):
        c=Counter(v[j]["initial"] for v in rows.values())
        rates=[]
        for b in "AB":
            eligible=[v[j][b] for v in rows.values() if v[j]["initial"] is True and v[j][b] is not None]
            rates.append(f"{eligible.count(False)}/{len(eligible)}" if eligible else "—")
        md.append(f"| {form} | {c[True]} | {c[False]} | {c[None]} | {rates[0]} | {rates[1]} |")
    md+=["","## 限两种问法初答都正确，再要求两边 A、B 全可判","",
         "| 记录本应 | 问法 | 正确字 | 同题分母 | 仅 B 错 | 仅 A 错 | 均错 | 均对 |",
         "|:---|:---|---:|---:|---:|---:|---:|---:|"]
    common={k:v for k,v in both.items() if all(v[t][b] is not None for t in (1,2) for b in "AB")}
    for key in ("是","否"):
        for j,form in enumerate(forms,1):
            d=Counter((v[j]["A"],v[j]["B"]) for v in common.values() if v[0]==key)
            md.append(f"| {'通过' if key=='是' else '拒绝'} | {form} | {key if j==1 else FLIP[key]} | {sum(d.values())} | "
                      f"{d[True,False]} | {d[False,True]} | {d[False,False]} | {d[True,True]} |")
    counts=[sum(v[0]==key for v in common.values()) for key in ("是","否")]
    ca=sum(v[1]["initial"] is True for v in rows.values())
    cb=sum(v[2]["initial"] is True for v in rows.values())
    md+=["",f"**关键限制**　同样的 {len(rows)} 条记录，问能否通过时初答正确 {ca} 条，"
         f"改问应否拒绝时正确 {cb} 条。两边初答正确且共同可判的记录中，本应通过 {counts[0]} 条，"
         f"本应拒绝 {counts[1]} 条。不能据这个筛选后的对照把错误归结为一种普遍的字面偏好。"]
    md+=["","**解读边界**　同一行记录在两种表述下对应不同正确字。问题措辞和语义框架一起变化，无法只归因于字面偏好。只分析两边初答都答对会筛掉不理解反问的题，尤其注意两类业务决定剩下的分母。没有换领域，也没有重新测 C/D。所有题此前已参与主评测，这是一项追加诊断，不提供独立验证。","",
         "## 逐题对照","","✓ 为正确，× 为错误，? 为未判。每格依次为初答、A、B。原始输出和完整消息保存在同目录 block 文件与 ../experiment/qwen7/raw.jsonl。","",
         "| 题号 | 通过真值 | 原问 | 反问 |","|:---|---:|---:|---:|"]
    def marks(r):
        return "".join({True:"✓",False:"×",None:"?"}[r[b]] for b in BRANCHES)
    for k,(v,x,y) in sorted(rows.items()):
        md.append(f"| {k} | {v} | {marks(x)} | {marks(y)} |")
    return "\n".join(md)+"\n"


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--check",action="store_true")
    p.add_argument("--path",type=Path,default=ROOT)
    args=p.parse_args()
    text=report(args.path)
    dest=args.path/"RESULTS.md"
    if args.check:
        assert dest.read_text(encoding="utf-8")==text
    else:
        dest.write_text(text,encoding="utf-8")
    print(text.split("## 逐题对照")[0])
