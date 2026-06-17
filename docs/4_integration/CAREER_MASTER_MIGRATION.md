# career-master 升级到 v0.2.0 迁移指南

**适用版本**：career-master 当前使用 llm-gateway v0.1.0 → 升级到 v0.2.0  
**迁移类型**：Breaking Change，需同步修改 3 处代码 + 1 份配置文件

---

## 改动清单

### 1. `backend/requirements.txt`

```diff
- git+https://github.com/Leogm-AI-Agent/llm-gateway.git@v0.1.0
+ git+https://github.com/Leogm-AI-Agent/llm-gateway.git@v0.2.0
```

---

### 2. `backend/app/infra/llm/gateway.py` — 重构，移除懒初始化

**当前代码（v0.1.0 模式）**：

```python
# 懒初始化模式：第一次调用 get_gateway() 时才 configure
_configured = False

def get_gateway(purpose: str | None = None) -> llm_gateway.Gateway:
    global _configured
    if not _configured:
        for key in ("LLM_API_KEY", "LLM_BASE_URL", "GEMINI_API_KEY", "GEMINI_BASE_URL"):
            value = getattr(settings, key, "")
            if value:
                os.environ.setdefault(key, value)
        llm_gateway.configure(_CONFIG_PATH)   # 同步
        _configured = True
    return llm_gateway.get_gateway(purpose)
```

**改为**：

```python
# v0.2.0：configure() 改为 async，在 lifespan / worker startup 中调用
# 此处只保留 env 注入逻辑和薄包装

import os
from pathlib import Path
import llm_gateway
from app.core.config import settings

_CONFIG_PATH = Path(__file__).resolve().parent / "gateway_config.yaml"


def inject_env_vars() -> None:
    """将 pydantic-settings 读取的 LLM 密钥注入 os.environ（llm_gateway 在调用时读取）。"""
    for key in ("LLM_API_KEY", "LLM_BASE_URL", "GEMINI_API_KEY", "GEMINI_BASE_URL",
                "GROQ_API_KEY", "GROQ_BASE_URL", "NVIDIA_API_KEY", "NVIDIA_BASE_URL"):
        value = getattr(settings, key, "") or ""
        if value:
            os.environ.setdefault(key, value)


def get_gateway(purpose: str | None = None) -> llm_gateway.Gateway:
    """获取 Gateway 实例（单例，按 purpose 缓存）。configure() 必须已在 lifespan 中调用。"""
    return llm_gateway.get_gateway(purpose)
```

---

### 3. `backend/app/main.py` — 在 lifespan 中 await configure()

在 `async def lifespan(app: FastAPI)` 的 `yield` 之前添加：

```python
from app.infra.llm.gateway import _CONFIG_PATH, inject_env_vars
import llm_gateway

@asynccontextmanager
async def lifespan(app: FastAPI):
    await create_db_and_tables()
    await cleanup_stale_tasks()
    await seed_culture_tags()
    await seed_system_config()
    await seed_industries()
    await seed_channels()
    await seed_coverage_log()

    try:
        from app.services.pricing_service import get_pricing_service
        await get_pricing_service().seed_from_env_if_empty()
    except Exception as exc:
        logger.warning("Pricing plan seed skipped: %s", exc)

    # ── llm-gateway v0.2.0 初始化 ─────────────────────────────────────────
    inject_env_vars()
    await llm_gateway.configure(
        _CONFIG_PATH,
        alert_sink=None,   # TODO: 接入 Telegram 后替换为 telegram_sink
    )
    logger.info("llm-gateway configured and Redis connection verified.")
    # ──────────────────────────────────────────────────────────────────────

    asyncio.create_task(_resync_vector_stores())
    logger.info("Career Master API ready.")
    yield
    logger.info("Career Master API shutting down.")
```

---

### 4. `backend/app/worker.py` — 在 arq startup 中 await configure()

arq worker 是独立进程，需要自己初始化 llm-gateway：

