# 消费方集成指南

适用于任何希望接入 llm-gateway 的 Python 项目。

---

## 1. 安装

```bash
# requirements.txt 中添加（推荐 pin 到具体 tag）
git+https://github.com/Leogm-AI-Agent/llm-gateway.git@v0.2.0
```

---

## 2. 前提条件

- Python >= 3.11
- 运行中的 Redis 实例（必须，v0.2.0 起）
- 至少一个 LLM Provider 的 API Key

---

## 3. 配置文件

在项目目录中创建 `gateway_config.yaml`（不提交到 git，或仅提交不含 key 的模板）：

```yaml
redis_url: "redis://your-redis-host:6379/0"  # 必填
key_prefix: "llmgw-yourproject"              # 建议自定义，避免多项目冲突

default_purpose: free
structured_max_retries: 2
retry_attempts: 3
retry_wait_min_seconds: 0.5
retry_wait_max_seconds: 4.0
auth_cooldown_seconds: 3600
fatal_cooldown_seconds: 60
transient_cooldown_seconds: 30

models:
  gemini-flash:
    adapter: openai_compatible
    model: "gemini-2.0-flash"
    api_key_env: "GEMINI_API_KEY"       # 环境变量名，不是 key 值本身
    api_base_env: "GEMINI_BASE_URL"
    max_tokens: 16000
    rpm_limit: 15

  groq-llama:
    adapter: openai_compatible
    model: "llama-3.3-70b-versatile"
    api_key_env: "GROQ_API_KEY"
    api_base_env: "GROQ_BASE_URL"
    max_tokens: 8000
    rpm_limit: 30

routing:
  quality:
    primary: gemini-flash
    fallbacks: [groq-llama]
    temperature: 0.4

  free:
    primary: gemini-flash
    fallbacks: [groq-llama]
    temperature: 0.7
```

API Key 通过环境变量（或 `.env`）提供，不写进 YAML：

```bash
GEMINI_API_KEY=your_key
GEMINI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
GROQ_API_KEY=your_key
GROQ_BASE_URL=https://api.groq.com/openai/v1
```

---

## 4. 初始化（在异步启动 hook 中）

```python
import llm_gateway
from pathlib import Path

CONFIG_PATH = Path(__file__).parent / "gateway_config.yaml"

# FastAPI lifespan 示例
from contextlib import asynccontextmanager
from fastapi import FastAPI

@asynccontextmanager
async def lifespan(app: FastAPI):
    await llm_gateway.configure(CONFIG_PATH)          # 验证 Redis 连通性
    yield

app = FastAPI(lifespan=lifespan)
```

---

## 5. 接入 alert_sink（可选，推荐）

当认证失败或全部模型不可用时，SDK 会调用 alert_sink 发出告警：

```python
from llm_gateway import GatewayAlert

async def my_alert_sink(alert: GatewayAlert) -> None:
    # 接入你的通知渠道（Telegram / 邮件 / Slack 等）
    await notify(f"🚨 LLM Gateway Alert [{alert.level}]: {alert.message}")

await llm_gateway.configure(CONFIG_PATH, alert_sink=my_alert_sink)
```

未提供 alert_sink 时，仅打 `logger.error`，不崩溃。

---

## 6. 使用

```python
import llm_gateway

# 获取 Gateway（单例，按 purpose 缓存）
gw_quality = llm_gateway.get_gateway("quality")
gw_free    = llm_gateway.get_gateway("free")

# 文本调用
text = await gw_free.complete(
    system_prompt="You are a helpful assistant.",
    user_prompt="What is 2+2?",
    output_language="zh"    # 可选，追加 "Respond in zh." 到 user prompt
)

# 带用量信息
from llm_gateway import CompletionResult
result: CompletionResult = await gw_free.complete_with_usage(system_prompt, user_prompt)
result.text              # str
result.model_key         # 实际回答的模型（fallback 后可能不是 primary）
result.completion_tokens # int | None

# 结构化输出
from pydantic import BaseModel

class AnalysisResult(BaseModel):
    score: int
    reason: str

obj: AnalysisResult = await gw_quality.complete_structured(
    system_prompt="Analyze the sentiment. Return JSON: {score: 0-10, reason: str}",
    user_prompt="This product is amazing!",
    schema=AnalysisResult,
    max_retries=2          # 可选，覆盖 structured_max_retries
)
```

---

## 7. 错误处理

```python
from llm_gateway import GatewayCallError, GatewayConfigError

try:
    text = await gateway.complete(system_prompt, user_prompt)
except GatewayCallError as e:
    # 所有候选均失败，alert_sink 已被调用（如已配置）
    logger.error("LLM call failed: %s", e)
    raise

# GatewayConfigError 在 configure() 时抛出（启动期），
# 正常运行中不会遇到，无需在每次调用处捕获。
```

---

## 8. 新增模型

只需在 YAML 的 `models` 节点添加条目，`routing` 的 `fallbacks` 列表中引用，不需改代码：

```yaml
models:
  qwen-plus:
    adapter: openai_compatible
    model: "qwen-plus"
    api_key_env: "QWEN_API_KEY"
    api_base_env: "QWEN_BASE_URL"
    max_tokens: 8000
    rpm_limit: 60

routing:
  free:
    primary: gemini-flash
    fallbacks: [groq-llama, qwen-plus]   # 加到 fallbacks 即可
```

---

## 9. 非 OpenAI-compatible Provider

若需接入不支持 OpenAI 协议的 provider（如原生 Anthropic Messages API）：

```python
# 在你的项目中实现 ChatAdapter Protocol
from llm_gateway.adapters import ADAPTERS, ChatAdapter

class AnthropicNativeAdapter:
    async def complete(
        self, messages: list[dict[str, str]], *, temperature: float, top_p: float
    ) -> tuple[str, int | None]:
        # 调用 Anthropic Messages API
        ...

# 注册（在 configure() 之前）
ADAPTERS["anthropic_native"] = AnthropicNativeAdapter

# YAML 中引用
# models:
#   claude-sonnet:
#     adapter: anthropic_native
#     model: "claude-sonnet-4-6"
#     api_key_env: "ANTHROPIC_API_KEY"
```
