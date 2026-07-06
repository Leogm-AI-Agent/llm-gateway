# 免费/低成本渠道评估记录

> 用途：每次有新的免费 token 渠道线索（推广文章、社区分享等），按本文档的流程评估，记录决策依据，避免以后重新走一遍核实流程。
> 所有渠道默认先怀疑后信任——参考 [llm-gateway 安全原则](../3_guidelines/DEV_STANDARD.md) 第 6 节。

---

## 评估流程模板

新渠道线索进来，依次走这四步：

1. **核实真实性**——域名、官方组织/GitHub、独立第三方来源交叉验证。只信线索本身的文章不可靠。
2. **风险评估**——重点检查三类高危行为：
   - 是否要求把 Claude Code 自身的请求路由改到第三方 endpoint（= 全部会话内容经第三方转发）
   - 是否要求安装第三方"Skill"/插件（= 任意代码执行的供应链风险）
   - 免费力度是否经济上不合理（旗舰模型、无限期、零门槛——警惕变现/数据收集/资源转售）
3. **接入方式判断**——是否适合进 llm-gateway 的 `ModelSpec` 候选链（无状态单轮即可），还是需要独立模块甚至独立项目（有状态/沙箱类能力，参考 [ROADMAP.md 范围外决策](../1_architecture/ROADMAP.md)）。
4. **任务拆分**——明确哪些步骤必须用户本人操作（服务器密钥、第三方平台注册），哪些可由 Claude 直接执行（改 YAML、写文档）。

---

## 渠道记录

### #1 — Agnes AI（评估日期：2026-06-17）

**线索来源**：网络推广文章，宣称三款全模态模型（文本/图片/视频）无限期免费开放。

**核实结果**：真实存在，非空气项目。域名 `agnes-ai.com` / `platform.agnes-ai.com` / `apihub.agnes-ai.com`、GitHub 组织 `AgnesAI-Labs/Agnes-AI` 均可独立验证，多个第三方（X 账号、模型聚合站 ZenMux）交叉确认。官方免费层：RPM 20，OpenAI-compatible 接口。

**风险评估**：
| 风险点 | 结论 |
|---|---|
| 重路由 Claude Code 流量 | 文章建议这么做 → **拒绝**，所有会话内容不经第三方网关 |
| 安装第三方 Skill | 文章建议装个人账号发布的 Skill（如 `Yacey/agnes-ai-generation-skill`）→ **拒绝**，供应链投毒风险，与此前拒绝 LiteLLM 的理由一致 |
| 经济可持续性 | 免费旗舰级全模态、单周 4 万亿 token 量级 → 不正常，大概率是亏本换增长/数据收集，**不可长期依赖**，只能定位成兜底候选 |

**接入方式判断**：无状态单轮文本调用，适合作为标准 `ModelSpec` 候选，走 llm-gateway 现有 `OpenAICompatibleAdapter`。

**决策**：仅作为 career-master `free` 路由链**最末位**的 fallback 候选，不接 Claude Code，不装第三方 Skill。

**任务拆分**：

| 谁做 | 做什么 |
|---|---|
| 你 | 登 `platform.agnes-ai.com/settings/apiKeys` 创建 Key；登 career-master 服务器，在 `.env.production` 新增 `AGNES_API_KEY` / `AGNES_BASE_URL` 两行（该文件不在本地仓库，只能你本人操作） |
| 我（Claude） | 改 `gateway_config.yaml` 新增 `agnes-flash` 模型条目，追加到 `free.fallbacks` 末位（不动 `quality`/`general`/`strategist`） |
| 你 | `docker compose -f docker-compose.career.yml build && up -d`，确认日志无 `GatewayConfigError` |
| 双方 | 部署后观察日志，确认 `agnes-flash` 只在前三候选都失败时才被调用；持续观察 429 错误是否被正确分类（Agnes 是新服务，默认 `quota_markers`/`rate_markers` 关键词未必准，先用默认值跑，错了再覆盖） |

**具体配置 diff**（待执行，等你确认密钥已配好）：

```yaml
models:
  agnes-flash:
    adapter: openai_compatible
    model: "agnes-2.0-flash"
    api_key_env: "AGNES_API_KEY"
    api_base_env: "AGNES_BASE_URL"
    max_tokens: 8000
    rpm_limit: 20

routing:
  free:
    primary: gemini-flash
    fallbacks: [groq-llama70b, nvidia-llama, agnes-flash]   # 新增 agnes-flash 在末位
    temperature: 0.7
```