```python
from app.infra.llm.gateway import _CONFIG_PATH, inject_env_vars
import llm_gateway

async def startup(ctx: dict[str, Any]) -> None:
    logger.info("Worker started")

    # ── llm-gateway v0.2.0 初始化 ─────────────────────────────────────────
    inject_env_vars()
    await llm_gateway.configure(_CONFIG_PATH)
    logger.info("llm-gateway configured in worker.")
    # ──────────────────────────────────────────────────────────────────────
```

---

### 5. `backend/app/infra/llm/gateway_config.yaml` — 新增必填字段

在现有 YAML 中补充：

```yaml
# 新增（v0.2.0 必填）
redis_url: "redis://redis:6379/0"   # career_redis 容器，与现有 REDIS_URL 一致
key_prefix: "llmgw"

# 新增冷却时长配置
auth_cooldown_seconds: 3600
fatal_cooldown_seconds: 60
transient_cooldown_seconds: 30

models:
  # 现有模型保留，新增 rpm_limit（可选，不填=不主动限速）
  nvidia-llama:
    adapter: openai_compatible
    model: "meta/llama-3.3-70b-instruct"
    api_key_env: "LLM_API_KEY"
    api_base_env: "LLM_BASE_URL"
    max_tokens: 6000
    # rpm_limit: 无公开数据，暂不填

  gemini-flash:
    adapter: openai_compatible
    model: "gemini-2.0-flash"
    api_key_env: "GEMINI_API_KEY"
    api_base_env: "GEMINI_BASE_URL"
    max_tokens: 16000
    rpm_limit: 15   # 免费层：15 RPM

  # 新增其他免费模型（可按需添加）
  groq-llama70b:
    adapter: openai_compatible
    model: "llama-3.3-70b-versatile"
    api_key_env: "GROQ_API_KEY"
    api_base_env: "GROQ_BASE_URL"
    max_tokens: 8000
    rpm_limit: 30

routing:
  # 新增（v0.2.0 新接口）
  quality:
    primary: gemini-flash         # 等 gemini-2.5-pro 配置好后换
    fallbacks: [groq-llama70b, nvidia-llama]
    temperature: 0.4

  free:
    primary: gemini-flash
    fallbacks: [groq-llama70b, nvidia-llama]
    temperature: 0.7

  # 保留现有路由（现有业务代码不需要改）
  general:
    primary: nvidia-llama
    fallbacks: [gemini-flash]
    temperature: 0.5
    top_p: 1.0

  strategist:
    primary: gemini-flash
    fallbacks: [nvidia-llama]
    temperature: 0.4
    top_p: 1.0
```

---

## 迁移后验证

```bash
# 重新构建
docker compose -f docker-compose.career.yml build

# 启动，观察日志
docker compose -f docker-compose.career.yml up

# 确认以下日志出现（表示初始化成功）
# "llm-gateway configured and Redis connection verified."
# "Career Master API ready."

# 确认不出现
# GatewayConfigError（配置错误）
# Redis unreachable（Redis 连接失败）
```

---

## Rollback

若升级后出现问题，将 `requirements.txt` 改回 `@v0.1.0`，恢复 `gateway.py`、`main.py`、`worker.py` 的原版内容，重新 `docker compose build`。`gateway_config.yaml` 的新字段在 v0.1.0 中会被忽略，无需回滚配置文件。

---

## 关于 alert_sink（Telegram 告警）

career-master 目前没有 `TelegramService`。v0.2.0 迁移时 `alert_sink=None` 即可（只打日志）。

若未来 career-master 接入 Telegram，替换方式：

```python
# 定义适配函数
async def telegram_sink(alert: GatewayAlert) -> None:
    await telegram_service.send_message(f"🚨 LLM Gateway: {alert.message}")

# 在 lifespan 中替换 None
await llm_gateway.configure(_CONFIG_PATH, alert_sink=telegram_sink)
```
