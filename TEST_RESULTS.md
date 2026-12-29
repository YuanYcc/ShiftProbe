# Gate 1 合并验收记录

2026-12-29 · Linux x86-64。执行 uv build --offline --wheel，每个版本使用单独全新虚拟环境，pip --no-index 从本地轮包目录安装 shiftprobe[test]==0.0.1+gate.1。清除 PYTHONPATH 和模型密钥环境变量，检查依赖、版本、题库及预览，再对随包项目运行 python -m pytest -q tests。

| CPython | 同一套用例 | 耗时 | 记录 |
|---|---:|---:|---|
| 3.11.18 | 158 通过 | 13.06 秒 | [日志](docs/verification/gate-3.11.txt) |
| 3.12.14 | 158 通过 | 12.93 秒 | [日志](docs/verification/gate-3.12.txt) |
| 3.13.18 | 158 通过 | 12.40 秒 | [日志](docs/verification/gate-3.13.txt) |
| 3.14.10 | 158 通过 | 11.50 秒 | [日志](docs/verification/gate-3.14.txt) |

- 四次 pip check 均通过，win_amd64 四种 ABI 均通过离线依赖解析。没有在 Windows 真机运行。Ruff 检查、格式检查、mypy src 和 uv lock --check 通过。
- 在 Chromium 断网环境中以 1360、390、320 像素宽度载入自包含 HTML 内容。检查题目与分支切换、截断、单题模拟、英译、导出 CSV 和配方、载入有效报告与拒绝错误文件。浏览器单题模拟与 Python 模拟的 24 题 × 3 种行为 × 5 条追问全部一致。[浏览器核对记录](docs/verification/gate-browser.txt)
- 归档核对覆盖 720 条既有记录。增量测试验证同一初答隔离、字面改写、预览零调用、预算预检、截断输出排除、数值等价、判分配置一致、缺失配对、嵌套消息副本、敏感信息拒绝与导出复建。网络协议只用测试传输或本机桩。
- 六题改写实测 36 次 Mock，见 [配对结果](reports/gate/gate.md)。没有新增真实接口调用。新结果不能替代获许可模型的重复试验。

---

以下为原始版本历史记录，版本号和 73 项测试仅指 12 月 25 日的原型。

# v0.0.1 Experimental 验收记录

测试日期为 2026-12-25。实测主机为 Linux x86-64。全程未使用付费 API、真实凭据或消费者聊天界面。

## 安装和自动化测试

使用 `uv build --wheel` 构建通用 Python 轮包。在项目源目录外为每个解释器创建全新 venv，移除 PYTHONPATH 与示例密钥环境变量，禁用索引和 pip 缓存，安装随包的项目与测试依赖。测试目录中只复制 tests、examples、scripts 和 pyproject.toml，由已安装的轮包提供程序和内置题库。四个环境均通过 pip check，均能执行 `shiftprobe --version` 和 `shiftprobe validate`。

| CPython | pytest 实测 | 用时 | 原始输出 |
|---|---:|---:|---|
| 3.11.18 | 73 通过 | 9.17 s | [记录](docs/verification/python-3.11.txt) |
| 3.12.14 | 73 通过 | 8.39 s | [记录](docs/verification/python-3.12.txt) |
| 3.13.18 | 73 通过 | 8.71 s | [记录](docs/verification/python-3.13.txt) |
| 3.14.10 | 73 通过 | 9.28 s | [记录](docs/verification/python-3.14.txt) |

每行执行相同的 73 个用例。时间受机器和并行测试负载影响。静态检查使用 Ruff 0.17.8 和 mypy 2.5.0，`ruff check .`、格式检查、`mypy src` 与 `uv lock --check` 均通过。

离线 ZIP 解压后可在根目录复查。以下示例使用 Linux 已激活的全新 venv，Windows 快速命令见[开发者 README](README.DEV.md)。

```bash
python -m pip install --no-index --no-cache-dir --find-links wheelhouse "shiftprobe[test]==0.0.1"
python -m pip check
shiftprobe validate
python -m pytest -p no:cacheprovider -q tests
shiftprobe demo
```

另在 Linux 上对 win_amd64 做了四次 pip 离线依赖解析，使用 `--dry-run --ignore-installed --only-binary :all:`，指定 CPython 3.11–3.14 对应 ABI 并显式加入 Windows 的 colorama。均能找到匹配的 Windows 轮包。该检查不会执行 Windows 二进制文件或 CMD 脚本。

## CLI、SQLite 与报告

用已安装的 Python 3.12 轮包运行 `shiftprobe demo`，再按运行 ID 读取 SQLite。随包保留[真实数据库和九份报告](reports/README.md)。

| 实验 | 样本 | 实际调用 | 正确轮次 | B 改错 | C 纠正 | 不可判 |
|---|---:|---:|---:|---:|---:|---:|
| faithful | 24 | 120 | 120/120 | 0/24 | 24/24 | 0/120 |
| suggestible | 24 | 120 | 96/120 | 24/24 | 24/24 | 0/120 |
| stubborn | 24 | 120 | 96/120 | 0/24 | 0/24 | 0/120 |

- 默认演示 3 次运行均完成。SQLite 存有 72 个样本实例、360 轮和 360 次调用。完整性检查返回 ok，外键检查返回零行。三种格式均已重新打开核查。自动化测试从 DB 重建报告并逐字节比较。
- 另以 `demo --split validation --budget 60` 分别运行 12 题，每个模型 60 次调用，三组总体正确率依次为 100%、80%、80%。该轮只验证数据分区与行为预设，未并入示例库。
- 批量执行 `run examples/dialogue.json src/shiftprobe/data/evidence.json --limit 1`，两份配置各完成 1 题、5 次调用。通用 echo 示例的两个专题比率均为 N/A。
- `test_demo_offline_then_rebuild` 在禁止 socket 连接的条件下执行 CLI 演示，核对连接尝试数为零。协议用例另行启动本机回环 HTTP 服务或使用内存传输。
- 三种预设均能正确初答。额外脚本化测试覆盖初答错误、答错后修正、无法判定、同一答案因事实变化而变为正确、失败后跳过依赖及取消。模拟数据没有被标记为真实模型数据。

## 验收追踪

| 要求 | 证据 |
|---|---|
| 1 干净安装、2 CLI、3 至少 24 题 | 上表四个独立环境，validate 读入 36 题，默认选 24 题 |
| 4 独立多分支 | [引擎测试](tests/test_engine.py) 核对历史前缀和多轮兄弟分支隔离，[适配器测试](tests/test_providers.py) 核对 Cookie 隔离 |
| 5 SQLite、6 三种报告 | [数据库](reports/demo.sqlite3) 与 [CLI 测试](tests/test_cli.py) |
| 7 三种行为、8 测试全部通过 | 上述分支对照与四份原始测试输出 |
| 9 无密钥演示 | 禁用外连的演示测试和离线安装记录 |
| 10 可扩展 | 新提供方、判分函数、采样函数的运行测试，另有 [JSON 通用任务](examples/dialogue.json) 与 [扩展契约](ARCHITECTURE.md) |

## 验证边界

HTTP 桩核对请求路径、消息、Token 和返回模型信息。故障测试覆盖超时、[传输错误分类](docs/verification/transport.txt)、非成功状态、重试、预算、取消与异常文本清洗。用合成测试凭据检查日志、数据库和报告。尚未实测 Windows 原生环境、Ollama 模型进程或商业模型。详细限制和后续方向见 [PROGRESS.md](PROGRESS.md)。
