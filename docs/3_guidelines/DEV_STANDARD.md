# llm-gateway 开发规范手册

> **状态**: 强制执行  
> **适用范围**: 所有对 llm-gateway 的代码变更  
> **最后更新**: 2026-06-16

---

## 0. 模块参考（先读这里）

llm-gateway 是一个**纯 Python SDK**，不是 HTTP 服务。代码结构扁平，无多层架构。

### 模块清单（v0.2.0）

| 模块 | 文件 | 职责 |
|------|------|------|
| 配置 | `config.py` | `GatewaySettings`、`ModelSpec`、`PurposeRoute` 的 Pydantic 模型 |
| 适配器 | `adapters.py` | `ChatAdapter` Protocol、`OpenAICompatibleAdapter`、`ADAPTERS` 注册表 |
| 错误分类 | `error_classifier.py` | `ErrorKind` 枚举、`classify()` 纯函数 |
| 限速器 | `rate_limiter.py` | `RateLimiter`：Redis 滑动窗口，主动控速 |
| 配额追踪 | `quota_tracker.py` | `QuotaTracker`：Redis 冷却状态管理 |
| 通知 | `notifications.py` | `AlertSink` Protocol、`GatewayAlert` 数据类 |
| 路由 | `router.py` | `Router`：候选遍历、tenacity 重试、降级编排 |
| 服务入口 | `service.py` | `Gateway`：公共 API（`complete`、`complete_with_usage`、`complete_structured`） |
| 工具 | `json_utils.py` | `extract_json()` |
| 异常 | `exceptions.py` | `GatewayError`、`GatewayConfigError`、`GatewayCallError` |
| 公共导出 | `__init__.py` | 模块级 `configure()`、`get_gateway()`、公共类型 |

**所有设计决策见**：[DESIGN_DECISIONS.md](../1_architecture/DESIGN_DECISIONS.md)

---

## 1. 核心原则

### 1.1 优先级顺序

```
SDK 边界完整性 > 系统稳定性 > 安全性 > 代码可读性 > 性能
```

- **SDK 边界**排在最高位：破坏边界（引入消费方逻辑、硬编码 provider 名、引入 Telegram 依赖）是结构性错误，比任何性能问题都严重。
- **安全性**位于稳定性之后，因为 SDK 不处理用户数据，主要安全风险是 API key 泄露，规则见第 6 节。

### 1.2 SDK 边界（最高优先级规则）

> llm-gateway 是**通用工具层**，不含任何消费方的特定业务逻辑。

**严禁**：
- 代码中出现任何 provider 名称的条件分支（如 `if model_key == "gemini"` 或 `if adapter == "groq"`）
- 引入 Telegram、邮件、Slack 等通知库作为运行时依赖
- 引入 career-master 或 stock-agent 的业务概念
- 在代码中硬编码 model 名称、API base URL 或 API key

**规则**：所有 provider 特定配置（模型名、endpoint、关键词）均通过 YAML 注入，代码对 provider 透明。

### 1.3 依赖最小化

引入新依赖前必须安全评估。**2026-03 LiteLLM 供应链攻击**（含凭证窃取 payload）是本项目不使用 LiteLLM 的直接原因。

**当前运行时依赖（仅 5 个）**：

```
openai              # 官方 SDK，所有 OpenAI-compatible provider 共用
pydantic            # 配置校验
pydantic-settings   # 环境变量读取
tenacity            # 重试策略
pyyaml              # YAML 加载
redis[asyncio]      # 状态持久化（v0.2.0 起）
```

**测试依赖**：
```
pytest
pytest-asyncio
fakeredis           # 纯内存 Redis，CI 无需真实容器
```

新增依赖前需明确：用途是什么？有无更轻量替代？是否经过安全审查？

### 1.4 单一代码路径

Router 的 fallback/cooldown 编排逻辑只有一条路径。不为"测试环境"、"开发模式"设计不同代码路径。测试通过 fakeredis 和 stub adapter 注入，不修改主代码路径。

---

## 2. 编码标准

### 2.1 Python 版本

`requires-python = ">=3.11"`。使用现代语法：

- 联合类型：`str | None`（不用 `Optional[str]`）
- 模式匹配：`match`/`case`（适合 ErrorKind 分发）
- 内置泛型：`list[str]`、`dict[str, float]`（不用 `List`、`Dict`）

### 2.2 类型注解

- 所有**公共函数和方法**必须有完整类型注解（参数 + 返回值）
- Protocol 类方法必须有类型注解
- 私有方法（`_` 前缀）酌情添加，复杂返回类型必须标注
- 禁止使用 `Any`，禁止 `# type: ignore`（遇到需要 ignore 的情况，说明设计有问题）

