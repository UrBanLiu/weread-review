# 微信读书阅读复盘工具 — Backend

> 接入微信读书，抓取阅读记录（划线 / 想法 / 阅读统计），本地存储，为后续的
> 日历可视化与智能复盘报告提供数据底座。

本目录是 **Phase 1（数据采集 MVP）** 的实现：自动定时从微信读书同步数据到本地 SQLite。

---

## 功能概览（Phase 1）

- ✅ CookieCloud 自动拉取微信读书 Cookie（免去手动复制）
- ✅ 微信读书 API 客户端（书架 / 划线 / 想法 / 章节）
- ✅ 增量同步（只写入新数据，可反复运行）
- ✅ 定时任务（默认每 2 小时自动同步一次）
- ✅ 同步状态查询 & 手动触发 API
- ✅ 书籍列表查询 API

后续阶段（尚未实现）：日历热力图、划线/想法浏览器、LLM 每日思路整理、周/月/季/年报告。

---

## 技术栈

| 层 | 选型 |
|----|------|
| Web 框架 | FastAPI |
| HTTP 客户端 | httpx（异步） |
| ORM | SQLAlchemy 2.0 |
| 数据库 | SQLite（零配置，本地优先） |
| 定时任务 | APScheduler |
| 加解密 | pycryptodome（CookieCloud 解密） |
| LLM | openai SDK（Phase 3 使用） |

---

## 快速开始

### 1. 环境要求

- Python 3.11+
- 一个微信读书账号（网页版能正常登录）

### 2. 安装依赖

```bash
cd backend
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 3. 配置环境变量

复制示例文件并按需填写：

```bash
cp .env.example .env
```

最关键的配置是 **CookieCloud**（推荐）或 **WEREAD_COOKIE**（备选）。

### 4. 获取微信读书数据访问凭据

#### 方式 A：CookieCloud（推荐，自动刷新）

1. 在 Chrome / Edge 商店安装 [CookieCloud](https://github.com/easychen/CookieCloud) 插件
2. 打开 [微信读书网页版](https://weread.qq.com) 并登录
3. 在 CookieCloud 插件中：
   - 服务器地址：可用默认 `https://cc.chenge.ink`（或自建服务器）
   - 点击「自动生成密码」
   - 同步域名关键词填 `weread`
   - （可选）开启保活，填入 `https://weread.qq.com`
4. 点击「保存」→「手动同步」
5. 复制插件的 **服务器地址 / 用户 UUID / 加密密码** 三项，填入 `.env` 的
   `CC_URL` / `CC_ID` / `CC_PASSWORD`

> 私密提示：公共 CookieCloud 服务器由社区维护，数据经过你的密码加密，
> 但更稳妥的做法是自建 CookieCloud 服务器（Docker 一行命令）。

#### 方式 B：手动 Cookie（备选，会过期）

1. 打开 [微信读书网页版](https://weread.qq.com) 并登录
2. 按 F12 打开开发者工具 → Network → 刷新页面
3. 找到任意 `weread.qq.com` 的请求 → Headers → 复制 `Cookie` 完整值
4. 粘贴到 `.env` 的 `WEREAD_COOKIE`（注意 CookieCloud 方式优先）

### 5. 启动服务

```bash
python -m app.main
# 或
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

启动后：

- API 文档：http://localhost:8000/docs
- 健康检查：http://localhost:8000/health
- 同步状态：http://localhost:8000/api/sync/status
- 手动触发同步：`POST http://localhost:8000/api/sync/trigger`（或文档里点 Try it out）

首次启动会自动执行一次全量同步（需已配置好 Cookie）。

---

## API 端点

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/health` | 健康检查 |
| GET | `/api/sync/status` | 最近一次同步状态、自动同步开关 |
| POST | `/api/sync/trigger` | 手动触发一次同步（后台运行） |
| GET | `/api/books?skip=0&limit=50&keyword=` | 书架书籍列表（支持关键词搜索） |

---

## 项目结构

```
backend/
├── app/
│   ├── main.py              # FastAPI 入口 + 生命周期（初始化DB、启动调度器）
│   ├── config.py            # 配置（从 .env 读取）
│   ├── database.py          # SQLAlchemy 引擎 + 会话 + Base
│   ├── models/              # ORM 模型
│   │   ├── book.py          # 书籍
│   │   ├── highlight.py     # 划线
│   │   ├── thought.py       # 想法/书评
│   │   ├── reading_log.py   # 每日阅读记录
│   │   ├── daily_digest.py  # 每日思路整理（Phase 3）
│   │   ├── report.py        # 周期报告（Phase 3）
│   │   ├── topic.py         # 主题聚类（Phase 3）
│   │   └── sync_log.py      # 同步日志
│   ├── services/
│   │   ├── cookiecloud.py   # CookieCloud 拉取 & 解密
│   │   ├── weread_client.py # 微信读书 API 客户端
│   │   └── sync_service.py  # 增量同步编排
│   ├── api/
│   │   ├── health.py        # 健康检查
│   │   ├── sync.py          # 同步控制
│   │   ├── books.py         # 书籍查询
│   │   └── router.py        # 路由聚合
│   └── scheduler.py         # APScheduler 定时任务
├── data/                    # SQLite 数据文件（自动生成）
├── requirements.txt
├── .env.example
└── .env                     # 自行创建（不入库）
```

---

## 数据库表

- `books`：书籍元数据
- `highlights`：划线（按 `bookmark_id` 去重）
- `thoughts`：想法 / 书评（按 `review_id` 去重）
- `reading_log`：每日阅读活动（由划线/想法时间派生，作为日历数据源）
- `daily_digests` / `reports` / `topics` / `topic_items`：为 Phase 3 预留
- `sync_logs`：每次同步的运行记录

---

## 注意事项与风险提示

⚠️ 微信读书的 Web 接口属于**非官方接口**，可能随时变更或被限制：

1. **不要高频请求**——同步默认间隔 2 小时，单本书之间也有 0.4s 延迟
2. Cookie 可能失效——CookieCloud 能自动刷新，但如失效请重新在
   微信读书网页版登录并手动同步一次
3. 关注社区项目更新：[mcp-server-weread](https://github.com/ChenyqThu/mcp-server-weread)、
   [wereadmaster](https://github.com/RHZHZ/wereadmaster)
4. 本工具仅用于管理**你自己账号**的阅读数据，不涉及他人数据或付费内容绕过

---

## 下一步（Phase 2+）

- Phase 2：React 前端 — 阅读日历热力图、划线/想法浏览器、统计面板
- Phase 3：LLM 智能分析 — 每日思路整理、主题聚类、周期报告
- Phase 4：完善部署 — 报告导出、Docker 一键部署、数据备份

详见根目录 `implementation-plan.html`。
