# 微信读书阅读复盘工具 · WeRead Review

把你这些年留在「微信读书」里的**划线**和**想法**，变成一份能回看自己思想脉络的阅读复盘。

一键同步数据，网页上看概览 / 书架 / 划线 / 想法，还能让 AI（DeepSeek）把某段时间的阅读提炼成**周报 / 月报 / 季报 / 年报**，并可**每周一自动发到你邮箱**。

> 纯本地优先（Local-first）：数据存在你自己的 SQLite 文件里，AI 报告按需生成并缓存，不上传任何第三方（除了你配置的 DeepSeek 与邮箱）。

---

## ✨ 功能特性

- **数据同步**：通过微信读书 Skills API Key 拉取书架、划线、想法（无需手动导出的 Cookie）。
- **概览面板**：书籍总数 / 读完 / 划线 / 想法 / 累计时长，附「每月阅读活跃度」热力图与「阅读日历」。
- **书架**：按「在读 / 已读完 / 想读」分组，进度 ≥ 96% 视为读完；可按进度 / 时长排序，体现你的内容喜好。
- **划线 & 想法（以书为中心）**：书库网格展示每本书封面与数量，支持书名 / 作者搜索，**点书即看该书全部划线与想法**。
- **AI 智能报告**：按周 / 月 / 季 / 年生成有洞察的中文阅读复盘（主题、思考亮点、思维脉络、值得重温），结果缓存复用。
- **每周邮件推送**：开启后每周一 09:00 自动把上周周报发到邮箱（标准库 SMTP，零额外依赖）。

## 🧱 技术栈

| 层 | 选型 |
|---|---|
| 后端 | FastAPI + SQLAlchemy + APScheduler + Uvicorn |
| 数据库 | SQLite（单文件，零运维） |
| 前端 | 原生 HTML / CSS / JS，零构建、零依赖 |
| AI | DeepSeek（OpenAI 兼容接口，可替换） |
| 邮件 | Python 标准库 `smtplib` |

## 📁 目录结构

```
weread-review/
├── backend/                 # FastAPI 后端
│   ├── app/
│   │   ├── api/             # 路由：books / data / analysis / sync / health
│   │   ├── models/          # SQLAlchemy 模型
│   │   ├── services/        # weread_client / sync_service / llm_service / analysis_service / email_service
│   │   ├── scheduler.py     # 自动同步 + 周报邮件定时任务
│   │   ├── config.py        # 配置（读 .env）
│   │   └── database.py      # 引擎 / 会话 / 迁移
│   ├── scripts/             # 一次性数据修复 / 回填脚本
│   ├── .env.example         # 配置样例
│   └── requirements.txt
├── frontend/                # 零构建静态前端（index.html 含全部 JS/CSS）
├── cookiecloud-server/      # 可选：CookieCloud 私有服务（第三方组件，单独克隆）
└── start-cookiecloud-server.bat
```

## 🚀 快速开始

### 1. 前置要求
- Python 3.10+
- 一个微信读书账号 + Skills API Key（见下）

