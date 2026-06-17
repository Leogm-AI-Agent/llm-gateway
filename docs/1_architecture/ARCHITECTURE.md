# llm-gateway 架构文档

**当前版本**: v0.1.0（已发布）  
**下一版本**: v0.2.0（设计已冻结，待开发）

---

## 1. 项目定位

llm-gateway 是一个**独立 Python SDK**，定位为"自有 LiteLLM"：

- 不含任何业务项目的特定逻辑
- 配置（模型注册表、purpose 路由、fallback 链）完全由调用方提供
- 所有当前支持的 provider 均走 OpenAI-compatible 协议，一个 Adapter 覆盖全部
- 对外只暴露"用途（purpose）"概念，业务代码不出现任何 provider 名称

**为什么不用 LiteLLM**：2026-03 发生真实供应链投毒事件（恶意版本窃取服务器凭证并植入后门），该库是高价值攻击目标。我们自建 Router 约 150 行，依赖均为现有已审核库。详见 [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md)。

---

## 2. 目录结构

```
llm-gateway/
├── pyproject.toml
├── README.md                    # 面向外部调用方的使用文档
├── docs/                        # 项目内部文档（本目录）
└── src/llm_gateway/
    ├── __init__.py              # 公共导出：Gateway, configure, get_gateway, exceptions
    ├── config.py                # ModelSpec / PurposeRoute / GatewaySettings
    ├── adapters.py              # ChatAdapter Protocol + OpenAICompatibleAdapter
    ├── router.py                # Router：purpose → candidates，fallback + cooldown
    ├── service.py               # Gateway：complete / complete_with_usage / complete_structured
    ├── json_utils.py            # extract_json()
    └── exceptions.py            # GatewayError / GatewayConfigError / GatewayCallError
```

---

## 3. 模块职责（v0.1.0 现状）

### 3.1 config.py — 配置模型

```
GatewaySettings
├── models: dict[str, ModelSpec]      # 模型注册表
│   ├── adapter: str                  # 使用哪个 Adapter 类（默认 openai_compatible）
│   ├── model: str                    # 传给 Adapter 的模型名
│   ├── api_key_env: str              # API Key 的环境变量名（不存储 key 本身）
│   ├── api_base_env: str | None      # Base URL 的环境变量名
│   └── max_tokens: int
├── routing: dict[str, PurposeRoute]  # 路由表：purpose → 候选链
│   ├── primary: str                  # 首选模型 key
│   ├── fallbacks: list[str]          # 按序降级链
│   ├── temperature: float
│   └── top_p: float
└── 全局参数: default_purpose, structured_max_retries, fallback_cooldown_seconds 等
```

支持从 YAML 文件或环境变量加载，YAML 是首选方式。

### 3.2 adapters.py — Provider 适配层

```
ChatAdapter (Protocol)
    async complete(messages, *, temperature, top_p) -> (str, int | None)

OpenAICompatibleAdapter
    └── 覆盖：NVIDIA NIM / Gemini / DeepSeek / Groq / Qwen / vLLM 等所有 OpenAI 兼容端点

ADAPTERS: dict[str, type[ChatAdapter]]
    └── "openai_compatible" -> OpenAICompatibleAdapter
```

新增 provider 只需：① 实现 `ChatAdapter` Protocol → ② 注册到 `ADAPTERS` → ③ 在 YAML 里引用。

### 3.3 router.py — 路由与 Fallback

```
Router.complete(purpose, messages)
    1. 按 purpose 找候选链 [primary, *fallbacks]
    2. 跳过冷却中的候选
    3. 对每个候选：tenacity 重试（指数退避）
    4. 失败 → 进入 fallback_cooldown_seconds 冷却 → 尝试下一候选
    5. 全部失败 → raise GatewayCallError
```

冷却状态目前存内存（v0.1.0 弱点，v0.2.0 改为 Redis）。

### 3.4 service.py — 对外入口（Gateway）

```
Gateway(settings, purpose)
    ├── complete(system, user, output_language) -> str
    ├── complete_with_usage(system, user, output_language) -> CompletionResult
    └── complete_structured(system, user, schema, max_retries, output_language) -> BaseModel
```

`complete_structured` 内部循环：调 `complete()` → `extract_json()` → `schema.model_validate()`，失败重试。

---

## 4. 调用流程（v0.1.0）

```
调用方
  │
  ▼
llm_gateway.configure("gateway_config.yaml")   # 同步，解析 YAML
llm_gateway.get_gateway("quality")             # 返回 Gateway 实例（按 purpose）
  │
  ▼
gateway.complete(system_prompt, user_prompt)
  │
  ▼
Router.complete(purpose, messages)
  ├─ 候选 1（primary）→ tenacity 重试 3 次
  │      成功 → return
  │      失败 → cooldown 30s，继续
  ├─ 候选 2（fallback[0]）→ tenacity 重试 3 次
  │      成功 → return
  │      失败 → cooldown 30s，继续
  └─ 全部失败 → raise GatewayCallError
  │
  ▼
OpenAICompatibleAdapter.complete(messages)
  └─ AsyncOpenAI.chat.completions.create(...)
       └─ LLM Provider API（Gemini / Groq / NIM / …）
```

---

## 5. v0.2.0 目标架构（设计已冻结）

v0.2.0 在 v0.1.0 基础上新增三个模块，Router 重构：

```
新增模块：
├── error_classifier.py    # 纯函数，解析异常分类（5种 ErrorKind）
├── rate_limiter.py        # Redis 滑动窗口，调用前主动限速
├── quota_tracker.py       # Redis 冷却状态 + 每日用量，决定候选是否可用
└── notifications.py       # AlertSink Protocol，GatewayAlert 数据类

Router v0.2.0 新编排顺序（per 候选）：
  1. quota_tracker.is_available() → 冷却中则跳过
  2. rate_limiter.acquire() → 主动等待至窗口可用
  3. call_with_retry()（tenacity 仅对 TRANSIENT 生效）
  4. 成功 → quota_tracker.clear() + rate_limiter.record_tokens()
  5. 异常 → error_classifier.classify() → 分路处理：
       RATE_LIMIT → 跳到下一候选（不写冷却，窗口自然恢复）
       QUOTA      → put_on_cooldown(到次日 UTC 0 点)
       AUTH       → put_on_cooldown(1h) + await alert_sink(AUTH_FAILURE)
       TRANSIENT  → 已由 tenacity 重试耗尽，put_on_cooldown(30s)
       FATAL      → put_on_cooldown(60s)
  6. 全部候选耗尽 → await alert_sink(ALL_MODELS_DOWN) + raise GatewayCallError
```

完整规格见 [v0.2.0_SPEC.md](../2_specifications/v0.2.0_SPEC.md)。

---

## 6. 消费方（当前）

| 项目 | 状态 | 版本 | 集成方式 |
|---|---|---|---|
| career-master | 已接入 | v0.1.0 | `pip install git+...@v0.1.0` |
| stock-agent | 未接入 | — | 待 v0.2.0 后接入 |

Redis 状态：career-master 使用 `career_redis` 容器，stock-agent 使用 `stock-agent-redis` 容器，均为 `redis:7-alpine`，URL `redis://redis:6379/0`。v0.2.0 接入时各自的 Redis 实例直接复用，通过 `key_prefix` 隔离 key 命名空间。
