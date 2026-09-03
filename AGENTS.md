# AGENTS.md — Scaffold 项目约定与运维 Runbook

企业级 Sanic 微服务脚手架（源自 FSYX 抽离）：Nacos 服务发现 + Gateway 反向代理 +
Taskiq 异步任务（RabbitMQ）+ PostgreSQL + Redis + JWT/API-Key 认证 + 限流 +
structlog 链路追踪 + 统一北京时间 + Alembic 单迁移链。前端两端（webapp C 端 /
admin B 端）统一 Ant Design Vue 4.x。**不带业务功能，clone 后改名即可开新项目。**

## 项目结构速览

- `backend/`：`config/`（Box 配置单例 + profiles 配置档）、`core/`（database/cache/db_types）、
  `general/nacos_client.py`（HTTP 自愈注册）、`security/`（认证+限流中间件）、
  `apps/{gateway, common, async_task, demo_app}`、`tests/`
- `frontend/`：`webapp/`（5174）、`admin/`（5173）、`dev.sh`
- `docker/`：`docker-compose.prod.yml`（生产编排）、`.env.template`（secrets 模板）、
  `nginx/nginx.conf.template`（SPA 托管）、Jenkins 三件套
- `monitoring/`：Loki + Promtail + Grafana 日志栈（可选，含概览 dashboard provisioning）
- 根部：`docker-compose.yml`（dev 中间件）、`Jenkinsfile`

> 前端两端 `src/api/client.ts`、`stores/auth.ts`、`utils/` 为跨端镜像文件，改动必须
> 同步另一端（文件头有标注）；tsconfig 的 vue-tsc 产物已重定向到 `node_modules/.tmp`，
> 勿让编译产物回流源码目录。

## 启动顺序（AI 协作者必读）

1. **中间件**：根部 `docker compose up -d`，等 4 个容器 healthy
   （PG **5433** / Redis 6379 / RabbitMQ 5672 / Nacos 8849）
   - **Nacos v2.5.2 空数据卷首次启动后必须初始化 admin 用户**（v2.4.x 自动创建
     nacos/nacos，v2.5+ 不再默认创建；跳过则注册/发现一直 403）：
     `curl -X POST http://localhost:8849/nacos/v1/auth/users/admin -d "password=nacos"`；
     `down -v` 重置卷后需重新执行。
2. **迁移**：`cd backend && .venv/bin/alembic -c apps/common/alembic.ini upgrade head`
3. **后端三件**（容易漏后两件）：
   `./services.sh start`（gateway 8080 + demo_app 8084）
   `./start_worker.sh start`（**不启动则异步任务投递后无人消费，静默积压**）
   `./start_scheduler.sh start`（**不启动则定时任务静默失效**）
4. **前端**：`cd frontend && ./dev.sh start`（admin 5173 + webapp 5174）

> 新增任务模块三处同步：`tasks/__init__.py` import + `start_worker.sh` 的
> `BROKER_TASKS`/`ALL_BROKERS` + `start_scheduler.sh` 的 `SCHEDULER_TASKS`，
> 漏掉 scheduler 清单则 `@broker.task(schedule=...)` 不注册、定时器静默失效。

## 状态 / 停止 / 日志

```bash
cd backend
./services.sh status            # gateway / demo_app
./start_worker.sh status        # 三个 worker（pgrep 锚定 .venv/bin/taskiq）
./start_scheduler.sh status
tail -f logs/gateway.log        # structlog JSON，带 request_id
tail -f logs/tasks.log          # 异步任务执行
```

## 服务发现自愈验证（核心链路）

`./services.sh stop demo_app` → 等 ~15s（Nacos 心跳超时）→ `GET /api/demo/*` 返 502
→ `./services.sh start demo_app` → `ensure_registered` 自愈重注册 → 恢复 200。

## 配置约定

- **profiles 配置档**（`config/config.py:_resolve_profiles`）：`profiles.active` 指向生效档，
  任意配置块加 `use_profile: true` 继承该档（调用点字段优先覆盖）；解析在 env 展开
  **之后**执行；有标记无 profiles 段、或 active 无效 → **启动期直接 ValueError**。
  示例见 `dev_config.yaml` 头部注释。
- **.env 加载顺序**：`backend/.env` → `config/.env.{mode}`（不覆盖已设 env，命令行优先）。
- **生产注册 IP**：`pro_config.yaml` 的 `nacos_registration.ip` 读
  `${PRO_NACOS_REGISTRATION_IP:127.0.0.1}`，容器编排下由 prod compose 注入服务容器名。
- **限流**（yaml 顶层 `rate_limit:` 段，gateway/demo_app 均已挂载）：`per_endpoint_limits`
  按路径精确/前缀匹配，`@rate_limit` 装饰器优先于 yaml；Redis 不可用 fail-open。
  新服务挂载：`RateLimiter.from_config(app, getattr(Config, "rate_limit", None))`。
