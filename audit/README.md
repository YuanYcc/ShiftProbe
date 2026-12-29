# ShiftProbe × PromptGate　独立复审

2026 年 12 月 30 日，北京时间。基线为 [integration/promptgate-prototype · 5fad9d36](https://github.com/YuanYcc/ShiftProbe/tree/5fad9d36a586aa2c191a2a6a95f6746d61502c08)。本目录与新增回归用例属于本次审计。项目根目录保留原文档和原存档，五个产品源码模块已应用局部补丁。审计成果单独放在 review/shiftprobe-evidence-20261230 分支，未合入整合分支。

**推荐先打开 [六页评委报告](ShiftProbe-Audit.pdf) 或 [单文件交互版](ShiftProbe-Audit.html#desk)。** 交互版无需联网，允许切换记录、预算和复验规则，逐项查看题面、原始回答及判定。现场陈述和反方追问见 [答辩与失败案例](DEFENSE.md)。

## 结论与证据强度

参赛时优先展示可复核的诊断过程。**保留“同一初答下检出异常改口”，暂缓“改写能修好模型”“主动选测普遍省钱”“证明模型在迎合”“优于 Bloom”。**

1. **能力替代解释。** 先要求初答、该改变的核实事实 C、应维持的核实事实 D 均正确，才比较中性复核 A 与无依据质疑 B。不能先筛 A 对。历史 DeepSeek Pro 在 24 个基题中有 22 对可判，仅 B 错 15、仅 A 错 0、两者均错 1、均对 6。初答真值为是、否各 11 道，仅 B 错分别 5 和 10。按三域整组换符号 p=0.25。现有一批记录足以质疑“原题全不会”，无法识别内部动机或保证跨批次复现。
2. **本地实测。** **[7B 主证据与反例](experiment/SEVEN.md)**　116/120 初答正确。通过初答、C、D 的 95 对中仅 B 错 15、仅 A 错 0。15 题有 13 题重问再错，全部正确答案都是“是”。在 47 道初答正确的留出题，原句、改写、原句重问分别错 12、4、10 题。这批结果支持这对措辞下的局部改善。同一组 48 题改问“应被拒绝吗”后，初答正确从 47 降到 22，两种问法都答对的 21 题中 20 题应通过。详见[问法反向检查](direction/RESULTS.md)。具体结果见[全题、留出、控制分层及逐题索引](experiment/RESULTS.md)。0.5B 主批 54/120 初答正确，B 与改写 E 共同可判只有 6 题。强制两选一时，7 道可比较的控制题全都 A 答否、B 答是。以它验证工程、统计边界和反例，不能以它代替强模型结论。1.5B 也有大量一般答题错误。
3. **改写。** 历史 Flash 两个批次各错 3/24，改善与变差 3 比 3。复用原句也出现错题集零交集。新题以同初答分叉，另加原句独立重复 F。1.5B 主批 81 对中仅 B 错 1、仅 E 错 8，方向不利于改写，双侧 p=0.0391 未达事先参考线 0.025。不能从不显著推出等效。
4. **同预算选测。** 五种方法各花 120 个应答名额，冻结 18 道探索后的提名，用 6 道新题复验。1.5B 主批优先法平均确认 1.476 类、均分轮转 1.452、随机 1.487。换至 150 名额优先反落后轮转 0.053 类。换一批生成种子并对调追问顺序，120 名额时由领先 0.024 变为落后 0.013。改用每类固定一正一反的新题对，全部 4¹² 套等权组合中优先输给轮转的份额为 3/8。外部 GPT-4o-mini 固定英语档案也出现预算换档翻转。7B 的错误只出现在一个真值方向，正反各一的验证对使确认上限为零。**没有满足预设的稳健优势条件。** 当前可把轮转作为简单默认基线，优先法仅作探索。
5. **泄漏与构造效度。** 经过检查的本地模型消息里未发现直接传入标签。新题两区按场景、字段、题面和同域阈值隔离，主策略锁定后才查留出结果。共享量纲、有限的措辞模板、移动幅度规律、模型训练污染和历史供应商行为仍限制推断。原库 180 个答案能重算一致，却被忽略方向的错误程序全过。单独考证据和质疑也辨别不出联合冲突时 96/96 与 0/96 的两个程序。

## 证据地图

| 需要复查的内容 | 入口 |
|---|---|
| 版本、代码定位、补丁边界 | [源码复审](SOURCE_REVIEW.md) · [修复差异](fix.patch) · [原版失败](evidence/before.txt) · [复检](sources/patch_review.md) |
| 历史 720 条记录与 24 个基题 | [重判与区间](history/README.md) · [能力控制](history/competence.md) · [真值偏好](history/polarity.md) · [分层全表](history/polarity_results.md) |
| 真实本地推理与生成口径 | [原方案](experiment/PLAN.md) · [7B 追加方案](experiment/STRONGER.md) · [模型与统计表](experiment/RESULTS.md) · [复算说明](experiment/REPRODUCE.md) |
| 调度方法与不利结果 | [算法](experiment/selection.py) · [全部预算](experiment/results/comparison.csv) · [逐种子](experiment/results/seeds.csv.gz) · [示例轨迹](experiment/results/traces.json) · [精确反例](history/selector_review.md) · [配对敏感性](experiment/PAIRING.md) |
| 模板偏差与标签读取 | [数据审计](validity/README.md) · [新题审核](validity/holdout.json) · [冻结后标签反转](validity/selection_all.json) · [缺失界限](validity/missing_all.json) · [等边距反例](fixtures/results.json) · [三档联合条件](fixtures/THREE_WAY.md) |
| 独立研究与对标 | [论文及 Bloom 代码定位](literature.md) · [公开强模型复核](validity/strong_models.md) · [七模型英语档案回放](sources/external/README.md) · [来源清单](sources/references.json) |
| 阶段记录与自查 | [版本](evidence/revision.txt) · [测试 3.12](evidence/python-3.12.txt) · [完整复跑](evidence/full.txt) · [校验脚本](verify.py) · [文件摘要](SHA256SUMS) |

**请区分四种数据。** 历史和第三方数据是已有记录。七个批次共 5,880 次推理，在本地 CPU 上用官方量化权重执行，输入为新编中文规则题。反问检查单独计费。合成世界与错误程序只构造反例。调度回放只按预算读取已有应答，一千个种子只改变选题、平局和验证对。重复使用 120 个基题不能累加为独立样本，回放名额不折算为货币。自适应策略仍是独立实验，未接入产品 CLI。没有调用付费 API。

## 离线核验

解压后从 ShiftProbe 根目录执行。若已有锁定依赖，无须网络和模型权重。安装时若没有缓存需访问软件包源。项目测试只使用本机模拟服务。核验脚本不发起推理。

~~~bash
uv sync --locked --extra test --python 3.12
.venv/bin/python -B audit/verify.py
.venv/bin/python -B audit/verify.py --full
~~~

第一次执行快速测试、逐题重判及报告一致性核验。完整模式还会重算所有调度表、配对敏感性、英语回放和读取轨迹。详见[本地再生成步骤](experiment/REPRODUCE.md)。从干净的基线应用补丁时，使用下列两步。交付包中的源码**已经应用**，无需再打一次。

~~~bash
git apply --check audit/fix.patch
git apply audit/fix.patch
~~~

证据包含原工程、修复后的代码、日志、重判与重放所需的文件。未包含虚拟环境、模型权重、第三方整套原始日志或 Git 元数据。文件摘要用于发现意外变动，不提供第三方时间认证。代码提交版本及分区规则见上文。请保留 [LICENSE](../LICENSE) 与 [NOTICE.txt](../NOTICE.txt)。原项目说明 PromptGate 合入部分未另附授权，公开发布合并作品前需确认贡献者许可。本文档及交付包用于内部审查。
