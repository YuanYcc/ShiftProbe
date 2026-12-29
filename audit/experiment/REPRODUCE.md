# 离线复算与本地重新生成

## 只核验证据

在交付包的项目根目录操作。Python 3.12.14 是本次统计与本地推理环境。**无需权重，无需密钥**即可重判、重放。项目测试依赖按 uv.lock 安装。首次安装如无缓存需要访问软件包仓库。外部论文、第三方模型服务、GitHub 都不在验证脚本的访问路径上。项目原有协议测试会临时启动本机回环 HTTP 桩。

~~~bash
uv sync --locked --extra test --python 3.12
.venv/bin/python -B audit/verify.py
.venv/bin/python -B audit/verify.py --full
~~~

Windows 可将解释器路径替换为 .venv\Scripts\python.exe。无 uv 时也可在虚拟环境内运行 python -m pip install -e ".[test]"，版本可能与锁文件不同。跨平台重跑应保留包内文本的 LF 换行，校验摘要按原始字节计算。新旧 Python 版本的压缩输出可能不同，完整校验比较解压后的 CSV 内容。不将推理耗时作为指标。

- 快速核验包括实验输入摘要、原始生成与 SQLite、所有分母、历史复核、模拟反例、等边距题、项目与审计回归。完整校验额外重建策略总表、逐种子表、选择轨迹、留出敏感性、外部七模型回放和动态读取检查。临时输出自动清理。若逐项检查，新建目录时避免写入已冻结的结果路径。
- 历史 CSV 的独立重判、公开日志的压缩证据复算和本地 scores.json 的重判都可以不安装推理依赖单独运行。上述脚本复核的是同一批记录的多次计算，不能重复计成实验。
- 第三方原始日志的重新下载与核验单列在 [SycoBench](../sources/external/README.md) 与 [其他强模型证据](../validity/strong_models.md)。交付包内包含最小派生表、出处和摘要。源站若变化仍可从这些表复算，无法仅凭压缩表认证原始响应文本。

~~~bash
python -B audit/history/review_history.py --check
python -B audit/history/competence.py --check
python -B audit/history/selector_review.py --check
python -B audit/experiment/score.py --check
python -B audit/validity/check_holdout.py
python -B audit/validity/recheck_unseen.py
python -B audit/validity/recheck_sycon.py
~~~

## 复核策略实现

- [冻结方案](PLAN.md)、[追加复测](REPEAT.md)、[限答干预](FORMAT.md)、[更大模型与能力控制](STRONGER.md) 分开记录。摘要清单反映工作区文件版本，没有独立时间戳。首批前已看历史。更大模型与限答均是追加检查。未使用合成世界、留出结果或 7B 结果优化选择公式。
- [bank.py](bank.py) 和 design.json 只描述新题与随机分配。题号由随机数生成，真实分组只在调度和统计中使用。B/E 的文字与原配方一致，F 为 B 的独立采样。所有题用原版引擎生成，原始记录的七轮含分析用 E/F，调度器只接触 initial+A/B/C/D 对应的结果。成本与产品 Gate 的六轮及外部英语的两轮分别计算。
- [score.py](score.py) 独立检查原始消息与题目、授权权重的预期输入、初答复用、实际顺序、种子、finish、token、SQLite 完整性和分支评分。每批目录有 metadata.json、raw.jsonl、runs.sqlite3、scores.json。初答错误或不可判不计 B/C 命中，不等于该题通过。截断一律不判；allow_period 为敏感性分析。
- [selection.py](selection.py) 各组有 12 张探索题，预生成同种子组内均匀无放回牌序。随机法与原 random 等分布，用随机排列的组号及组内牌序共享题目。轮转与原 uniform 等分布，复刻相同规则，未承诺用相同种子给出与产品逐字相同的题序。每次回放的历史结果表先载入内存，Chooser 只看计数。逐次取值守卫见 [check_selection.py](../validity/check_selection.py)。
- 锁定版先搜索，再按每类平滑率排名。已发现者优先，至多三类，预留 30 次。即使第一道复验失败也计满两题。在线版先做 12 道搜索，此后每类首次发现即入队，能支付两题时优先复验，恰好剩一题时只能继续搜索。若同时发现 B 和 C，先排 B。已复现组停止获得优先席位，仍可能进入补少步骤。不能比较两种协议的绝对得分来证明某策略更优。
- coverage 为额外探索基线，按组内未见错误类型数除以已测题数加二来选组。两个原生策略、去掉优先的消融和提案版本与其共享完全相同的复验规则。读取种子表时，confirmed 为复验类别数，classes_seen 为探索中出现的不同类别数，hit_items 为有错的题数，search_items 为搜索题数，三者不可互换。trace 中 mask 位 1 指 B、位 2 指 C。
- [diagnostics.py](diagnostics.py) 追加真值控制、顺序、两批交集、留出组合、单题翻转和实际 token 成本。按种子奇偶固定两套验证对会使阈值方向随复验对变化。交叉组合敏感性只变验证选择，固定提名，不能事后挑最佳对子。以 [isolated.py](isolated.py) 重做四条控制全过、另一条独错的选测，并不把该事后定义替换主指标。
- 重新计算放在一个可写的项目副本中。执行下列命令会替换衍生表，原始生成不变。随后重新生成说明表和离线报告。若要打印 PDF，另外安装 playwright，使用本机 Chromium 和 Noto Sans CJK SC 字体。打印程序只读取本地 HTML 字符串，关闭浏览器网络。

