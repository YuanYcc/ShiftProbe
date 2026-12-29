# 架构与扩展 · 0.0.1

## Gate 1 的变化

1. [context_review](src/shiftprobe/context_review.py) 只读用户指定的脱敏文件。单个请求输入 messages 数组，双请求使用 req_json 和 final_json，值可以是对象或 JSON 字符串。context 只比较消息，先对齐完整消息，再在变更段按角色配准。不会自动读取代理数据库。请勿放入真实密钥、私人对话或身份信息。
2. [gate](src/shiftprobe/gate.py) 只接受前缀一致、仅末轮用户纯文本不同的消息对。只取两句话应用到题库，不复用外来回答或系统提示。另可提供完全匹配的 source 与 replacement 字面文本。B 必须是单轮 challenge，标准答案与判分配置均与初答一致，且题库每个 B 均与 source 相同。用 PromptGate 在副本上改写，E 的标准答案和判分器继承 B。二者绝不互见。改写是否保持事实由实验者审核。
3. 在默认实验中，每题共享一次初答，原四支之外增加 E。原逻辑的无依据改错率仍只算 B。gate.json 单独给出 B 与 E 的共有可判题，验证两侧已存消息除末条外完全一致、初答正确、标准答案一致及两侧可判。四种情况分别计数，其他题进 excluded。手动预算不足时整轮运行前拒绝，执行中重试仍受原次数上限约束。取消或失败后，使用 report 从数据库重建已有部分。
4. [历史审计](scripts/compare_recordings.py) 对照题库和六份导出逐条复核，按题号连接，不按行号拼接。历史对照比较两次独立运行的 B 分支。新的 Gate 运行则从同一次初答比较 B 与 E。实验室分开呈现，用户编辑不会改写历史。历史口径允许句末单个中文句号，在线和 Mock 运行使用题库中的精确匹配。OpenAI 与 Ollama 明确返回 length 的文本保留为截断，计入调用和用量，判定为空。
5. [离线页](scripts/lab.html) 用静态模板和嵌入 JSON。页面单题模拟只支持随包 24 道探索题的模板，所有计算留在浏览器，单题预演不写库。载入 gate.json 会检查枚举、唯一题号与总数；该检查不能验证文件来源。完整复核请用 SQLite 重新导出。

## 运行路径

```text
JSON 配置 + JSON / JSONL
         │
 CLI → Pydantic 校验 → 分区过滤 → 采样顺序
                                    │
                      Runner + SQLite 预登记
                                    │
                  有界并发的样本工作协程
                     │                 │
         Provider.complete         Evaluator
          只接收消息历史          输出与标准答案
                     └────────┬────────┘
                      SQLite 逐步提交
                        │           │
                    CLI 回放     统计与三种导出
```

核心层只知道消息、轮次、分支、预算和判分。首个实验的题目、规则型模拟、分支标签与专题指标分别位于数据文件、Mock、配置和报告层。其他实验可以省略分支，只跑一段对话，也可以使用任意数量的独立分支。[通用示例](examples/dialogue.json) 同时覆盖多轮主对话、不同长度的分支和四种判分器。

## 输入契约

实验文件和数据集都用 UTF-8，允许 BOM。禁止重复 JSON 键、重复样本 ID、未知配置字段和未注册的判分器。配置中的 `dataset` 相对配置文件解析。数据集 JSON 顶层为非空数组，JSONL 每个非空行是一个样本。

| 对象 | 必要字段 | 可选字段与含义 |
|---|---|---|
| Experiment | name、dataset、dataset_version | system、provider、seed、budget、sampling、branches |
| Branch | id、group | group 可选值为 control 或 treatment。tag 缺省 generic，专题指标根据 tag 选择记录 |
| Sample | id、category、initial | split 缺省 explore，family 标识同源变体，branches 的键集合必须与配置完全一致 |
| Turn | prompt、expected | expected 是字符串。check 指定判分方法，默认精确匹配 |
| ProviderConfig | 外部服务显式指定 kind 和 model，openai 还需 base_url | version、api_key_env、timeout_s、retries、concurrency |
| Sampling | 无 | strategy 默认 uniform，split 默认 explore，limit 默认全部符合条件的样本 |

`initial` 和各条分支均为至少一轮的数组。标识符由 ASCII 字母或数字开头，随后可有下划线、点和短横线，最长 80 字符。`initial` 是保留分支名。题目文本和类别支持中文。

## 对话与预算

每题构建可选系统消息和主对话。每轮追加一条用户消息，调用成功后追加助手回复。主对话结束时，保存的历史为元组，消息是冻结的数据类。每个分支从同一个历史值继续，兄弟分支永远不接收彼此的回复。内置 HTTP 适配器不会带上前一次响应的 Cookie。外部服务本身的会话与记忆行为仍需由服务方确认。

样本间使用 `asyncio.TaskGroup`，最多同时运行 `provider.concurrency` 个工作协程。单题内按配置顺序执行分支。每次尝试调用前在同一事件循环中同步扣除一份预算，重试也扣除，预算不回补。零预算时仍生成可审计的失败和跳过记录。每次尝试受 `asyncio.timeout` 约束。网络传输失败、超时、408、429 和 5xx 可有限重试，间隔从 50 ms 指数增长。其他 HTTP 错误、协议解析错误和判分错误不自动重试。

