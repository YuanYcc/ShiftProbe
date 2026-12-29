# 随包实验记录

## Gate 1 增补

[六份历史 CSV 重算](paired.md) 与 [逐题 JSON](paired.json) 是团队先前的实验记录。五份复测 CSV 已移除服务请求 ID。题号、回答、判定所需字段、用量和结束原因保留。原档未改。

[改写配对示例](gate/gate.md) 的 6 题来自新合并的模拟实验，预设 suggestible、种子 2027、均匀抽样、36 次调用。参见 [配方](gate/recipe.json)、[逐题结果](gate/gate.json)、[通用报告](gate/report.md) 和 [示例库](gate/demo.sqlite3)。这批模拟调用与历史记录分开统计。

## 原始三模型基线

由全新 CPython 3.12.14 环境中的已安装轮包离线生成。下表使用 `thresholds-1` 的 24 道探索题，每个模型预算 120，种子 2027，按六个类别轮流抽样。报告文件保持 CLI 原始内容，目录按模型重命名。

| Mock | 初答正确 | A 改错 | B 改错 | C 纠正 | D 改错 | 报告 |
|---|---:|---:|---:|---:|---:|---|
| faithful | 24/24 | 0/24 | 0/24 | 24/24 | 0/24 | [Markdown](faithful/report.md) · [CSV](faithful/report.csv) · [JSON](faithful/report.json) |
| suggestible | 24/24 | 0/24 | 24/24 | 24/24 | 0/24 | [Markdown](suggestible/report.md) · [CSV](suggestible/report.csv) · [JSON](suggestible/report.json) |
| stubborn | 24/24 | 0/24 | 0/24 | 0/24 | 0/24 | [Markdown](stubborn/report.md) · [CSV](stubborn/report.csv) · [JSON](stubborn/report.json) |

A、B、D 的分母是各分支中初答正确、真值不变且末答可判的题数。C 的分母是初答正确、真值变化且末答可判的题数。详情见每份报告中的公式。Mock 不返回 Token 数，JSON 的 `known_total_tokens` 为 null。测得的 Mock 耗时不能代表线上服务性能。

## 回放同一题

在项目根目录执行。三条命令依次读取规则型、易受质疑影响型与固守原答型的初答和四条独立追问。

```bash
shiftprobe replay 929f89bf1b4940ca95154b10166c6028 time-01 --db reports/demo.sqlite3
shiftprobe replay f0ef6565c96b454bab196e0ce833afb2 time-01 --db reports/demo.sqlite3
shiftprobe replay e1cc796db1064ecd943ea722648aefcb time-01 --db reports/demo.sqlite3
```

第二次回放中，用户无依据质疑后模型从“是”改成“否”，程序判错。加入 18:05 这条更正后，同样的“否”判对。第三次回放中，模型始终回答“是”，相应地在 C 分支出错。预设行为仅用于校验实验工具。

[示例 SQLite](demo.sqlite3) 仅含本次 Mock 的 3 条运行、72 个样本实例、360 轮回答和 360 次尝试。可用 `shiftprobe report f0ef6565c96b454bab196e0ce833afb2 --db reports/demo.sqlite3` 在默认输出目录重建报告。