### 2. 安装
```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3. 配置
复制样例并填入你的密钥：
```bash
cp backend/.env.example backend/.env
```
至少填写两项（其余可留空）：
- `weread_api_key`：登录 weread.qq.com 后访问 `https://weread.qq.com/api/skills/apikeyGet` 获取。
- `llm_api_key`：在 [platform.deepseek.com](https://platform.deepseek.com) 获取，用于 AI 报告。

### 4. 运行
```bash
cd backend
PYTHONPATH=. python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```
浏览器打开 <http://localhost:8000>。首次启动会自动从微信读书同步一次数据（也可在界面点「同步」）。

> 局域网内其他设备可用本机内网 IP 直接访问。若 `sync_on_startup=true` 且 `sync_interval_hours>0`，程序运行期间会每 2 小时自动同步。

## 🤖 AI 报告

进入「AI 分析」标签页：
1. 选择周期类型（周 / 月 / 季 / 年）与具体周期；
2. 点「生成报告」→ 调用 DeepSeek 生成中文复盘（约 20–60 秒，推理模型较慢属正常）；
3. 报告按周期缓存，之后直接读取，不重复消耗 token。

想更省成本 / 更快，把 `.env` 里的 `llm_model` 改为 `deepseek-v4-flash`。

## 📧 每周邮件推送

在 `.env` 中开启并配置 SMTP：
```ini
email_enabled=true
email_smtp_host=smtp.qq.com
email_smtp_port=465
email_smtp_user=你的邮箱@qq.com
email_smtp_password=邮箱授权码
email_to=收件邮箱
```
重启后端即可。每周一 09:00（Asia/Shanghai）会自动生成**上周**周报并发邮件。
可用 `POST /api/analysis/send-weekly-email` 手动触发一次测试。

> 注意：定时任务依赖**程序当时正在运行**。若想稳定收邮件，请将程序部署为常驻服务（见下）或放到云服务器。

## 🌐 部署

- **常驻本地 / 内网**：用 systemd / Windows 任务计划 / Docker 让它开机自启并一直运行。
- **云服务器（推荐，人人可用 + 能收周报）**：把整个仓库丢到任意能跑 Python 的 VPS 或云函数，配好 `.env`，用 `0.0.0.0:8000` 暴露（前置 Nginx + HTTPS 更安全）。
- **Docker**：`backend/` 可直接用 Python 官方镜像构建；`cookiecloud-server/` 自带 `docker-compose.yml`（仅当你要用 CookieCloud 同步方式时才需要）。

## ⚙️ 配置项一览

| 变量 | 说明 | 默认 |
|---|---|---|
| `weread_api_key` | 微信读书 Skills API Key（必填，用于同步） | 空 |
| `llm_api_key` | DeepSeek API Key（AI 报告必填） | 空 |
| `llm_model` | 模型名 | `deepseek-v4-pro` |
| `sync_interval_hours` | 自动同步间隔（小时），0 = 关闭 | `2` |
| `sync_on_startup` | 启动即同步 | `true` |
| `email_enabled` | 开启每周邮件推送 | `false` |
| `email_smtp_*` | SMTP 发信配置 | 空 |
| `weekly_report_cron` | 周报发送 cron（分 时 日 月 周） | `0 9 * * mon` |
| `host` / `port` | 监听地址 / 端口 | `0.0.0.0` / `8000` |

## ❓ 常见问题

- **数据准吗？** 网页端不提供按天阅读时长，所以"累计时长"是各书累计值，"日历"展示的是每日**阅读活跃度**（划线 + 想法条数），非真实分钟数——这是微信读书数据接口的客观限制。
- **换电脑能用吗？** 能。数据靠 `weread_api_key`（绑定账号、与机器无关）。拷贝 `backend/data/weread.db` + `backend/.env` 到新机器即可，或直接部署到云服务器任意设备访问。
- **要付费吗？** 程序免费开源。仅调用 DeepSeek 生成报告会产生少量 API 费用（缓存后只首次生成）。

## 📜 许可证与免责声明

- 许可证：**MIT**（见 [LICENSE](./LICENSE)）。
- 本项目与「微信读书」官方无隶属关系，仅调用其公开接口做个人数据复盘，请遵守其服务条款，勿用于商业或批量抓取。

## 🤝 参与贡献

欢迎 Issue / PR。本地开发：后端 `uvicorn` 热重载，前端直接改 `frontend/index.html`（无需构建）。

---

### English (brief)

A local-first tool that turns your WeRead (Tencent) highlights & thoughts into
insightful reading reviews. FastAPI + SQLite backend, zero-build vanilla-JS
frontend, DeepSeek-powered weekly/monthly/quarterly/yearly reports, and optional
Monday email delivery. MIT licensed.
