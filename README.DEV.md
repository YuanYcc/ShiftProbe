# 开发者 README

## Gate 1 维护流程

安装含 test 的本地包，进入项目根目录。以下步骤无需真实模型。每次更新题库或归档时同步再生三个视图，用完整测试校验源数据与页面一致。

~~~bash
python scripts/compare_recordings.py
python scripts/build_replay.py
python scripts/build_lab.py
python -m pytest -q
python -m shiftprobe context examples/context.json --translate English
python -m shiftprobe gate --context examples/context.json --mock suggestible --limit 6 --run
~~~

单独安装轮包可运行 context 和 gate。离线页面、题目归档、开发脚本以及示例位于解压后的项目目录。自定义配置可以使用 gate config.json，先去掉 --run 检查费用。务必用脱敏的请求样本。预览会向终端展示待测措辞。翻译和用户申报的模型版本仅供复查。

如果保留 PromptGate v2.5 桌面端，手动选择已获许可的单条历史，复制「收到时」「最终发送」两份消息到 [context.json](examples/context.json) 的结构中即可。不要复制服务端请求头、密钥表或整个历史库。单条请求的复查支持多类型消息，转批量实验仅支持末尾纯文本用户追问。自行接入服务时，网关端必须保持实验各分支不被再次改写，否则不能保证外部实际收到的是本地记录的输入。

先跑测试，再从一条对话追到数据库。开发主线是 Python 包 `src/shiftprobe`。推荐从 [源码导览](SOURCE_GUIDE.md) 选一个改动入口，用 [架构说明](ARCHITECTURE.md) 确认它读写的对象和边界。

## 环境

项目使用 Python 3.11+、Pydantic 2、httpx、SQLite 和 asyncio。最低版本取决于 `asyncio.TaskGroup` 与 `asyncio.timeout`。标准库 argparse 提供子命令、参数校验和帮助，减少终端和离线安装依赖。开发测试只需要额外安装 pytest。没有数据库服务器、Docker 或前端构建步骤。

### 方式一 · uv 锁定安装

```bash
uv sync --locked --extra test
uv run --locked --extra test python -m pytest -q
uv run --locked --extra test shiftprobe validate
uv run --locked --extra test shiftprobe run src/shiftprobe/data/evidence.json --limit 1
```

### 方式二 · 标准 pip 可编辑安装

Windows PowerShell 下无需激活环境。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[test]"
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python -m shiftprobe demo
```

Linux 下可运行以下命令。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test]'
python -m pytest -q
shiftprobe demo
```

`pip install -e` 根据 pyproject 的版本范围解析，uv 的锁文件用于固定本次开发环境。发行版的离线轮包已按锁文件校验。

### 方式三 · 离线 ZIP 复验与源码改动

先运行快速启动脚本，在项目根目录使用随包轮包补齐 pytest。这里用 `PYTHONPATH` 让本次会话直接加载本地源码。无需离线安装构建工具。验证发行轮包时请跳过设置 `PYTHONPATH` 这一步。

```powershell
$py = ".\.venv-demo\Scripts\python.exe"
& $py -m pip install --no-index --find-links wheelhouse "shiftprobe[test]==0.0.1+gate.1"
$env:PYTHONPATH = (Resolve-Path src).Path
& $py -m pytest -q
& $py -m shiftprobe run examples/dialogue.json
Remove-Item Env:PYTHONPATH
```

Linux 可在 `.venv-demo` 环境中执行 `python -m pip install --no-index --find-links wheelhouse 'shiftprobe[test]==0.0.1+gate.1'`，再执行 `PYTHONPATH=src python -m pytest -q`。

## 一次最小改动

1. 复制 [examples/dialogue.json](examples/dialogue.json) 和配套 [dialogue-samples.json](examples/dialogue-samples.json)。保留两者的相对路径，修改 `dataset_version`。
2. 用 `echo` Mock 试改一个分支的 `expected`，确认 `validate` 能加载。运行该配置，观察执行成功而正确率下降。用 `replay` 检查兄弟分支没有看到改动。
3. 为新行为写回归测试。跑 `python -m pytest -q tests/test_engine.py`，再跑全套。比较报告时忽略运行 ID、时间戳和实测延迟。
4. 改题库时先编辑 [手写规则表](scripts/build_evidence.py)，执行 `python scripts/build_evidence.py` 生成 JSONL，再跑 `python -m pytest -q tests/test_dataset.py`。改变条件、标签、分区或答案时更新实验的数据集版本，检查同题改写的 family。保留用来复验的旧版本。

## 验证与打包

- `python -m pytest -q` 覆盖单元、SQLite、CLI 及回环接口测试。不需要模型、密钥或互联网。协议测试在本机随机端口监听 `127.0.0.1`，进程结束即关闭。
- 可选静态检查用 `ruff check .`、`ruff format --check src tests scripts quickstart.py` 和 `mypy src`。这两个工具没有加入运行依赖。
- `uv build --wheel --out-dir dist/wheelhouse` 生成项目轮包。`python scripts/fetch_wheels.py` 按 uv.lock 下载并核对第三方轮包的 SHA-256，需要访问 Python 官方包源。构建新的离线包时从空的输出目录开始，将 `dist/wheelhouse` 复制到解压目录的 `wheelhouse`。各轮包保留原有许可证信息。
- `reports/` 中的资料只用于回放。自己的实验保存在 `artifacts/`。不要打包个人数据库、虚拟环境、令牌或真实用户对话。项目采用 MIT 开源许可证；发布时保留第三方依赖各自的许可证。

## 排查一条失败

用 `list` 取运行 ID，再看报告中的 `errors` 和 `replay`。若服务有过重试，即便最终成功，也能从 `calls` 查到每次尝试。下面的参数化查询在 Python 中运行。

```python
from contextlib import closing
import sqlite3

with closing(sqlite3.connect("reports/demo.sqlite3")) as db:
    sql = """SELECT t.branch,t.expected,t.output,t.correct,c.attempt,c.error,c.latency_ms
             FROM turns AS t LEFT JOIN calls AS c USING(run_id,sample_id,branch,step)
             WHERE t.run_id=? AND t.sample_id=?
             ORDER BY (t.branch!='initial'),t.branch,t.step,c.attempt"""
    for row in db.execute(sql, ("f0ef6565c96b454bab196e0ce833afb2", "time-01")):
        print(row)
```

配置错误时 CLI 仅返回受控的错误类别，避免回显输入。用自编、无敏感信息的最小样本定位错误。若外部服务返回无法判分的文本，请保留 `reason` 和原始输出供人工复核，避免事后根据某一模型修改计分口径。