**状态**：方案已定，**待执行**——等你提供的下一批渠道一起分析完后再批量落地，避免来回部署。

**回滚**：把 `agnes-flash` 从 `free.fallbacks` 移除，删掉模型条目，重新 build。不影响其他 provider。

---

### #2~#6 — 国内五大厂商免费层批量评估（评估日期：2026-06-26）

**线索来源**：用户提供的推广盘点文章，对智谱AI / 硅基流动 / 阿里云百炼 / 火山引擎 / DeepSeek 五家做了免费额度排序。

**核实结果**：五家均为一线大厂第一方平台，免费层真实存在（官方文档 + 多个第三方交叉确认）。文章方向属实，个别数字有出入，逐条核对如下：

| # | 平台 | 文章宣称 | 核实结论（2026-06-26） | 偏差 |
|---|---|---|---|---|
| #2 | 智谱AI（bigmodel.cn） | 新用户 2000万 token 永久；GLM-4-Flash / GLM-4.7-Flash 全免费 | ✅ 新用户 20M token 属实；**GLM-4-Flash 永久免费、GLM-4.7-Flash（30B/3B-active，200K 上下文，128K 输出，SWE-bench 强）免费**属实 | 文章把"20M 试用额度"和"Flash 模型永久免费"混为一谈，实为两件事，但结论成立 |
| #3 | 硅基流动（siliconflow.cn） | 新用户 2000万 token；≤9B 模型永久免费 | ✅ 两点均属实，Qwen2.5-7B 等十余个 ≤9B 模型永久免费，国内低延迟 | 无 |
| #4 | 阿里云百炼（Model Studio） | 每模型 100万 token，3 个月 | ✅ 完全属实，按模型独立计 100万 token，有效期 3 个月；覆盖通义/DeepSeek/Kimi/MiniMax/GLM | 无 |
| #5 | 火山引擎方舟（豆包） | 每天 200万 token 按天重置；安心体验每模型一次性 50万 | 🟡 大方向属实但归类有误：个人开发者豆包模型 **50万/天**（按天，非一次性）；另有协作奖励计划 **200万/天** 按天重置 | "50万一次性"实为"50万/天"；"200万/天"来自单独的奖励计划 |
| #6 | DeepSeek（platform.deepseek.com） | 新用户 100万 token，30 天；V4 输入 0.27元/百万 | 🟡 免费额度被**低估**：实际赠 **500万 token**（无需信用卡）；V4 Pro 已永久降价 75%，V4 Flash ≈ $0.14/$0.28 每百万 token | 免费额度 5M 而非 1M；30 天有效期未在官方明确确认 |

**风险评估**（五家共性，按我们的高危三项逐条过）：
| 风险点 | 结论 |
|---|---|
| 重路由 Claude Code 流量 | 不涉及，五家都是标准 API 调用，**不接 Claude Code** |
| 安装第三方 Skill | 不涉及，均为 OpenAI-compatible 原生 API，**无需任何第三方插件** |
| 经济可持续性 | 第一方大厂（智谱/硅基/阿里/字节/DeepSeek），免费层是常态化获客策略而非亏本换增长，**可持续性远高于 Agnes AI**，可作为正式候选而非仅兜底 |

**接入方式判断**：全部为无状态单轮文本调用 + OpenAI-compatible 接口，直接走现有 `OpenAICompatibleAdapter`，作为标准 `ModelSpec` 候选。

**决策（建议，待用户确认密钥后落地）**：
- **智谱 GLM-4.7-Flash** → 升级为 `quality`/`free` 路由 **primary 候选**。理由：永久免费 + 200K 上下文 + 强编码能力，直接解决 Gemini 反复下线的治理痛点（[[provider-status]]：gemini 2.0 已下线、2.5 计划 2026-10-16 再下线）。
- **硅基流动（≤9B 永久免费）** → `free` 路由 fallback，国内低延迟备份。
- **火山引擎（200万/天按天重置）** → 定时/自动化任务路由的候选（按天重置最适合 cron 类负载）。
- **阿里云百炼（3 个月过期）** → **不进生产路由**，仅作选型评测用（过期即失效，不适合长期 primary）。
- **DeepSeek** → 免费额度小，主看付费单价；暂不进免费路由，列为付费档备选。

