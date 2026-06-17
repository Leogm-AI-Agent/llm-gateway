# 关键设计决策记录

记录每个重要技术选型的决策时间、背景、方案对比和最终结论。供后续维护时理解"为什么这样做"。

---

## DD-001：不引入 LiteLLM，自建 Router

**决策日期**：2026-06-15  
**状态**：已执行（v0.1.0）

**背景**：需要一个支持多 provider fallback 的 LLM 路由层。LiteLLM 是业界常用选择。

**审核发现**：LiteLLM 在 2026-03-24 发生真实供应链投毒事件——恶意版本 `v1.82.7`/`v1.82.8` 在 PyPI 上线约 40 分钟后被下架，载荷为凭证窃取器（环境变量/SSH 密钥/AWS/GCP/Azure 凭证/K8s tokens/数据库密码），加密回传至非官方域名，并植入持久化 systemd 后门。根因是其 CI/CD 依赖（Trivy）被投毒后获得发布权限。

**决策**：自建 Router（约 150 行），设计思路借鉴 LiteLLM 的 `model_list` + `Router` 模式，实现完全自有可审计。依赖仅 `openai`、`pydantic`、`pydantic-settings`、`tenacity`——均为现有已审核库。

**参考**：[LiteLLM 安全公告](https://docs.litellm.ai/blog/security-update-march-2026)、[Bitsight 分析](https://www.bitsight.com/blog/litellm-versions-1-82-7-1-82-8-supply-chain-compromise)

---

## DD-002：SDK 形态，不加 HTTP 层

**决策日期**：2026-06-16  
**状态**：已确认，持续执行

**背景**：两个消费方（career-master、stock-agent）都是 Python 项目，讨论是否提供 HTTP 服务层供更多语言调用。

**对比**：

| 维度 | SDK 形态 | HTTP 服务形态 |
|---|---|---|
| 调用延迟 | 进程内，极低 | 多一跳网络 |
| 部署复杂度 | 无新增服务 | 多一个常驻容器 |
| 语言绑定 | 仅限 Python | 任何语言 |
| 故障隔离 | 无单点 | 单点风险 |
| 当前消费方 | 均为 Python | — |

**决策**：保持 SDK 形态。当前消费方均为 Python，无跨语言需求，不引入 HTTP 层的运维负担。若未来有非 Python 消费方，届时再评估。

---

## DD-003：两个对外接口（Purpose）

**决策日期**：2026-06-16  
**状态**：v0.2.0 设计

**背景**：不同调用场景对模型选择的优先级不同。

**设计**：

| Purpose | 策略 | 适用场景 |
|---|---|---|
| `quality` | 质量优先，最强模型为 primary | 需要高质量输出，可接受较高延迟 |
| `free` | 免费额度优先，按配额使用情况动态切换 | 批量处理、成本敏感场景 |

后续可按需增加新 purpose（配置驱动，不改代码）。

---

## DD-004：错误分类——三条处理路径

**决策日期**：2026-06-16  
**状态**：v0.2.0 设计

**背景**：v0.1.0 对所有错误一视同仁（统一 30s cooldown），导致限速错误和日配额耗尽的处理方式相同，不合理。

**决策**：按 HTTP 状态码 + 错误消息关键词分为 5 类 `ErrorKind`：

| ErrorKind | 识别方式 | 处理逻辑 |
|---|---|---|
| `RATE_LIMIT` | 429 + rpm/tpm 关键词 | 跳到下一候选（不写冷却），下个请求窗口自然恢复 |
| `QUOTA` | 429 + quota/daily 关键词，或 402 | 切换 + 冷却到次日 UTC 0 点 |
| `AUTH` | 401 / 403 | 冷却 1h + alert_sink 通知 |
| `TRANSIENT` | 5xx / 网络超时 | 由 tenacity 重试，耗尽后冷却 30s |
| `FATAL` | 400 等不可恢复 | 切换 + 冷却 60s |

**RATE_LIMIT 方案选择**（A: 等待重试 vs B: 跳过切换）：选 B。等待会阻塞请求，而 RateLimiter 的主动限速已覆盖大部分场景，偶发 RATE_LIMIT 跳过切换对用户体验更好。

---

## DD-005：配额状态持久化——Redis 必须，无降级

**决策日期**：2026-06-16  
**状态**：v0.2.0 设计

**背景**：v0.1.0 冷却状态存内存，进程重启即清空，多进程（backend + worker）各存各的。

**对比**：

| 方案 | 优势 | 劣势 |
|---|---|---|
| Redis 必须 | 单一代码路径，最简单，状态持久且跨进程共享 | 测试需要 fakeredis |
| Redis 可选（内存降级） | 测试/本地开发无需 Redis | 两条代码路径，静默降级风险 |

**决策**：Redis 必须。`redis_url` 为必填配置项，缺失在 `configure()` 时抛 `GatewayConfigError`。测试使用 `fakeredis`（纯内存模拟，CI 无需真实 Redis 容器）。

**背景事实**：career-master（`career_redis`）和 stock-agent（`stock-agent-redis`）均已运行 Redis 7 Alpine，零额外基础设施成本。

---

## DD-006：configure() 为 async，启动时 ping 验证

**决策日期**：2026-06-16  
**状态**：v0.2.0 设计（破坏性变更）

**背景**：Redis 必须后，需决定何时验证连通性。

**对比**：

| 方案 | 优势 | 劣势 |
|---|---|---|
| A: async configure() + 启动 ping | Fail-fast，配置错误在部署时暴露 | 破坏性 API 变更，调用方需 await |
| B: 懒连接（首次 complete() 时验证） | configure() API 不变 | 错误延迟到运行时，第一个用户请求失败 |
| C: sync configure() + 独立 async init() | 两全其美 | 多一个 API，调用方可能忘记调 init() |

**决策**：方案 A。career-master 的 FastAPI lifespan 和 arq worker startup 均为 async 上下文，改为 `await llm_gateway.configure(...)` 自然，且 fail-fast 原则更重要。

**影响范围**：仅 career-master（目前唯一消费方）。具体改动见 [CAREER_MASTER_MIGRATION.md](../4_integration/CAREER_MASTER_MIGRATION.md)。

---

## DD-007：Telegram 通知——回调注入，SDK 零 Telegram 依赖

**决策日期**：2026-06-16  
**状态**：v0.2.0 设计

**背景**：认证失败等严重告警需要通知到 Telegram。stock-agent 已有 `TelegramService.send_message()`。

**问题**：若 SDK 硬编码 Telegram 依赖，会反向依赖业务项目的实现，违反边界原则。

**决策**：SDK 定义 `AlertSink` Protocol（`async def __call__(alert: GatewayAlert) -> None`），由调用方注入：

```python
# stock-agent 侧适配（3行胶水代码）
async def my_sink(alert: GatewayAlert) -> None:
    await telegram_service.send_message(f"🚨 LLM Gateway: {alert.message}")

await llm_gateway.configure("config.yaml", alert_sink=my_sink)
```

未提供 `alert_sink` 时，只打 `logger.error` 日志，不崩溃。SDK 依赖列表不变。

---

## DD-008：token 级配额预测推迟到 v0.3.0

**决策日期**：2026-06-16  
**状态**：已确认

**背景**：讨论是否在 v0.2.0 中主动追踪 token 用量以预测何时配额耗尽（避免撞到 429 才切换）。

**决策**：v0.2.0 只做**被动响应**（撞到错误才切换 + 冷却），token 预测推迟到 v0.3.0。理由：被动响应已能覆盖大多数场景，主动预测实现复杂且依赖供应商如实返回 usage，v0.2.0 优先把核心流程做扎实。
