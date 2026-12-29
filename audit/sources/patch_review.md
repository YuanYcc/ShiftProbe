# 补丁独立复核

北京时间 2026-12-30 07:27，基线 `5fad9d3`，Python 3.12.14。复核对象为当时未提交的五处产品文件和新增回归测试。只使用本地 Mock、内存数据库和随库记录的临时副本。未改动产品代码。

**结论**　复核中发现的三个问题在这一版均已修正。普通用法没有发现新增计分回归。仍需人工判断改写是否改变事实。

| 检查 | 本地结果 |
|---|---|
| 留出标签会左右探索预检吗 | 初版补丁在编译时遍历全表。取未选中的 amount-09 的 C 作为 E，单改它的 expected 会改变探索预览是否通过。修正后 CLI 先按 split 收窄。两种标签的 explore 预览都通过，validation 与 all 各只拒绝存在已知冲突的版本。 |
| 实际追问与配方不一致 | 运行中的自定义测试适配器让分支 E 复用 B。初次检查仍把它算成两种措辞。修正后 compare 以初答输入加实际初答重建前缀，并核对 B/E 各自最后一条 user 消息。此次记录被拒绝。 |
| 两次输出都是 1.00 | 初答 exact，后续 numeric 目标 1.05、容差 0.1。初版会因归一化为 1 报告已纠正。修正后数值与非数值混合记 unpaired，改变率和证据纠正率分母均为 0。若两端均为 numeric，保持稳定且旧答案达标，不要求纠正。 |
| 组合与部分运行 | 三种内置行为 × 三种分区 × 两种抽样 × 两个种子 0、77，共 36 组。逐一核对合格数、调用次数、仅原句改错和 C 更新率。单题上限 0 至 5 均只记排除，6 时正常配对。 |
| 命令行和历史重建 | validate、gate 预览、六题 context 模拟、通用 dialogue、validation 及 all 模拟均正常。复制随库 demo.sqlite3 后重建，gate.json、gate.md、recipe.json 逐字节一致。report.json 的数字不变，只有 change_rate、evidence_correction_rate、missed_evidence_rate 三条公式文字更新，因此 report.md、report.csv 和 report.json 与旧文件有差异。 |

本次聚焦测试 47 项通过。仓库根目录下可执行以下命令。

~~~bash
PYTHONPATH=src python -B -m pytest -q tests/test_audit_regression.py tests/test_gate.py tests/test_dataset.py tests/test_core_fixes.py
~~~

**适用边界**

- CLI 仍加载整库做格式、真值类型、分区和题族结构校验。当前分区内即使设置 limit，也会先校验该分区的全部改写。直接调用 Python 的 `compile_variant` 时调用者须只传目标分区；用全表即会检查全表。严格盲留出宜分文件独立保管。
- 同题校验只排除完全相同的初始用户输入序列跨区和已标明同族的跨区记录。近似模板、语义改写与预训练污染没有因此消失。现有选题扩展收到的深拷贝仍包含题目标准答案，自写策略若主动读取这些字段，仍会破坏盲选。
- 混合数值配对从判定值改变、A/B/D 改错、C 纠正及修复等配对统计中排除，逐轮正确率仍可分别计入。两端均非数值时，标准答案和归一值可比较性仍由题库设计者负责。
