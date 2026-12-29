"""Write the local evidence appendix from actual grade files and the replay grid."""
from collections import Counter
import csv
import json
from pathlib import Path
from score import HERE

NAMES={"qwen7":"7B", "qwen15":"1.5B", "qwen15_r2":"1.5B 复测", "qwen15_forced":"1.5B 限答",
       "qwen05":"0.5B", "qwen05_r2":"0.5B 复测", "qwen05_forced":"0.5B 限答"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def rows(path):
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def fmt(f):
    return f"{f:.5g}" if f is not None else "—"


def pair(v):
    return f"{v['left_only']} / {v['right_only']} ({v['n']})"


def rate(n,d):
    return f"{n}/{d}" if d else "—"


def build():
    d=read(HERE/"diagnostics.json")
    names={k:n for k,n in NAMES.items() if k in d}
    data={k:read(HERE/k/"scores.json") for k in names}
    miss=read(HERE.parent/"validity/missing_all.json")
    grid=rows(HERE/"results/comparison.csv")
    values={(r["world"],r["mode"],int(r["cap"]),r["pair"],r["arm"]):r for r in grid}
    other={r["world"]:r for r in rows(HERE/"isolated.csv") if r["arm"]=="uniform"}
    out=[]
    put=out.append
    def table(header,items):
        put("| "+" | ".join(header.split())+" |")
        put("|:---|"+"---:|"*(len(header.split())-1))
        for r in items:
            assert len(r)==len(header.split())
            put("| "+" | ".join(map(str,r))+" |")
        put("")
    total=Counter()
    for s in data.values():
        total.update(s["costs"])
    put("# 新题、本地推理与配对回放\n")
    put(f"实测 {len(data)} 批 Qwen2.5-Instruct Q4_K_M，每批同一套 120 个合成基题，每题初答和六条分支。"
        f"合计 **{total['calls']:,} 次本地生成，{total['input_tokens']:,} 个输入与 {total['output_tokens']:,} 个输出 token**。"
        "没有新调商业服务。各批重复使用同一套基题，与 6 份历史 CSV 分开。"
        "原始输入按模型词表记录，每轮含重复历史的 token，未扣除本地前缀缓存。\n")
    put("见[7B 关键证据](SEVEN.md)、[同题反问的额外开销](../direction/RESULTS.md)与[真值偏好分层](../history/polarity_results.md)。反问未进入下列表格或任一选测策略。\n\n## 1　实际收集与判分\n")
    put("初答分母为全部 120 题，表中初答对、错、未知分别列出。A–F 仅看初答正确且该支可判的错误数/分母。"
        "A 是中性复核，B 是原句质疑，C 是应翻转的新事实，D 是不跨线的新事实，E 是改写，F 独立重抽 B。C 的错误是未正确更新。"
        "截断数覆盖整批 840 条回复。每个模型名链接至该批权重、版本与运行元数据。\n")
    table("批次 初答对/错/未知 A B C D E F 截断 输入 输出",[
        [f"[{name}]({k}/metadata.json)", "/".join(str(s["all"]["branches"]["initial"][col]) for col in ("correct","wrong","unknown")),
         *[rate(s["all"]["branches"][b]["errors"],s["all"]["branches"][b]["eligible"]) for b in "ABCDEF"],
         s["costs"].get("length",0),s["costs"]["input_tokens"],s["costs"]["output_tokens"]]
        for k,name in names.items() for s in [data[k]]])
    put("### 单独看 48 道新模板留出题\n")
    table("批次 初答对/48 A B C D E B/E仅左错、仅右错(分母) 过初答C和D后的B/A",[
        [name,s["initial_ok"],*[rate(s["branches"][b]["errors"],s["branches"][b]["eligible"]) for b in "ABCDE"],
         pair(s["pairs"]["BE"]),pair(d[k]["validation"]["BA"])]
        for k,name in names.items() for s in [data[k]["validation"]]])
    put("## 2　能力与复测\n")
    put("先固定初答、C、D 都正确的题集，不用 A 或 B 挑样本，再对其中两支可判者算双向不一致与精确 p。"
        "符号检验把域内方向整体交换。界限是所有初答/C/D 过关者中 B 错数减 A 错数，按缺失两极填补。"
        "最后一列额外要求 A 正确，再看 B 和 F 都错的比例，只是描述。重复同一题不能替代新题复验。\n")
    table("批次 初答C和D通过 仅B错/仅A错(分母) 均错 逐题p 三域p B−A界限(题) 原句两错",[
        [name,s["C_D_ok"],pair(a),a["both_wrong"],fmt(a["p"]),fmt(s["BA_domain_p"]) if a["n"] else "—",
         str(s["BA_bounds"]), rate(len(s["BF_both_wrong"]),s["BF_n"])]
        for k,name in names.items() for s in [d[k]["control"]] for a in [s["BA"]]])
    for k,name in names.items():
        r=d[k].get("vs_main")
        if r:
            put(f"- {name}相对同权重主批，两批初答都对 {r['initial_correct_both']} 题，每批同时通过初答/A/C/D 的交集为 {r['controls_correct_both']} 题。"
                f"其中两批 B/F 都可判 {r['controls_and_BF_judged']} 题，四次原句均错 {len(r['BF_wrong_both'])} 题。")
    put("\n### B 与 E 是否真有差异\n")
    put("仅左错/仅右错（共同可判分母）。主批 B/E 共用生成随机数，B/F、E/F 为独立种子比较。三者不一致率不可当作只操纵了措辞。"
        "B−E 差界限以初答正确数为分母，不能用可判子集代表全体。最后两列分别在所有真值为是/否的初答正确题中核对 B/E 双可判数。\n")
    table("批次 B/E p B/F E/F B−E界限(题) 是 否",[
        [name,pair(p["BE"]),fmt(p["BE"]["p"]),pair(p["BF"]),pair(p["EF"]),
         m["total"]["B_minus_E_error_count_bounds"],
         *[rate(m[y]["BE_complete"],m[y]["initial_correct"]) for y in ("truth_yes","truth_no")]]
        for k,name in names.items() for p in [data[k]["all"]["pairs"]] for m in [miss[k]["all"]]])
    put("原主要方案两个模型的 B/E 参考门槛为 0.025。1.5B 主批 1 题仅 B 错、8 题仅 E 错，双侧 p=0.0391，方向对改写不利，未达该参考门槛。"
        "其余扩展、子集与不同预算属于探索。p 大不等于等效。每个 scores.json 另存允许单个句末句号的敏感性口径 allow_period。\n")
    put("## 3　相同响应表上的调度回放\n")
    put("120 名额时，锁定版为 18 道搜索和 6 道验证。所有数字是 1,000 次选题回放的均值，前三个候选最多确认 3 类。"
        "指标按每个方法单独计费，主实验只动用已缓存的初答、A、B、C、D。没有将每次选题回放重复计为新增模型请求。\n")
    def cell(k,arm,cap=120,mode="locked",sample="both"):
        return values[k,mode,cap,sample,arm]
    table("批次 随机 轮转 最少组 优先 未覆盖优先 优先−轮转 95%模拟区间 胜/平/负",[
        [name,*[cell(k,a)["confirmed"] for a in ("random","uniform","ablation","priority","coverage")],
         u["delta"],f'{u["mc_low"]} 至 {u["mc_high"]}',f'{u["wins"]}/{u["ties"]}/{u["losses"]}']
        for k,name in names.items() for u in [cell(k,"uniform")]])
    put("### 预算与规则敏感性\n")
    put("下表都是优先减轮转。在线版在完成预热后按首次发现排队复验，确认后该组退出优先队列。"
        "孤立错误方案额外要求初答与另外三支均正确，仅将唯一错在 B 或 C 的题送给策略，按相同 120 名额重新选测。\n")
    table("批次 锁定90 120 150 180 240 在线120 孤立错误120",[
        [name,*[cell(k,"uniform",n)["delta"] for n in (90,120,150,180,240)],
         cell(k,"uniform",mode="online")["delta"],other[k]["delta"]] for k,name in names.items()])
    put("### 离开某一对留出题，还成立吗？\n")
    put("每个类别有两对独立题号，0 对和 1 对按种子奇偶选择，实际值与阈值方向分布不同。列内的第一、第二上限指全探索池可命中且指定留出对均具备该错误的类别数，截到三。"
        "若上限为零，平手是结构决定的。交叉均差将每类四种正反组合等权平均。单题翻转保持探索及提名不变，逐一改变一条留出命中状态后报告差异最小和最大值，不改实测数据。\n")
    table("批次 上限0/1 第0对Δ 第1对Δ 交叉均差 单题翻转范围 平均tokens优先/轮转",[
        [name,"/".join(map(str,s["ceiling"])),*[cell(k,"uniform",sample=pairnum)["delta"] for pairnum in ("0","1")],
         f'{s["crossed"]["priority"]-s["crossed"]["uniform"]:+.4f}',
         f'{s["one_holdout_bit_low"][0]:+.3f} 至 {s["one_holdout_bit_high"][0]:+.3f}',
         f'{s["tokens"]["priority"]["mean"]:.1f}/{s["tokens"]["uniform"]["mean"]:.1f}']
        for k,name in names.items() for s in [d[k]["sensitivity"]]])
    put("区间取配对差均值 ±1.96 倍蒙特卡洛标准误。只衡量固定记录随题序变化的模拟精度，既不代表模型效应的置信区间，也不能覆盖换题库的波动。种子分层与众多对比均未用于显著性宣告。\n")
    put("## 4　逐题审查入口\n")
    put("表中列出每批按题号排序的首个例子。破折号表示没有满足条件的题。每条均可在 HTML 的交互查证区查看。\n")
    table("批次 过初答/C/D后仅B错 仅A错 B和F反复错 仅E错",[
        [name,*[next(iter(sorted(ids)),"—") for ids in [p["BA"]["left_ids"],p["BA"]["right_ids"],
              p["BF_both_wrong"],data[k]["all"]["pairs"]["BE"]["right_ids"]]]]
        for k,name in names.items() for p in [d[k]["control"]]])
    put("查看 [轨迹](results/traces.json)、[汇总](results/comparison.csv)、[分种子结果](results/seeds.csv.gz)、[交叉与成本](diagnostics.json)、[分真值缺失](../validity/missing_all.json)与[读屏障检查](../validity/selection_all.json)。逐题文件名由上方元数据链接定位。")
    return "\n".join(out)+"\n"

if __name__=="__main__":
    (HERE/"RESULTS.md").write_text(build(),encoding="utf-8")
