# 版本发布与消费方更新指南

---

## 发布流程（llm-gateway 侧）

```bash
# 1. 确认测试全绿
pytest tests/ -v

# 2. 更新 pyproject.toml 中的版本号
#    version = "0.2.0"

# 3. 提交版本号变更
git add pyproject.toml
git commit -m "feat: release v0.2.0"

# 4. 打 tag 并推送
git tag v0.2.0
git push origin master
git push origin v0.2.0
```

---

## 消费方更新流程

消费方通过 `requirements.txt` 中的 git tag 引用 SDK：

```
git+https://github.com/Leogm-AI-Agent/llm-gateway.git@v0.2.0
```

升级步骤：

```bash
# 在消费方项目目录中

# 1. 修改 requirements.txt，将 tag 更新为新版本
# 2. 重新构建镜像
docker compose build

# 3. 验证
docker compose up -d
docker compose logs backend  # 确认无 GatewayConfigError
```

---

## 各版本消费方升级要点

### v0.1.0 → v0.2.0（Breaking Change）

**必须做的改动**：

1. `requirements.txt`：`@v0.1.0` → `@v0.2.0`
2. `configure()` 改为 async：所有 `llm_gateway.configure(...)` 需改为 `await llm_gateway.configure(...)`
3. `gateway_config.yaml`：新增 `redis_url` 字段（必填）

**可选但推荐**：

4. 在启动 hook 中调用 configure()，不再使用懒初始化模式
5. 注入 `alert_sink` 以接收认证失败告警
6. 为各 ModelSpec 配置 `rpm_limit`

具体改动清单见各消费方的 integration 文档：
- career-master：[CAREER_MASTER_MIGRATION.md](../4_integration/CAREER_MASTER_MIGRATION.md)
- stock-agent：接入时直接按 v0.2.0 规格配置，无需迁移

---

## Redis Key 命名空间

多个消费方可以共用同一个 Redis 实例，通过 `key_prefix` 隔离：

```yaml
# career-master 的 gateway_config.yaml
key_prefix: "llmgw-career"

# stock-agent 的 gateway_config.yaml
key_prefix: "llmgw-stock"
```

若两个项目分别使用各自的 Redis 容器（career_redis / stock-agent-redis），则默认 `key_prefix: "llmgw"` 即可，不会冲突。

---

## Hotfix 流程

若发现严重 bug 需要紧急修复：

```bash
# 直接在 master 修复
git commit -m "fix: ..."

# 打 patch tag
git tag v0.2.1
git push origin master v0.2.1

# 消费方将 requirements.txt 中的 tag 更新为 v0.2.1
# 重新 docker compose build && up
```