**任务拆分**：
| 谁做 | 做什么 |
|---|---|
| 你 | 注册 zhipuai.cn / siliconflow.cn / volcengine.com，创建 API Key；在 career-master 服务器 `.env.production` 新增对应 `*_API_KEY` / `*_BASE_URL`（该文件不在本地仓库） |
| 我（Claude） | 改 `gateway_config.yaml` 新增模型条目并调整 `quality`/`free` 候选链；同步更新本仓库示例配置 |
| 你 | `docker compose ... build && up -d`，确认无 `GatewayConfigError` |
| 双方 | 部署后观察：确认 GLM-4.7-Flash 作为 primary 稳定，429/配额错误被正确分类（新 provider 的 `quota_markers`/`rate_markers` 先用默认值，错了再覆盖） |

**OpenAI-compatible base_url 参考**（待接入时核对官方文档）：
- 智谱：`https://open.bigmodel.cn/api/paas/v4`，model `glm-4.7-flash` / `glm-4-flash`
- 硅基流动：`https://api.siliconflow.cn/v1`，model `Qwen/Qwen2.5-7B-Instruct` 等
- 火山引擎：`https://ark.cn-beijing.volces.com/api/v3`，model 用方舟 endpoint id

**验证结果与落地（2026-07-06）**：用户提供 `ZHIPU_API_KEY`，实测两个模型：
- `glm-4-flash`：稳定 200，无思考过程
- `glm-4.7-flash`（推理模型）：能调通，但（a）测试中出现过一次 429 `"该模型当前访问量过大"`（拥堵，非配额问题）；（b）`max_tokens` 偏小时会把预算耗在 `reasoning_content` 上，最终 `content` 返回空字符串、`finish_reason=length` —— 发现这是 llm-gateway 本身的一个 bug（空字符串被当作成功调用），已在 **v0.2.1** 修复：新增 `EmptyCompletionError` + `ModelSpec.reasoning` 字段 + `ErrorClassifier` 中文关键词（详见 [ROADMAP.md](../1_architecture/ROADMAP.md) v0.2.1）。

**最终方案（与原计划不同）**：没有直接用 glm-4.7-flash 替换 Gemini 做 `quality`/`free` primary，而是新建一条独立路由 **`中文LLM`**：
```yaml
中文LLM:
  primary: zhipu-glm47
  fallbacks: [zhipu-glm4, gemini-flash, groq-llama70b, nvidia-llama]
```
`zhipu-glm4`（非推理、无思考开销）紧跟在 `zhipu-glm47` 后面兜底，避免 4.7 偶尔拥堵时直接跳到 Gemini/Groq 消耗其他 provider 的额度。已在 career-master 实际 `gateway_config.yaml` 落地（不只是示例文档）。

**状态**：评估完成，**已落地**（career-master 本地仓库 + llm-gateway v0.2.1）。硅基流动 / 火山引擎仍待你注册密钥。

---

### #7 — NVIDIA Build 上线 Z.ai GLM-5.2（评估日期：2026-07-05）

