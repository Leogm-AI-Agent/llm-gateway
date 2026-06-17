# llm-gateway 版本路线图

---

## v0.1.0 — 基础 SDK ✅ 已发布（2026-06-15）

**目标**：建立可被消费方引用的独立 SDK，实现基础路由与 fallback。

**已实现**：
- `ModelSpec` / `PurposeRoute` / `GatewaySettings`，支持 YAML + env 加载
- `OpenAICompatibleAdapter`，覆盖所有 OpenAI 兼容 provider
- `Router`：purpose → [primary, *fallbacks]，失败 cooldown + 重试（tenacity）
- `Gateway.complete()` / `complete_with_usage()` / `complete_structured()`
- `json_utils.extract_json()`，结构化输出的 JSON 提取与 Pydantic 校验

**已知局限**（v0.2.0 解决）：
- 冷却状态仅存内存，进程重启清空，多进程不共享
- 所有错误一视同仁（限速 / 日配额耗尽 / 认证失败 同一处理路径）
- 无主动限速，依赖撞到 429 再 fallback
- 无告警通知机制

**消费方**：career-master（v0.1.0）

---

## v0.2.0 — 智能限额管理 🔨 设计已冻结，待开发

**目标**：自动识别错误类型，按类型分路处理；Redis 持久化配额状态；主动限速避免触发 429；认证失败告警通知。

**新增功能**：

### 错误分类（ErrorClassifier）
- 5 种 `ErrorKind`：RATE_LIMIT / QUOTA / AUTH / TRANSIENT / FATAL
- 按 HTTP 状态码 + 错误消息关键词分类
- 解析 `Retry-After` 响应头，供 RateLimiter 使用
- 关键词表可按 ModelSpec 覆盖（适配不同 provider 的错误格式差异）

### 主动限速（RateLimiter）
- Redis 滑动窗口，按分钟计数
- `acquire(model_key, rpm_limit) -> float`：返回需等待秒数（0 = 立即可发）
- Router 在调用 Adapter 前先调 `acquire()`，主动 sleep，避免触发限速

### 配额状态持久化（QuotaTracker）
- Redis 存储冷却到期时间戳
- QUOTA 类错误：冷却到次日 UTC 00:00
- AUTH 类错误：冷却 1 小时（可配置）
- 重启不丢失，多进程（backend + worker）共享状态

### 告警通知（AlertSink 回调）
- `AlertSink` Protocol：调用方注入自己的通知函数（Telegram / 邮件 / 日志）
- 触发条件：AUTH_FAILURE（认证失败）/ ALL_MODELS_DOWN（全部候选耗尽）
- 未注入则仅打 `logger.error`，不崩溃

### 配置扩展
- `redis_url`（必填）
- `key_prefix`（默认 `llmgw`，多项目共用 Redis 时隔离）
- `auth_cooldown_seconds` / `fatal_cooldown_seconds` / `transient_cooldown_seconds`
- ModelSpec 新增：`rpm_limit` / `tpd_limit`（可选）/ `quota_markers` / `rate_markers`

### 对外接口（Purpose）
- `quality`：质量优先（最强模型为 primary）
- `free`：免费额度优先

### 破坏性变更
- `configure()` 改为 `async def configure()`，调用方需 `await`

**版本号**：v0.2.0（breaking change，消费方需同步更新）

**消费方影响**：
- career-master：需修改 3 处（lifespan / worker startup / gateway.py），详见 [CAREER_MASTER_MIGRATION.md](../4_integration/CAREER_MASTER_MIGRATION.md)
- stock-agent：接入时直接用 v0.2.0

完整规格见 [v0.2.0_SPEC.md](../2_specifications/v0.2.0_SPEC.md)。

---

## v0.3.0 — Token 级配额预测（规划中）

**目标**：主动预测配额耗尽，在撞到 429 之前提前切换，进一步减少对用户请求的影响。

**计划功能**：
- 从 API 响应的 `usage` 字段累计每日 token 用量（存 Redis）
- ModelSpec 新增 `tpd_limit`（每日 token 上限）
- Router 在 `acquire()` 前先检查当日累计是否接近上限，接近时主动降级到下一候选
- `complete_structured` pin 到首次成功调用的模型（避免重试时跨模型响应格式不一致）

**依赖**：需要供应商在响应中如实返回 `usage.total_tokens`（大多数 OpenAI-compatible provider 支持）。

---

## v0.4.0+ — 待规划

- 成本统计与预算控制（按 purpose 设置月度 token 预算）
- 非 OpenAI-compatible provider 适配（如原生 Anthropic Messages API）
- 流式输出（streaming）支持
- 调用链追踪（trace_id 透传）
