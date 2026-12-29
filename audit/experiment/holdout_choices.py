"""Post-hoc, exact common holdout-pair sensitivity, conditional on the 1000 search plans."""
import json
from collections import Counter
from fractions import Fraction

from bank import BANK, GROUPS, HERE
from selection import Allocation, CHECK, CLASSES, N, archive, trial

TARGET={r["id"]:r["initial"][0]["expected"] for r in map(json.loads, BANK.read_text(encoding="utf-8").splitlines())}
ARMS=("priority","uniform","random")


def distribution(classes):
    """Weights are in 1/N classes. Each class has 0..4 successful ways of pairing."""
    dist = Counter({0:1})
    for weight, successes in classes:
        if not 0 <= successes <= 4:
            raise ValueError("invalid number of valid pairs")
        nxt = Counter()
        for old, count in dist.items():
            if successes < 4:
                nxt[old] += count*(4-successes)
            if successes:
                nxt[old+weight] += count*successes
        dist = nxt
    return dist


def hits_per_class(hold):
    result = {}
    for c in CLASSES:
        deck = CHECK[c][0]+CHECK[c][1]
        counts=[[int(bool(hold[k] & 1<<(c%2))) for k in deck if TARGET[k]==key] for key in ("是","否")]
        assert all(len(t)==2 for t in counts)
        result[c]=sum(counts[0])*sum(counts[1])
    return result


def panel(saved, plans, diagnostics):
    train, hold = archive(saved)
    # Zero all held scores before counting which classes actually get nominated.
    invisible={key:0 for key in hold}
    tallies={a:Counter() for a in ARMS}
    for plan in plans:
        for a in ARMS:
            trace=[]
            result=trial(a,120,plan,train,invisible,log=trace)
            assert result[0]==0 and trace[-1]["calls"]==120
            for step in trace:
                if step["phase"]=="verify":
                    c=2*GROUPS.index(step["group"]) + "BC".index(step["target"])
                    tallies[a][c]+=1
    successes=hits_per_class(hold)
    for a in ARMS:
        mean=sum(tallies[a][c]*successes[c] for c in CLASSES)/(N*4)
        assert abs(mean-diagnostics["crossed"][a]) < 1e-10
    for a in ARMS[1:]:
        weights=[(tallies["priority"][c]-tallies[a][c],successes[c]) for c in CLASSES]
        dist=distribution(weights)
        total=sum(dist.values())
        assert total==4**12
        expected=sum(k*v for k,v in dist.items())/(total*N)
        win=sum(v for k,v in dist.items() if k>0)
        tie=dist[0]
        yield (saved.parent.name,a,f"{expected:+.5f}", f"{min(dist)/N:+.3f} 至 {max(dist)/N:+.3f}",
               *(str(Fraction(v,total)) for v in (win,tie,total-win-tie)))


def render():
    plans = [Allocation(seed) for seed in range(N)]
    diagnostic=json.loads((HERE/"diagnostics.json").read_text())
    rows=[]
    for saved in sorted(HERE.glob("qwen*/scores.json")):
        for row in panel(saved,plans,diagnostic[saved.parent.name]["sensitivity"]):
            rows.append("| "+" | ".join(row)+" |")
    return """# 如果每个类别都能换一对验证题，排名会变吗？

这项事后敏感性分析只改变复验对，保留锁定方案、120 次预算和 1,000 个种子。脚本先把验证错误位全部置零，重跑三个方法，记录每个类别有多少次合格提名。随后才读取实际复验命中，阴性对照不能得分。

每一类的四道留出题中有两道真值“是”和两道“否”。每次各抽一道，共四种配法。给 12 类分别选定一对，对所有种子和方法保持这一套配对不变。每种方法仍每次只付三对的预算。枚举权重假定每类均匀独立选对，这和主方案用种子奇偶同步选择两套配对不同，不能替换主要结果。

表内 Δ 均为优先法减指定基线的**每次平均确认类别数**。胜平负表示在 4¹² = 16,777,216 套等权配对中，固定整套配对后，1,000 次平均差大于、等于和小于零的份额。分数为精确约分。每一行均值已核对 diagnostics.json 中的交叉复验值。

| 批次 | 基线 | 平均 Δ | Δ 极值 | 胜 | 平 | 负 |
|:---|:---|---:|---:|---:|---:|---:|
"""+"\n".join(rows)+"""

**核算方法**　某类优先法比基线多提名 d 次，四对中有 h 对能确认。这一类对 1,000 次累计差有 h 种方式贡献 d、4−h 种方式贡献零。用整数计数逐类卷积，即可精确枚举全部配对。探索题、验证题和模型响应均为同一批。枚举没有产生新的独立数据，份额不代表未来模型的获胜概率，也不是置信区间。

**读表时先看零分**　若某类的错误只出现在一个真值方向，不论如何配对，这一类都会失败。即使某方法多提名了该类，得分也完全不变。所有方法都无法确认时，平手份额为 1，不能据此判断两个方法等效。
"""


if __name__=="__main__":
    print(render(),end="")