```python
# 正确
async def complete(self, purpose: str, messages: list[dict[str, str]]) -> tuple[str, str, int | None]:

# 错误
async def complete(self, purpose, messages):
```

### 2.3 注释原则

**默认不写注释**。以下情况才添加：

- 隐含约束（如"TTL 必须 ≥ 60，否则窗口计数会在重置前过期"）
- 特定 bug 的 workaround（简述是哪个 bug）
- 会让读者感到意外的行为（如 fail open 的 except 块）

**不写**：
- "代码做了什么"的注释（变量名已说明）
- 引用 issue 编号或任务名（放在 commit message 或文档里）
- 多行 docstring 块（一行 docstring 或无 docstring，不要写段落式说明）

### 2.4 Async 模式

SDK 的所有 I/O 路径必须是 async。

```python
# 正确
await asyncio.sleep(wait)

# 错误 — 阻塞事件循环
import time; time.sleep(wait)
```

`configure()` 是 async，在消费方的 lifespan/startup hook 中 await，**不允许懒初始化**（懒初始化会把 async 变成同步）。

Redis 客户端使用 `redis.asyncio`（即 `aioredis`），不使用同步客户端。

### 2.5 错误处理

三类错误，三种处理方式：

| 错误类型 | 抛出时机 | 使用异常 | 调用方行为 |
|----------|----------|----------|------------|
| 配置错误 | `configure()` 启动时 | `GatewayConfigError` | 程序应终止，不捕获继续 |
| 调用失败 | 所有候选耗尽时 | `GatewayCallError` | 调用方捕获并处理降级 |
| Redis 故障 | 任意 Redis 操作 | 捕获后 `logger.warning`，不传播 | fail open |

**fail open 模式**（Redis 异常）：

```python
try:
    return await self._redis.exists(key)
except ConnectionError:
    logger.warning("Redis unavailable, treating %s as available", model_key)
    return True   # fail open：Redis 不可达时不阻断 LLM 调用
```

**不允许**：
- 空 `except` 块（不知道是什么异常，就不要捕获）
- 捕获 `Exception` 后静默丢弃（必须至少 log warning）
- 在非边界处（内部函数）校验参数合法性

### 2.6 日志规范

使用标准 `logging`，不使用 `print()`。

```python
import logging
logger = logging.getLogger(__name__)
```

**日志级别**：

| 级别 | 使用场景 |
|------|----------|
| `DEBUG` | 每次 LLM 调用的详细参数（默认不输出） |
| `INFO` | 重要状态变化：configure 成功、候选切换、冷却开始 |
| `WARNING` | 可恢复的降级：Redis 不可达、alert_sink 调用失败、fallback 到次选模型 |
| `ERROR` | 不可恢复的失败：所有候选耗尽（在抛 GatewayCallError 之前 log） |

**禁止**：
- 在日志中打印 API key 或任何认证凭证
- 在 INFO 级别记录请求/响应全文（可能含用户隐私，放 DEBUG）

### 2.7 ErrorKind 分发模式

Router 对 ErrorKind 的处理是 SDK 的核心逻辑，必须精确对应设计规格（[v0.2.0_SPEC.md](../2_specifications/v0.2.0_SPEC.md) 第 4 节）：

| ErrorKind | Router 行为 | 写冷却 | 触发 alert_sink |
|-----------|-------------|--------|-----------------|
| `RATE_LIMIT` | 跳过候选，继续下一个 | 否 | 否 |
| `QUOTA` | 跳过候选 | 是，冷却到次日 UTC 0 点 | 否 |
| `AUTH` | 跳过候选 | 是，`auth_cooldown_seconds` | 是（AUTH_FAILURE） |
| `TRANSIENT` | tenacity 重试，耗尽后跳过 | 是，`transient_cooldown_seconds` | 否 |
| `FATAL` | 跳过候选 | 是，`fatal_cooldown_seconds` | 否 |

**tenacity 仅对 TRANSIENT 重试**。其他 ErrorKind 直接跳过候选，不走 tenacity。

### 2.8 alert_sink 调用规范

SDK 内调用 alert_sink 时必须包裹 try/except，sink 失败只打 warning，不中断主流程：

```python
try:
    await self._alert_sink(GatewayAlert(...))
except Exception:
    logger.warning("alert_sink raised, main flow continues")
```

alert_sink 未配置时（`None`），用空的 no-op 函数代替，不在调用处 if 判断。

---

## 3. 模块职责边界

各模块只做自己职责范围内的事，不跨模块直接读写状态。

### 3.1 禁止的跨模块行为

