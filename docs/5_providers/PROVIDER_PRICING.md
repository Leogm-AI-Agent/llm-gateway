# LLM 供应商资费与选型记录

> 记录所有已接入/待接入 provider 的免费层与付费标准，并说明各 `purpose` 路由的候选排序理由。
> 资费信息会过期——每条记录标注核实日期，超过 3 个月建议重新核实再据此决策。

---

## ✅ 已修复（2026-06-17）：gemini-2.0-flash → gemini-2.5-flash

**`gemini-2.0-flash` 已于 2026-06-01 被 Google 下线**，career-master 的 `gateway_config.yaml`（`free`/`quality` 路由 primary）已替换为 `gemini-2.5-flash`，同步更新了 llm-gateway 仓库内所有示例配置（v0.2.0_SPEC.md / CAREER_MASTER_MIGRATION.md / CONSUMER_GUIDE.md）。

**⚠️ 下一个到期日已知，提前标注**：`gemini-2.5-flash` 本体计划 **2026-10-16** 下线。到期前需再次迁移，候选是 `gemini-3.5-flash`（2026-05-19 发布，目前无下线公告，可一步到位避免年内二次迁移）。已在 `gateway_config.yaml` 里加注释标注此日期，**建议 2026-09 提醒自己回来复查**（见文末"下次核实建议时间"）。

修复前的风险记录（保留，供回顾）：这类下线错误大概率被分类为 FATAL（短冷却即跳下一候选），**FATAL 不触发 alert_sink**——意味着系统在 2026-06-01～06-17 期间可能已静默降级到 fallback 模型，无人收到通知。这暴露了 alert_sink 触发范围目前只覆盖 AUTH/全部候选耗尽,FATAL 级别的"模型整体下线"没有告警通道——值得在 v0.3.0 规划里考虑是否要加。

---

## 现状总览（career-master `gateway_config.yaml`，核实日期 2026-06-17）

| model_key | Provider | 实际模型 | 免费层 | 付费价格（input/output 每百万 token） | 状态 |
|---|---|---|---|---|---|
| `gemini-flash` | Google Gemini（OpenAI-compatible endpoint） | `gemini-2.5-flash`（~~`gemini-2.0-flash`~~ 已下线替换） | RPM 15，1500 req/day，1M TPM，免信用卡 | $0.10 / $0.40 每百万 token | 🟡 已修复，但 **2026-10-16 还会下线**，需提前规划下一次迁移 |
| `groq-llama70b` | Groq | `llama-3.3-70b-versatile` | **RPM 30，但日上限仅 1000 RPD + 100K TPD**（见下方专项说明） | $0.59 / $0.79 | ✅ 可用，但日配额比 RPM 更容易先打满 |
| `nvidia-llama` | NVIDIA NIM | `meta/llama-3.3-70b-instruct` | 1000 推理 credits（可申请到 5000），~40 RPM（社区观测，非官方 SLA） | $0.10–$10（按模型差异大） | ✅ 可用，免费层是"额度制"不是"永久免费"，用尽需重新申请 |
| `nvidia-glm5.2` | NVIDIA NIM（与 nvidia-llama 同 provider/key） | `z-ai/glm-5.2`（Z.ai，753B MoE，1M 上下文） | 与 nvidia-llama 共用同一额度池；实际 RPM/额度未知（2026-07-05 仅验证调通，无实测限速数据） | 未知 | 🟡 2026-07-05 已调通并加入 `quality`/`general` 路由末位 fallback，观察中，不增加供应商级容错 |
| `agnes-flash`（待接入，见 [FREE_CHANNEL_EVALUATION.md](FREE_CHANNEL_EVALUATION.md)） | Agnes AI / Sapiens AI | `agnes-2.0-flash` | RPM 20，官方称"无限期" | 未知（免费期内不适用） | 🟡 方案已定待执行，仅作 `free` 路由末位兜底 |
| `zhipu-glm47` | 智谱AI（bigmodel.cn） | `glm-4.7-flash`（推理模型） | 永久免费，200K 上下文 | 未知（免费层） | ✅ 2026-07-06 已落地，`中文LLM` 路由 primary；偶发 429 拥堵（非配额），已有 fallback |
| `zhipu-glm4` | 智谱AI（bigmodel.cn） | `glm-4-flash`（非推理） | 永久免费 | 未知（免费层） | ✅ 2026-07-06 已落地，`中文LLM` 路由第二候选，兜底 glm-4.7-flash 拥堵 |

---

## ⚠️ Groq 隐藏限制：llm-gateway 目前只管 RPM，管不了 RPD/TPD

`RateLimiter.acquire()` 当前只做**每分钟**滑动窗口控速，配置里 `rpm_limit: 30` 只防得住"短时间内打太快"。但 Groq 免费层真正容易先撞到的是**日配额**：