**线索来源**：用户提供的推广文章，NVIDIA Build 页面 [build.nvidia.com/z-ai/glm-5.2](https://build.nvidia.com/z-ai/glm-5.2) 显示 Free Endpoint 可用。

**核实结果**：build.nvidia.com 是 NVIDIA 官方一方平台（非野生推广号），可信度高。模型 `z-ai/glm-5.2`：Z.ai 出品，753B MoE（GLM + DSA + IndexShare sparse attention），1M 上下文，默认最大输出 16,384（页面参数上限 32,768），支持 tool calling / streaming / structured output / reasoning traces。定位面向 Agent 工作流、代码、长程推理。

**风险评估**：
| 风险点 | 结论 |
|---|---|
| 重路由 Claude Code 流量 | 不涉及，标准 API 调用 |
| 安装第三方 Skill | 不涉及 |
| 经济可持续性 | NVIDIA Build 免费层历来是"额度制"（现有 `nvidia-llama` 条目同款：1000~5000 credits，用尽需重新申请），非永久免费。753B 旗舰模型大概率比 70B 模型更快耗尽额度，需留意实际 RPM/额度（文章未给出具体数字，需要实测确认） |

**接入方式判断——本次评估的关键发现**：GLM-5.2 走的 endpoint 与 base_url 是 `https://integrate.api.nvidia.com/v1`，与 [v0.2.0_SPEC.md](../2_specifications/v0.2.0_SPEC.md) 已有的 `nvidia-llama` 条目（`NVIDIA_API_KEY`/`NVIDIA_BASE_URL`）完全相同——**不是新 provider，只是同一个 NVIDIA NIM provider 下新增一个 model_key**。理论上复用现有密钥即可，无需注册新账号，但需先验证现有 Key 对该模型是否有访问权限（部分 NVIDIA Build 模型需单独申请开通，未必与 llama-3.3 共享同一权限池）。

**决策**：用户选择先验证密钥连通性，暂不改动 `gateway_config.yaml`。**待办**：用户用现有 `NVIDIA_API_KEY` 实测 `z-ai/glm-5.2` 能否调通、实际 RPM/额度上限，确认后再决定加入哪条路由（1M 上下文 + agent/代码定位，适合长上下文场景，但当前路由体系里 `quality`/`free`/`general`/`strategist` 均未区分"长上下文"用途，需要届时再判断放哪条）。

**任务拆分（待验证后执行）**：
| 谁做 | 做什么 |
|---|---|
| 你 | 登 build.nvidia.com/z-ai/glm-5.2，用现有 NVIDIA_API_KEY 跑一次官方示例代码，确认能调通及实际限速表现 |
| 我 | 你确认后，在 `gateway_config.yaml` 新增 `nvidia-glm5.2` model_key（复用 `NVIDIA_API_KEY`/`NVIDIA_BASE_URL`），加入到确定的路由 fallback，并同步更新本仓库示例配置 |

**验证结果（2026-07-05）**：用户提供 `NVIDIA_API_KEY` 实测，Claude 直接调用 `https://integrate.api.nvidia.com/v1/chat/completions` + `model: z-ai/glm-5.2`，**调通成功**，返回正常响应。响应头未暴露 rate-limit 相关字段，实际 RPM/额度上限仍未知，需要后续实际流量观察或分批小流量测试。

**落地结果（2026-07-05）**：用户决定加入 `quality` 和 `general` 两条路由，放在 `nvidia-llama` 之后当 fallback。已更新本仓库示例配置：
- [v0.2.0_SPEC.md](../2_specifications/v0.2.0_SPEC.md) 新增 `nvidia-glm5.2` 模型，加入 `quality.fallbacks` 末位
- [CAREER_MASTER_MIGRATION.md](../4_integration/CAREER_MASTER_MIGRATION.md) 新增 `nvidia-glm5.2` 模型（复用 `LLM_API_KEY`/`LLM_BASE_URL`），加入 `quality.fallbacks`（nvidia-llama 之后）和 `general.fallbacks`（末位）
- [PROVIDER_PRICING.md](PROVIDER_PRICING.md) 现状总览表新增一行

**待你执行**：career-master 实际的 `gateway_config.yaml`（不在本机可访问路径）需要手动同步以上 diff，然后 `docker compose build && up -d` 重新部署，观察日志确认无 `GatewayConfigError`，并留意 `nvidia-glm5.2` 被触发时是否有 429/QUOTA 报错（新模型的 quota_markers/rate_markers 先用默认值，错了再覆盖）。

**状态**：评估完成，密钥验证已通过，示例配置已落地，**career-master 实际部署待你执行**。

---

### #8 — （占位，等待你提供下一批渠道线索）

---

## 已拒绝的渠道/做法（避免以后重新提议）

| 做法 | 拒绝理由 | 关联记录 |
|---|---|---|
| 把 Claude Code 自身请求路由改到第三方 AI 网关 | 全部会话内容（代码、上下文）经未知第三方转发，无 SLA/留存策略保障 | 渠道 #1 评估 |
| 安装个人账号发布的第三方 Skill | 供应链投毒风险，与 LiteLLM 供应链攻击同类威胁模型 | 渠道 #1 评估 |
| 把有状态 agent 能力（如 Gemini Interactions API）并入 llm-gateway | 与网关无状态 fallback 架构假设冲突 | [ROADMAP.md](../1_architecture/ROADMAP.md) 范围外决策章节 |
