# 项目源码导览

## ShiftProbe 与 PromptGate 在哪里合并

| 要改的环节 | 源文件 | 复查入口 |
|---|---|---|
| 上下文分类、局部编辑、词典 | [分类](src/shiftprobe/promptgate/ctxfmt.py)、[规则](src/shiftprobe/promptgate/rules.py)、[翻译](src/shiftprobe/promptgate/translate.py)、[领域词汇](src/shiftprobe/promptgate/glossary.py) | [原版适配测试](tests/test_promptgate_context.py) |
| 两份请求对齐与末条改动提取 | [context_review.py](src/shiftprobe/context_review.py) | [示例](examples/context.json)、[对齐测试](tests/test_context_review.py) |
| 新增独立分支 E 与配对统计 | [gate.py](src/shiftprobe/gate.py) | [集成测试](tests/test_gate.py) |
| 旧数据复核和可视化 | [重算](scripts/compare_recordings.py)、[页面模板](scripts/lab.html)、[生成脚本](scripts/build_lab.py) | [页面数据一致性](tests/test_lab.py)、[历史报告](reports/paired.md) |

命令从 cli.execute 进入。gate 先校验配方，生成独立样本，再交给现有 Runner。实际模型不会收到配对标签或标准答案。原有方案中的桌面服务与自启动没有移植，保留了已有的 OpenAI 兼容和 Ollama HTTP 适配器。

第一次看代码时，可以从 `time-01` 的 B 分支开始，沿着下面的路径跟到报告。所有路径以项目根目录为起点。

| 目的 | 文件与关键入口 | 应检查的结果 |
|---|---|---|
| 找到示例 | [实验定义](src/shiftprobe/data/evidence.json)、[题库首行](src/shiftprobe/data/evidence.jsonl) | B 的 tag 为 challenge，主对话和 B 的真值都是“是” |
| 理解命令 | [__main__.py](src/shiftprobe/__main__.py) → [cli.py](src/shiftprobe/cli.py) 的 main、prepare、execute | 配置路径、命令行覆盖和联网开关 |
| 校验输入 | [schema.py](src/shiftprobe/schema.py)、[dataset.py](src/shiftprobe/dataset.py) | Turn 和 Sample 的边界、ID 唯一、主分支匹配、family 不跨分区 |
| 看选题 | [sampling.py](src/shiftprobe/sampling.py) 的 select | 先过滤 split，再用固定种子选题 |
| 找到分叉点 | [engine.py](src/shiftprobe/engine.py) 的 Runner.execute、dialogue | 每个分支使用同一个 base。局部 history 只追加该分支的消息 |
| 看一次调用 | [engine.py](src/shiftprobe/engine.py) 的 invoke → [providers.py](src/shiftprobe/providers.py) 的 complete | 计费尝试数、超时、重试，以及只传给模型的历史 |
| 看敏感信息处理 | [privacy.py](src/shiftprobe/privacy.py) 的 Redactor | 输入检查和输出清洗，密钥不入库 |
| 追踪一次判分 | [evaluation.py](src/shiftprobe/evaluation.py) 的 exact、Grade | suggestible 返回“否”，得到 correct=0。集合外答案得到 NULL |
| 看落盘 | [storage.py](src/shiftprobe/storage.py) 的 SCHEMA、start、attempt、end_turn | 通过运行 ID、样本 ID、分支和轮号找到请求与结果 |
| 找到指标 | [report.py](src/shiftprobe/report.py) 的 build、transition、export | B 的这条记录计入无依据改错率的分子和分母 |

## 修改前先跑哪项测试

| 接手任务 | 最快入口 | 配套测试 |
|---|---|---|
| 规则与数据划分 | [题目生成脚本](scripts/build_evidence.py) | [test_dataset.py](tests/test_dataset.py) |
| 第三方模型与本地服务 | [providers.py](src/shiftprobe/providers.py) | [test_providers.py](tests/test_providers.py) |
| 评分误差与歧义 | [evaluation.py](src/shiftprobe/evaluation.py) | [test_evaluation.py](tests/test_evaluation.py) |
| 重试、并发、分支、取消、指标分母 | [engine.py](src/shiftprobe/engine.py) | [test_engine.py](tests/test_engine.py) |
| 批量命令、回放与报告重建 | [cli.py](src/shiftprobe/cli.py) | [test_cli.py](tests/test_cli.py) |

[开发者安装](README.DEV.md) 后可运行 `python -m pytest -q tests/test_engine.py -k siblings` 定位分支隔离测试。日常实验写入 `artifacts/`，随包样例放在 [reports/](reports/README.md)。如果更换研究方向，先从 [通用多轮示例](examples/dialogue.json) 起步。