- 1000 次请求/天，100K token/天
- 按官方说明：若平均每次调用 500 input + 500 output token，**100K/天实际上只够约 100 次调用**，远低于"1000 次/天"这个数字给人的错觉

llm-gateway 的 `ModelSpec.tpd_limit` 字段已经预留（v0.2.0 加的，目前只记录不强制），但 v0.2.0 还没有主动检查每日累计用量并提前切换——这是 [ROADMAP.md](../1_architecture/ROADMAP.md) v0.3.0 规划的"Token 级配额预测"要解决的事。**当前阶段**，Groq 撞到日配额会被分类成 QUOTA（冷却到次日 UTC 0 点），Router 会自动切到 `nvidia-llama`，行为上是安全的，只是会"莫名其妙"地比预期更早切换——这不是 bug，是已知限制。

---

## 各 purpose 路由排序理由

### `free`（免费额度优先）

```
primary: gemini-flash → fallbacks: [groq-llama70b, nvidia-llama, (agnes-flash 待加)]
```

- **gemini-flash 排第一**：免费层 1500 req/day 量级最大，且无显式日 token 硬顶（这点待 gemini-2.0-flash 替换后需重新核实新型号的限额）。
- **groq-llama70b 第二**：RPM 30 看起来宽松，但实际日配额（100K TPD）是三者里最紧的——排第二而不是第一，是因为一旦撞到日配额，比起放在 primary 位置导致频繁切换,放在 fallback 位置只在 gemini 不可用时才会触发,影响面更小。
- **nvidia-llama 第三**：免费层是"一次性额度"（1000~5000 credits）不是"按天/按月重置的限额",用尽后需要手动重新申请，所以排在最后——避免额度被日常流量过早消耗,留给两个限速制 provider 都失效时的兜底。
- **agnes-flash（待加）排末位**：新服务、可持续性未知，只做兜底，绝不主动承担流量。

### `quality`（质量优先）

```
primary: gemini-flash → fallbacks: [groq-llama70b, nvidia-llama]
```

当前 primary 同样是待替换的 gemini-2.0-flash。质量优先路由理论上应该指向能力更强的模型（如 Gemini Pro 系列），目前配置看起来更接近"免费 Flash 模型"而非真正的质量优先——**建议替换 gemini-2.0-flash 时同步重新评估 quality 路由是否该换成付费/更强模型**，这是本文档发现的第二个值得关注的点，但不属于本次紧急修复范围。

### `general` / `strategist`

```
general:    primary: nvidia-llama → fallback: [gemini-flash]
strategist: primary: gemini-flash → fallback: [nvidia-llama]
```

两条路由刻意用了相反的 primary/fallback 顺序，分散对单一 provider 的依赖——`general` 主要走 NVIDIA 额度，`strategist` 主要走 Gemini 配额，避免某个高频路由把单一 provider 的免费额度耗尽后连累其他路由。这个交错设计在 gemini-2.0-flash 下线后依然有效，无需改动。

---

## 资费核实记录（按核实日期排序，定期回顾）

| 日期 | 核实内容 | 来源 |
|---|---|---|
| 2026-06-17 | Gemini 免费层 RPM/RPD/TPM，2.0-flash 下线确认，3.5-flash/2.5-flash-lite 替代方案 | [ai.google.dev/gemini-api/docs/rate-limits](https://ai.google.dev/gemini-api/docs/rate-limits)、[ai.google.dev/gemini-api/docs/deprecations](https://ai.google.dev/gemini-api/docs/deprecations) |
| 2026-06-17 | Groq 免费层 RPM/RPD/TPM/TPD，付费单价 | [console.groq.com/docs/rate-limits](https://console.groq.com/docs/rate-limits)、[groq.com/pricing](https://groq.com/pricing) |
| 2026-06-17 | NVIDIA NIM 免费 credits 制、~40 RPM 社区观测值（非官方 SLA） | [developer.nvidia.com/nim](https://developer.nvidia.com/nim) |
| 2026-06-17 | Agnes AI 免费层 RPM 20，OpenAI-compatible | 见 [FREE_CHANNEL_EVALUATION.md](FREE_CHANNEL_EVALUATION.md) |
| 2026-06-26 | 智谱/硅基/百炼/火山/DeepSeek 五家免费层批量核实（GLM-4.7-Flash 永久免费拟升为 quality/free primary，治理 Gemini 下线问题） | 见 [FREE_CHANNEL_EVALUATION.md](FREE_CHANNEL_EVALUATION.md) #2~#6 |

**下次核实建议时间**：2026-09 前后（Gemini 2.5 Flash 10-16 下线前，需提前确认是否受影响）。

> **2026-06-26 待办**：若智谱 GLM-4.7-Flash 接入为 primary，可大幅降低对 Gemini 下线时间表的依赖——届时 Gemini 可降级为 fallback，2026-10-16 的下线风险敞口随之缩小。