- `ErrorClassifier` 不得访问 Redis（纯函数）
- `RateLimiter` 不得修改 `QuotaTracker` 的冷却状态
- `notifications.py` 只定义接口（Protocol + dataclass），不实现任何通知逻辑
- `service.py`（Gateway）不得直接操作 Redis，通过 `Router` 间接使用
- `adapters.py` 不得引入任何业务逻辑

### 3.2 新增模块标准

若需新增模块，须满足：

1. 单一职责，用一句话描述清楚
2. 公共接口有类型注解
3. 不引入新的外部依赖（或通过安全评审）
4. 更新 `__init__.py` 导出（如需公开）
5. 更新本文档的模块清单

---

## 4. 测试规范

### 4.1 框架与配置

```
pytest + pytest-asyncio
```

异步测试统一使用：

```python
import pytest

@pytest.mark.asyncio
async def test_something():
    ...
```

`conftest.py` 中配置 `asyncio_mode = "auto"`（避免每个测试都写 decorator）。

### 4.2 Redis 模拟

**使用 `fakeredis.aioredis.FakeRedis`，不允许 mock Redis 方法**。

理由：mock Redis 方法不能测试 key 过期逻辑（TTL 语义），而 fakeredis 完整实现了 Redis 协议，包括 `EXPIRE`、滑动窗口计数等。

```python
import fakeredis.aioredis

@pytest.fixture
def fake_redis():
    return fakeredis.aioredis.FakeRedis()
```

### 4.3 LLM Adapter 测试桩

**不允许 mock LLM Adapter**。用 **stub Adapter** 代替（实现 `ChatAdapter` Protocol 的测试类）。

理由：mock 框架（`unittest.mock`）测试的是"被调用几次"，而 stub adapter 测试的是"在给定行为下 Router 做了什么"，更贴近真实场景。

```python
class SucceedOnSecondCallAdapter:
    """第一次调用抛 RateLimitError，第二次成功。"""
    def __init__(self):
        self.call_count = 0

    async def complete(
        self, messages: list[dict[str, str]], *, temperature: float, top_p: float
    ) -> tuple[str, int | None]:
        self.call_count += 1
        if self.call_count == 1:
            raise openai.RateLimitError(...)
        return "success", 100
```

### 4.4 必须覆盖的场景（v0.2.0）

以下场景每个都必须有对应测试，不允许留空：

- `[ ]` **RATE_LIMIT**：429 → 跳过候选，不写冷却，下一候选成功
- `[ ]` **QUOTA**：429+quota 关键词 → 候选切换，冷却写入 Redis，冷却期内 `is_available` 返回 False
- `[ ]` **AUTH**：401 → 冷却写入 Redis + alert_sink 被调用一次
- `[ ]` **TRANSIENT**：5xx → tenacity 重试 N 次，耗尽后切换候选
- `[ ]` **Redis 断线**：`ConnectionError` → LLM 调用继续（fail open），打 `warning`
- `[ ]` **alert_sink 异常**：sink 抛 Exception → 主流程不中断，打 `warning`
- `[ ]` **全部候选耗尽**：alert_sink(ALL_MODELS_DOWN) 被调用 + 抛 `GatewayCallError`
- `[ ]` **configure redis_url 缺失**：启动时立即抛 `GatewayConfigError`
- `[ ]` **configure Redis 连接失败**：ping 失败抛 `GatewayConfigError`

### 4.5 测试文件组织

```
tests/
├── conftest.py              # 全局 fixtures（fake_redis、stub adapters）
├── test_error_classifier.py # classify() 各 HTTP 状态码 + 关键词组合
├── test_rate_limiter.py     # 滑动窗口逻辑、Redis 断线 fail open
├── test_quota_tracker.py    # 冷却写入/查询/清除、各 ErrorKind 对应 TTL
├── test_router.py           # 各 ErrorKind 的 Router 编排行为（核心测试）
├── test_notifications.py    # alert_sink 调用、异常隔离
└── test_configure.py        # configure() 校验、Redis ping
```

### 4.6 运行测试

```bash
cd "D:\AI Project\llm-gateway"
pip install -e ".[dev]"
pytest tests/ -v
```

---

## 5. Git 工作流

### 5.1 分支策略

直接在 `master` 分支开发（项目规模小，无需 feature branch）。

发版前必须确保：
1. `pytest tests/ -v` 全绿
2. `pyproject.toml` 中 `version` 已更新
3. 无未提交文件

### 5.2 Commit 规范

使用语义化 commit 前缀：

```
feat: 新增 ErrorClassifier 模块
fix: 修复 QUOTA 冷却时长计算错误
refactor: 将 tenacity 重试逻辑从 Router 拆分为独立方法
test: 补充 alert_sink 异常隔离测试
docs: 更新 v0.2.0 SPEC 中的 Redis key 结构
chore: 更新 redis[asyncio] 版本到 5.1
```

