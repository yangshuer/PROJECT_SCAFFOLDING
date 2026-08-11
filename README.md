# Scaffold — 企业级 Sanic 微服务脚手架

从生产级 Sanic 微服务项目抽象的**干净、可独立运行、不带业务功能**的微服务脚手架：
Nacos 服务发现 + Gateway 反向代理 + Taskiq 异步任务（RabbitMQ）+ PostgreSQL +
Redis + JWT/API-Key 认证 + 滑动窗口限流 + structlog 链路追踪 + 统一北京时间时区 +
Alembic 单迁移链。前端两端（C 端 webapp + B 端 admin）统一 Ant Design Vue 4.x。

clone 后改名即可开新项目。

---

## 目录

- [快速开始](#快速开始)
- [全链路验证（端到端）](#全链路验证端到端)
- [架构概览](#架构概览)
- [项目结构](#项目结构)
- [新增一个微服务](#新增一个微服务)
- [自定义项目名（改名）](#自定义项目名改名)
- [常用命令](#常用命令)
- [设计规范](#设计规范)

---

## 快速开始

### 前置

- Docker + Docker Compose（起开发中间件）
- Python 3.12（后端；脚本会建 `.venv`）
- Node.js ≥ 18（前端）

### 1. 起开发中间件（PostgreSQL + Redis + RabbitMQ + Nacos）

```bash
cd scaffold
docker compose up -d
docker compose ps          # 等 4 个服务都 healthy（Nacos 慢启动约 20–30s）
```

- Nacos 控制台：http://localhost:8849/nacos （`nacos` / `nacos`）
- RabbitMQ 控制台：http://localhost:15672 （`admin` / `admin123`）

### 2. 后端环境 + 数据库迁移

```bash
cd backend
bash scripts/setup_venv.sh                 # 用 requirements.txt 干净建 .venv
cp config/.env.template config/.env.dev     # 首次：复制模板并填入密钥（或直接用 .env.dev 的开发默认值）
.venv/bin/alembic -c apps/common/alembic.ini upgrade head
```

迁移成功后，PG 里应有 `users` / `refresh_tokens` / `todos` / `task_records` / `apps_common_alembic_version` 五张表。

验证：

```bash
docker exec -it scaffold-postgres psql -U scaffold -d scaffold_dev -c '\dt'
```

### 3. 起后端服务

```bash
cd backend
./services.sh start           # gateway(8080) + demo_app(8084)
./start_worker.sh start       # Taskiq worker: broker / email_broker / report_broker
./start_scheduler.sh start    # Taskiq scheduler（定时任务）
./services.sh status
```

健康检查：

```bash
curl http://localhost:8080/health    # gateway → {"status":"ok","upstream":{"demo-service":"ok"}}
curl http://localhost:8084/health    # demo_app → {"status":"ok"}
```

Nacos 控制台「服务管理 → 服务列表」应见 `gateway-service` + `demo-service` 两个实例。

### 4. 起前端

```bash
cd frontend
./dev.sh start          # admin(5173) + webapp(5174)
```

浏览器打开：

- C 端：http://localhost:5174 （Ant Design 登录页，默认主色）
- B 端：http://localhost:5173 （侧栏布局）

---

## 全链路验证（端到端）

依次验证四件套「认证 + 单表 CRUD + 缓存 + 异步任务」+「服务发现自愈」。

### ① 注册 → 登录 → 拿 token

在 webapp 登录页切到「注册」：填邮箱/密码/昵称 → 注册并登录（自动签发 JWT）。
或用 curl：

```bash
curl -X POST http://localhost:8080/api/demo/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"demo@example.com","password":"p@ssw0rd!","nickname":"Demo"}'

TOKEN=$(curl -s -X POST http://localhost:8080/api/demo/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"demo@example.com","password":"p@ssw0rd!"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
```

### ② Todo CRUD（验 AuthMiddleware + cached_api）

```bash
# 新建（POST 不缓存）
curl -X POST http://localhost:8080/api/demo/todos \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"title":"读设计规范"}'

# 列表（GET 套了 cached_api，响应头 X-Cache: MISS → 再请求变 HIT）
curl -i http://localhost:8080/api/demo/todos -H "Authorization: Bearer $TOKEN"
```

### ③ 异步任务投递（验 Taskiq + TaskPersistenceMiddleware）

```bash
curl -X POST http://localhost:8080/api/demo/tasks/seed \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"to":"demo@example.com","subject":"测试","body":"hi"}'
```

- `tail backend/logs/tasks.log` 见 email 任务执行
- PG `task_records` 表见一条记录（pre_execute 写入 running，post_execute 更新 completed）

### ④ 服务发现自愈（最有价值的验证）

```bash
./services.sh stop demo_app                 # 停掉 demo_app
# 等 ~15s（Nacos 心跳超时）→ gateway /api/demo/* 返 502
curl -i http://localhost:8080/api/demo/todos -H "Authorization: Bearer $TOKEN"

./services.sh start demo_app                # 重启
# ensure_registered 自愈重注册 → 恢复 200
curl -i http://localhost:8080/api/demo/todos -H "Authorization: Bearer $TOKEN"
```

### ⑤ 回归点

- structlog 日志带 `request_id`（见 `gateway.log` / `demo_app.log`，由 `setup_request_tracing` 注入）
- 401 自动刷新不重复发起（前端 `stores/auth.ts` 的 `refreshPromise` 单例）
- `./services.sh stop` 后 Nacos 实例自动注销（`deregister`）

---

## 架构概览

```
                     ┌─────────────────────────────────────────┐
   浏览器/小程序 ──►  │ Gateway (8080)  Nacos 发现 + 负载均衡 +   │
                     │ SSE/字节透传 + request_id 追踪           │
                     └───────────────┬─────────────────────────┘
                                     │ 按 /api/demo 前缀路由
                                     ▼
                     ┌─────────────────────────────────────────┐
                     │ demo_app (8084)  示例业务：认证+CRUD+    │
                     │ 异步任务投递  (AuthMiddleware + Redis)   │
                     └───────┬───────────────────┬─────────────┘
                             │                   │ .kiq() 投递
                    PostgreSQL│           RabbitMQ│
                             │                   ▼
                     ┌───────────────┐   ┌───────────────────┐
                     │ Redis 缓存/   │   │ Taskiq Workers     │
                     │ 信号量/限流   │   │ (broker/email/report)│
                     └───────────────┘   │ + Scheduler        │
                                         │ → task_records 落库│
                                         └───────────────────┘
```

**核心保留能力**：

| 能力 | 实现 | 价值 |
|---|---|---|
| Nacos 自愈注册 | `general/nacos_client.py` `ensure_registered` | 重启后不 502，无限退避重注册 |
| Gateway 反向代理 | `apps/gateway/` + `service_client.py` | Nacos 发现 + 负载均衡 + 失败重试 + SSE/WS 透传 |
| Taskiq 多队列 | `apps/async_task/` broker/email/report | 业务隔离 + `TaskPersistenceMiddleware` 落库审计 |
| 数据层 | `core/database.py` + Alembic 单链 | 共享 engine + aware 北京时间统一 |
| 认证/限流 | `security/` + `apps/common/auth/` | JWT + API-Key 双层 + 滑动窗口限流 |
| 链路追踪 | `config/tracing.py` + structlog | request_id 贯穿 HTTP/任务 |

---

## 项目结构

```
scaffold/
├── README.md                 # 本文件
├── docker-compose.yml        # 开发中间件一键起栈
├── docs/DESIGN.md            # 设计规范（色彩/字体/间距/圆角/a11y）
├── backend/
│   ├── services.sh           # gateway + demo_app 启停
│   ├── start_worker.sh       # Taskiq worker 启停
│   ├── start_scheduler.sh    # Taskiq scheduler 启停
│   ├── requirements.txt      # 裁剪后的企业级依赖（无 LLM/支付/爬虫）
│   ├── Dockerfile            # 单镜像多入口（$SVC 分发）
│   ├── docker/entrypoint.sh
│   ├── config/               # config.py (Box 单例) + dev/pro yaml + .env.*
│   ├── core/                 # database / db_types / cache(redis+cached_api)
│   ├── general/              # nacos_client (HTTP, 自愈注册)
│   ├── security/             # AuthMiddleware + RateLimiter
│   ├── apps/
│   │   ├── gateway/          # 反向代理（删业务路由，留 /api/demo 示例）
│   │   ├── common/           # auth/token/password/crypto + schemas + time + email + alembic
│   │   ├── async_task/       # broker(3队列) + scheduler + tasks(email/report/scheduled)
│   │   └── demo_app/         # 唯一业务示例（照此新增微服务）
│   └── tests/                # 测试骨架 + demo 示例测试（内存 SQLite）
└── frontend/
    ├── dev.sh                # admin + webapp 启停
    ├── admin/                # B 端（Ant Design Vue，侧栏布局）
    └── webapp/               # C 端（Ant Design Vue，ConfigProvider 注入默认主色）
```

---

## 新增一个微服务

照 `demo_app` 的结构复制一份。以新增 `order_app`（服务名 `order-service`，端口 8085）为例：

1. **建目录与代码**：复制 `apps/demo_app/` → `apps/order_app/`，改 `Sanic("ScaffoldOrderApp")`、
   改 `service_name`、改蓝图前缀（如 `/api/order`）。
2. **yaml 配置**：在 `config/dev_config.yaml` + `pro_config.yaml` 增 `order_app` 段（server port +
   nacos_registration.service_name）。
3. **Gateway 路由**：yaml 的 `gateway.proxy.routes` 加 `"/api/order": "order-service"`；
   并在 `apps/gateway/server_runner.py` 追加一条 `@app.route("/api/order/<path:path>")`。
4. **services.sh**：`SERVICES` 数组加一行 `"order_app|apps/order_app/server_runner.py|order_app.log"`。
5. **（若有异步任务）** 在 `apps/async_task/tasks/` 增模块，并在 `tasks/__init__.py` import +
   `start_worker.sh` / `start_scheduler.sh` 的任务清单里加路径，否则定时任务静默失效。
6. **重启**：`./services.sh restart gateway && ./services.sh start order_app`。

---

## 自定义项目名（改名）

脚手架默认 Python 包前缀为 `backend.`（出现在所有 import、taskiq CLI 路径、alembic env、
Docker WORKDIR）。改为你的项目名（如 `myapp.`）：

```bash
# 1. 全量替换包前缀 backend. → myapp.
grep -rl 'backend\.' backend/ | xargs sed -i 's/backend\./myapp./g'
grep -rl 'backend\.' backend/services.sh backend/start_worker.sh backend/start_scheduler.sh \
  backend/docker/entrypoint.sh | xargs sed -i 's/backend\./myapp./g'

# 2. 重命名顶层目录
mv backend myapp

# 3. 收尾三处
#    - services.sh: BACKEND_DIR 指向 myapp（动态定位，无需改）
#    - Dockerfile: WORKDIR /app/backend → /app/myapp
#    - docker/entrypoint.sh: cd /app/backend → /app/myapp  +  alembic.ini 路径
sed -i 's|/app/backend|/app/myapp|g' myapp/Dockerfile myapp/docker/entrypoint.sh
sed -i 's|apps/common/alembic.ini|apps/common/alembic.ini|' myapp/docker/entrypoint.sh  # 路径不变

# 4. 前端：改 package.json name、index.html title、两端的 localStorage key 前缀
```

改完跑一遍 [全链路验证](#全链路验证端到端) 确认。

> 不改名也能直接用（前缀 `backend.` 不影响功能）。改名是「品牌洁癖」可选步骤。

---

## 常用命令

### 后端

```bash
cd backend
./services.sh {start|stop|restart|status} [gateway|demo_app]
./start_worker.sh {start|stop|restart|status} [broker|email_broker|report_broker]
./start_scheduler.sh {start|stop|restart|status}

# 测试（无需起中间件，DB 测试用内存 SQLite）
.venv/bin/pytest                          # 全量
.venv/bin/pytest -m unit                  # 仅单元测试

# 迁移
.venv/bin/alembic -c apps/common/alembic.ini upgrade head
.venv/bin/alembic -c apps/common/alembic.ini revision --autogenerate -m "xxx"
```

### 前端

```bash
cd frontend
./dev.sh {start|stop|restart|status|logs} [admin|webapp]

# 生产构建
cd admin && npm run build    # → dist/
cd webapp && npm run build   # → dist/
```

### Docker 生产部署

```bash
# 构建后端镜像（单镜像多入口，$SVC 选择服务）
docker build -t scaffold-backend:latest -f backend/Dockerfile backend

# 运行示例
docker run -e SVC=gateway -e SERVER_START_MODE=pro --env-file backend/config/.env.prod scaffold-backend:latest

# 容器内迁移
docker run --rm -e SVC=migrate -e SERVER_START_MODE=pro --env-file backend/config/.env.prod scaffold-backend:latest
```

---

## 设计规范

见 [docs/DESIGN.md](docs/DESIGN.md)：色彩 / 字体 / 间距 / 圆角 / 交互 / 响应式 / 无障碍 token，
统一 Ant Design Vue 4.x + 默认主色（`#1677FF`，经 `ConfigProvider` 注入）。