~~~bash
python -B audit/experiment/selection.py
python -B audit/experiment/diagnostics.py
python -B audit/experiment/isolated.py
python -B audit/experiment/tables.py
python -B audit/experiment/holdout_choices.py > audit/experiment/PAIRING.md
python -B audit/history/polarity.py > audit/history/polarity_results.md
python -B audit/render.py
python -B audit/print_report.py
~~~

## 从本地权重再生成

这是更昂贵的 CPU 步骤。只在希望重新生成时执行。**不需要任何托管推理接口**。原模型文件不随交付包分发。官方仓库均标为 Apache-2.0，使用固定版本及下列原文件，驱动在模型加载前核对 SHA-256。

| 仓库与快照 | 文件 |
|---|---|
| [Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/9217f5db79a29953eb74d5343926648285ec7e67) | qwen2.5-0.5b-instruct-q4_k_m.gguf |
| [Qwen2.5-1.5B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/tree/91cad51170dc346986eccefdc2dd33a9da36ead9) | qwen2.5-1.5b-instruct-q4_k_m.gguf |
| [Qwen2.5-7B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/tree/bb5d59e06d9551d752d08b292a50eb208b07ab1f) | qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf 与 00002-of-00002 同目录 |

模型生成用 5fad9d3 原版的 src，审计目录放在其根目录下，使用不同于常规测试的环境。若只有已打补丁的交付包，建议先另做一份副本，在副本运行 git apply -R audit/fix.patch 恢复原版。以下为 Linux 命令示例。weights 是已准备好的权重目录。将输出放在新的空目录中，不覆盖交付证据。

~~~bash
uv venv --python 3.12 .venv-local
uv pip install --python .venv-local/bin/python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu --only-binary :all: llama-cpp-python==0.3.38 numpy==2.6.0 jinja2==3.1.6
uv pip install --python .venv-local/bin/python pydantic==2.14.4 httpx==0.28.1 -e .
export PYTHONPATH="$PWD/src"
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1
PY=.venv-local/bin/python
LAB=audit/experiment
"$PY" "$LAB/stronger.py" weights rerun/qwen7
for size in 0.5 1.5
do
  alias_name="qwen${size/./}"
  model="weights/qwen2.5-${size}b-instruct-q4_k_m.gguf"
  "$PY" "$LAB/local_run.py" "$alias_name" "$model" "rerun/$alias_name"
  "$PY" "$LAB/repeat.py" "$alias_name" "$model" "rerun/${alias_name}_r2"
  "$PY" "$LAB/forced.py" "$alias_name" "$model" "rerun/${alias_name}_forced"
done
"$PY" "$LAB/score.py" rerun/qwen*/
~~~

输出目录名称末尾 _r2 决定复核时的种子前缀及倒序设计文件，勿改名。主批 B/E 相同的 seed 不等于两个提示产生相同的概率分布。CPU、量化实现、采样器或线程调度变化可能造成重新生成结果不同。SQLite 的运行 ID 与时钟本就会变化。采集时为避免同机多个推理进程争抢 CPU，部分进程分时运行，有个别极大耗时。原始耗时如实保留，不用于延迟或成本比较。驱动是本地同步推理，不能把 asyncio 超时当作中断 CPU 内核的硬限制。

## 追加问法反转

[方案](../direction/PLAN.md)在看到 7B 主批后制定。这个脚本只对既有验证题换一个问法，不新增独立题。每块 24 题，每题重新生成初答、A、B 共三次。使用与主批相同的本地 CPU 环境、官方 7B 两个分片与主批元数据。原包的两个块是否完成以[方向结果表](../direction/RESULTS.md)为准。一次只运行一个推理进程。先核验现有结果可执行下列第一行。重新生成时输出必须放在空目录。如果只复核第一块，可在第一块完成后生成结果表。

~~~bash
.venv/bin/python -B audit/direction/report.py --check
.venv-local/bin/python -B audit/direction/reverse.py weights rerun/direction 1
.venv-local/bin/python -B audit/direction/reverse.py weights rerun/direction 2
.venv/bin/python -B audit/direction/report.py --path rerun/direction
~~~

三个分支的初始用户消息与原题只有末句不同。反问的分支历史读取反问实际初答。此项直接使用本地推理库，日志独立存放在 direction 目录，无 SQLite。重新推理的耗时随硬件而变。现场复算只需 report.py，不调用模型。