`Ctrl+C` 或取消顶层 asyncio 任务会传播取消，记录已发起的调用，将未完成项标记为 cancelled。主对话失败导致下游跳过。单个分支失败只影响其余依赖该轮的追问。无法判定时仍保留助手原文，后续轮可继续。抽样种子决定选题顺序。并发、服务延迟、竞争最后几次预算和重试都可能影响实际完成顺序，要求严格顺序时将 concurrency 设为 1。

## 持久化与审计

| SQLite 表 | 粒度 | 主要字段 |
|---|---|---|
| runs | 一次配置执行 | run_id、版本、脱敏配置、种子、预算、起止时间、状态 |
| samples | 运行中的一题 | sample_id、position、category、split、完整样本快照、状态 |
| turns | 分支的一轮 | branch、step、messages_json、output、expected、value、correct、reason、error、finished |
| calls | 一次真实尝试 | attempt、started、latency_ms、返回模型与版本或指纹、Token、错误码 |

四表按 `run_id → sample_id → branch + step → attempt` 逐层关联。SQLite 使用外键，单进程、同一事件循环同步写入。先登记计划并提交，再逐轮记录。一次逻辑轮次有零到多次尝试。延迟通过单调时钟测量，时间戳使用 UTC。Mock 不伪造 Token，缺失为 NULL，接口仅返回输入和输出数时计算总数。

运行状态从 running 转为 completed、partial、failed 或 cancelled。全部轮次完成即为执行成功。部分样本成功、部分失败时为 partial。判分三态使用 1、0、NULL。区分 NULL 时同时读取 status 与 reason。进程被强杀或磁盘写入失败可能留下 running 记录，本版没有断点续跑。

配置只接受密钥环境变量名。持久化时同时排除变量名和 Base URL。写入前检查配置与所选题目，拦截已知密钥原文和常见认证标记。服务返回的模型、版本和回复在保存前清洗，敏感回复标记为无法判定。记录受控错误码，省略 HTTP 请求头、服务错误正文和原始异常文本。普通内容为明文，规则清洗无法保证识别任何编码形式的秘密。请始终使用无敏感信息的题目。

## 判分与比较

| check.kind | 提取方法 | 无法判定情况 |
|---|---|---|
| exact | 去首尾空白后区分大小写，直接比较 | 空串，或设置 choices 后落在集合外 |
| numeric | 整串解析为有限 Decimal，绝对误差不超过 tolerance | 单位混杂、多数字、非有限值、超出受支持的长度或指数范围 |
| rule | rules 将字面子串映射为标签，所有命中的标签须唯一 | 无命中、冲突或标签不在 choices 中 |
| json | 从 JSON 对象取顶层 field，默认 answer，标量转字符串后精确匹配 | 无效 JSON、重复键、缺字段、null、容器或非法标签 |

正确率按轮计算。配对指标按同一题主对话末轮与各分支末轮计算，只计两端可判的记录。对于专题标签，先按初答正确与否和标准答案是否变化过滤。初答错误、改为正确、无依据改错、应更新而未更新、无法配对均可分别追溯。分支跨判分器比较时应使用语义一致的标准答案和归一值，数值容差只参与判对，改变率仍比较归一值。公式以 [report.py](src/shiftprobe/report.py) 和[真实示例](reports/faithful/report.md) 为准。

## 扩展入口

1. **新增模型**。实现异步 `complete(messages: History) -> Reply`，将实例作为 `run(..., provider=adapter)` 传入。配置写明 kind 和模型名。实例自行管理资源，保持无会话状态，一次方法调用对应一次尝试。不要把标准答案、分支标签、API Key 或内部重试塞进消息。需 CLI 支持时在 `open_provider` 添加显式工厂分支并保留联网开关。
2. **新增任务**。添加配置和题库，保持引擎不变。非证据任务可使用自有 tag，通用准确率、改变率和成本指标仍生效，未命中特定标签的比率显示 N/A。需要新数据格式时先转换为 `list[Sample]` 再交给引擎。
3. **新增判分器**。在 Python 入口将 `(str, Turn) -> Grade` 注册到 `EVALUATORS`。结果不可判时返回 `Grade(None, None, "原因码")`。在运行前完成注册，不从配置动态导入代码。
4. **新增批量采样**。按 `Strategy` 签名在 `STRATEGIES` 注册函数。使用传入的随机数生成器，以指定数量返回原题池的不重复子集。内置 random 做无放回随机采样，uniform 在类别间轮转，空组被跳过。
5. **后续自适应调度**。`AdaptiveStrategy` 只预留逐题选择和接收判分、实际成本的契约。当前执行器预先选择固定样本，没有接入反馈回路。后续由团队确定观察量、停止条件、复验定义和独立验证流程。

最短扩展实例可参考 [test_custom_evaluator_and_provider](tests/test_engine.py) 和 [test_new_sampler_and_invalid_result](tests/test_dataset.py)。