**不写**：引用 issue 编号（放文档）、描述"做了什么"而不是"做了什么改变"。

### 5.3 发版前 Checklist

在打 tag 之前，逐项确认：

- [ ] `pytest tests/ -v` 全绿
- [ ] `pyproject.toml` 中 `version` 已更新为新版本号
- [ ] `docs/1_architecture/ROADMAP.md` 中版本状态已更新
- [ ] 如有 Breaking Change：消费方 migration 文档已更新（见 `docs/4_integration/`）
- [ ] 无未提交文件（`git status` 干净）

打 tag 流程见 [RELEASE_GUIDE.md](RELEASE_GUIDE.md)。

---

## 6. 安全规则

### 6.1 API Key 管理

> API key 绝对不能出现在代码、YAML 文件或 git 历史中。

**强制规则**：
- YAML 配置文件只写**环境变量名**（`api_key_env: "GEMINI_API_KEY"`），不写 key 值
- API key 通过 `os.environ` 或 `.env` 文件（`.gitignore` 中）提供
- 禁止在任何 log 输出中打印 API key（包括 DEBUG 级别）
- 禁止在 assert / exception message 中包含 API key 值

`.gitignore` 必须包含：

```
.env
*.env
gateway_config.yaml   # 若本地配置含 redis_url，也不应提交
```

### 6.2 Redis 连接安全

`redis_url` 中若含密码（`redis://:password@host:port/0`），与 API key 同等级别处理，不写入代码或提交到 git。

### 6.3 依赖安全

- 新增依赖必须检查 PyPI 发布历史，确认无异常版本
- 不引入知名度低的库作为 SDK 运行时依赖
- pin 版本（在 `pyproject.toml` 中指定最低版本，consumers 在各自 requirements.txt 中 pin 具体版本）

---

## 7. 禁止事项速查

以下行为视为**严重违规**，代码审查必须拒绝：

| 违规行为 | 原因 |
|----------|------|
| `if provider == "gemini":` | 破坏 SDK 边界，provider 应通过配置区分 |
| `import telegram` 在 SDK 代码中 | 引入非必要依赖，SDK 通过 AlertSink Protocol 解耦 |
| `time.sleep(n)` 在 async 路径中 | 阻塞事件循环 |
| API key 硬编码 | 供应链安全问题 |
| mock Redis 方法代替 fakeredis | 测试无法覆盖 TTL 语义 |
| `except Exception: pass` | 静默吞掉错误 |
| tenacity 重试非 TRANSIENT 错误 | AUTH/QUOTA 重试无意义，且会触发多次 alert_sink |
| 懒初始化 `configure()` | 将 async 初始化拉回到同步路径 |

---

## 8. 常见场景示例

### 8.1 新增 Provider

只需修改 YAML，不改代码：

```yaml
models:
  deepseek-v3:
    adapter: openai_compatible
    model: "deepseek-chat"
    api_key_env: "DEEPSEEK_API_KEY"
    api_base_env: "DEEPSEEK_BASE_URL"
    max_tokens: 8000
    rpm_limit: 60
```

若该 provider 有特殊的 quota 错误响应关键词，通过 `quota_markers` 覆盖：

```yaml
  deepseek-v3:
    ...
    quota_markers: ["insufficient balance", "credit limit"]
```

### 8.2 新增路由目的地

在 `routing` 节点增加新的 purpose：

```yaml
routing:
  coding:           # 接口 C：代码专用
    primary: deepseek-v3
    fallbacks: [groq-llama70b, gemini-flash]
    temperature: 0.2
```

消费方调用 `llm_gateway.get_gateway("coding")` 即可使用，SDK 无需改动。

### 8.3 接入自定义 Adapter

若 Provider 不兼容 OpenAI API（如原生 Anthropic Messages API）：

```python
# 在消费方项目中实现
from llm_gateway.adapters import ADAPTERS, ChatAdapter

class AnthropicNativeAdapter:
    async def complete(
        self, messages: list[dict[str, str]], *, temperature: float, top_p: float
    ) -> tuple[str, int | None]:
        ...

# configure() 之前注册
ADAPTERS["anthropic_native"] = AnthropicNativeAdapter
```

### 8.4 alert_sink 接入 Telegram

消费方实现，不在 SDK 内：

```python
# 在消费方的 infra/llm/gateway.py 中
from llm_gateway import GatewayAlert

async def telegram_sink(alert: GatewayAlert) -> None:
    await telegram_service.send_message(
        f"LLM Gateway [{alert.level}]: {alert.message}"
    )

# lifespan 中
await llm_gateway.configure(CONFIG_PATH, alert_sink=telegram_sink)
```