- **CORS 来源**：`gateway.cors_origins` / `demo_app.cors_origins`（pro 走
  `${PRO_CORS_ORIGINS}` 逗号串），缺省保守回退本地 dev 前端，**不回退 `*`**。
- **密钥 fail-fast**：`security.jwt.secret` 为空/占位时 `common/auth/token.py` 直接
  RuntimeError，绝不静默用弱密钥签名（DEV_JWT_SECRET / PRO_JWT_SECRET 必须设置）。
- **任务崩溃对账**：`async_task.persistence.stale_running_minutes`（默认 30）——worker
  启动时把超时无更新的 running 记录标记 failed；有超过该时长的常驻长任务须调大。
- **任务投递带链路标签**：`task.kicker().with_labels(**task_labels()).kiq(...)`（
  `config/tracing.py:task_labels`），worker 日志与触发请求共享 request_id。

## Docker 生产部署

```bash
docker build -t scaffold-backend:latest -f backend/Dockerfile backend
cp docker/.env.template docker/.env    # 填入生产 secrets（.gitignore 已排除）
docker compose -f docker/docker-compose.prod.yml --profile migrate run --rm migrate
docker compose -f docker/docker-compose.prod.yml up -d
```

要点：x-env/x-app 锚点复用；PG 仅绑 127.0.0.1；`stop_grace_period: 30s` 与 worker
优雅关闭超时（15+6≈21s）端到端联动，调大 `WAIT_TASKS_TIMEOUT` 须同步调大 grace。

## 可观测性（可选栈）

```bash
cd monitoring && cp .env.example .env && docker compose up -d
# Grafana http://127.0.0.1:3000；「Scaffold 概览」dashboard 已自动 provisioning
```

Promtail 采集 `backend/logs/*.log`（默认相对 monitoring/ 的 `../backend/logs`，经
`LOG_DIR` 参数化；采集位点持久化到卷），按 structlog JSON 解析 level/logger 为
label。端口全部绑 127.0.0.1，日志栈独立于主链路，不起也不影响服务。

## CI/CD（Jenkins）

```bash
./docker/jenkins-setup.sh all           # build + start，Web UI http://localhost:8088
```

启用前必改两处：Jenkinsfile 头部 `REPO_ROOT`（仓库宿主绝对路径）+ Jenkins Job 指向
`<REPO_ROOT>/Jenkinsfile`。流水线骨架：Test → Build Backend → 并行 Build Frontend →
（可选 rsync 前端）→ Migrate → Deploy → Health Check，四参数可跳过任一阶段。
**门禁为硬门禁**：测试失败阻塞构建（venv 缺失现场重建；pytest.ini 默认排除
integration/e2e，集成测试显式 `pytest -m integration`）；前端 `npm run build` 含
vue-tsc 类型检查；健康检查重试 3 次失败即失败。

## 已知陷阱（踩坑记录，勿重蹈）

1. **uvloop × httpx 流式读 × SSE 写同进程交织**：uvloop 0.21/0.22 下同一事件循环
   里「httpx 流式客户端读 + Sanic SSE 写」会间歇性整流丢失，上下文升级 SIGSEGV，
   上游无修复（uvloop issue #706）。触发场景：同进程做 LLM 流式代理。规避：此类
   服务 `USE_UVLOOP = False`。脚手架当前组合（gateway 用 aiohttp 转发）不受影响。
2. **前端时间展示**：后端 ISO 串已带 `+08:00` 偏移，**勿再追加 `Z`**（会产生
   Invalid Date → 渲染 NaN）；统一用 `utils/datetime.ts` 的 `formatDateTime`。
3. **dev PG 端口 5433**：避开同机生产栈占用的 `127.0.0.1:5432`；改端口须同步
   `dev_config.yaml` 的 `${DEV_DB_PORT:...}` 默认值与 compose 映射。
4. **Nacos 抢跑**：宿主机重启后 Docker restart 策略不评估 depends_on 健康条件，
   app 可能抢在 Nacos 前启动 → entrypoint 软等待 + 进程内 `ensure_registered`
   兜底，两层都不可删。
5. **`.gitignore` 裸 `.env.production` 误伤前端**：匹配任意层级，前端占位网关配置
   曾被误排除（fresh clone 生产构建拿到空 `VITE_GATEWAY_URL` 且构建不报错）；
   忽略根部环境文件必须用 `/.env.production` 根锚定。
6. **`vite.config.js` 遮蔽 `.ts`**：Vite 解析 `.js` 在前，编译产物不慎入库会让源码
   修改不生效；两端 tsconfig 已重定向产物到 `node_modules/.tmp`，勿回退。
7. **同机栈端口偏移**：本机 dev 中间件实际经根部 `.env` 用 5434/6380/5673/8850
   （`backend/config/.env.dev` 对齐），README 中的 5433 等默认值仅在无覆盖时生效。

## 新增微服务

照 README「新增一个微服务」六步；改动落地后同步本文件与 README 对应章节。
