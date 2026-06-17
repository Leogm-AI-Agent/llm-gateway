# llm-gateway 文档索引

llm-gateway 是一个 provider-agnostic 的 LLM 调用 SDK，封装了模型路由、自动降级、限速控制和配额管理。任何 Python 项目均可通过 `pip install` 引入，通过 YAML 配置驱动，业务代码只与"用途（purpose）"打交道，无需关心背后具体用了哪个模型。

---

## 文档目录

### 1_architecture — 架构与设计决策
| 文件 | 内容 |
|---|---|
| [ARCHITECTURE.md](1_architecture/ARCHITECTURE.md) | 模块结构、数据流、各层职责 |
| [DESIGN_DECISIONS.md](1_architecture/DESIGN_DECISIONS.md) | 关键技术选型的决策依据（为什么这样做） |
| [ROADMAP.md](1_architecture/ROADMAP.md) | 各版本目标与完成状态 |

### 2_specifications — 版本规格
| 文件 | 内容 |
|---|---|
| [v0.1.0_SPEC.md](2_specifications/v0.1.0_SPEC.md) | v0.1.0 实现规格（已发布） |
| [v0.2.0_SPEC.md](2_specifications/v0.2.0_SPEC.md) | v0.2.0 完整设计规格（待开发） |

### 3_guidelines — 开发规范
| 文件 | 内容 |
|---|---|
| [DEV_STANDARD.md](3_guidelines/DEV_STANDARD.md) | 编码标准、测试要求、安全规则、贡献流程 |
| [AI_COLLABORATION.md](3_guidelines/AI_COLLABORATION.md) | AI 协作协议：会话开始检查、设计规格锚定、知识保留 |
| [RELEASE_GUIDE.md](3_guidelines/RELEASE_GUIDE.md) | 版本发布流程，消费方升级步骤 |

### 4_integration — 消费方集成
| 文件 | 内容 |
|---|---|
| [CONSUMER_GUIDE.md](4_integration/CONSUMER_GUIDE.md) | 通用集成指南（任何 Python 项目） |
| [CAREER_MASTER_MIGRATION.md](4_integration/CAREER_MASTER_MIGRATION.md) | career-master 升级到 v0.2.0 的具体改动清单 |

---

## 快速导航

- **首次了解这个项目** → [ARCHITECTURE.md](1_architecture/ARCHITECTURE.md)
- **了解某个决策为何如此设计** → [DESIGN_DECISIONS.md](1_architecture/DESIGN_DECISIONS.md)
- **开始 v0.2.0 开发（编码规范）** → [DEV_STANDARD.md](3_guidelines/DEV_STANDARD.md)
- **AI 辅助开发（会话协议）** → [AI_COLLABORATION.md](3_guidelines/AI_COLLABORATION.md)
- **开发 v0.2.0 功能（设计规格）** → [v0.2.0_SPEC.md](2_specifications/v0.2.0_SPEC.md)
- **发布新版本** → [RELEASE_GUIDE.md](3_guidelines/RELEASE_GUIDE.md)
- **将 career-master 升级到 v0.2.0** → [CAREER_MASTER_MIGRATION.md](4_integration/CAREER_MASTER_MIGRATION.md)
- **如何使用 SDK（面向外部调用方）** → 根目录 [README.md](../README.md)
