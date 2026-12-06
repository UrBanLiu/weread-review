"""CookieCloud 接入校验脚本。

用途：在你填好 .env 里的 CC_ID / CC_PASSWORD（或命令行传入）之后，
用它验证：
  1. 能否连上 CookieCloud 服务器并拉到加密数据
  2. 能否用密码解密，并从中提取 weread.qq.com 的 Cookie
  3. （可选）用这套 Cookie 真正调一次微信读书接口，确认能拉到书架

用法：
  # 用 .env 里的配置校验
  python scripts/verify_cookiecloud.py

  # 临时用命令行参数校验（不改动 .env）
  python scripts/verify_cookiecloud.py --cc-id XXX --cc-password YYY --cc-url https://你的服务器

  # 额外验证能否真正访问微信读书接口
  python scripts/verify_cookiecloud.py --test-api
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

# 让脚本能 import 到 backend/app
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)

from app.config import settings  # noqa: E402
from app.services.cookiecloud import (  # noqa: E402
    fetch_from_cookiecloud,
    is_valid_weread_cookie,
)
from app.services.weread_client import WeReadClient  # noqa: E402

# 简单的彩色输出（Windows 终端也基本支持）
RESET = "\033[0m"
GREEN = "\033[32m"
RED = "\033[31m"
YELLOW = "\033[33m"
BOLD = "\033[1m"


def ok(msg: str) -> None:
    print(f"{GREEN}✅ {msg}{RESET}")


def bad(msg: str) -> None:
    print(f"{RED}❌ {msg}{RESET}")


def warn(msg: str) -> None:
    print(f"{YELLOW}⚠️  {msg}{RESET}")


async def main() -> int:
    parser = argparse.ArgumentParser(description="CookieCloud 接入校验")
    parser.add_argument("--cc-id", help="CookieCloud 的 CC_ID（UUID）")
    parser.add_argument("--cc-password", help="CookieCloud 的密码")
    parser.add_argument("--cc-url", help="CookieCloud 服务器地址")
    parser.add_argument(
        "--test-api",
        action="store_true",
        help="额外用 Cookie 调一次微信读书接口验证有效",
    )
    args = parser.parse_args()

    # 命令行参数优先覆盖 .env
    if args.cc_id:
        settings.cc_id = args.cc_id
    if args.cc_password:
        settings.cc_password = args.cc_password
    if args.cc_url:
        settings.cc_url = args.cc_url

    print(f"{BOLD}CookieCloud 校验开始{RESET}")
    print(f"  服务器: {settings.cc_url}")
    print(f"  CC_ID:  {settings.cc_id or '(未配置)'}")
    print(f"  密码:   {'*' * len(settings.cc_password) if settings.cc_password else '(未配置)'}")
    print("-" * 50)

    # 步骤 1：配置检查
    if not (settings.cc_id and settings.cc_password):
        bad("CC_ID 或 CC_PASSWORD 为空。请先在 .env 里填写，或用 --cc-id/--cc-password 传入。")
        return 1
    ok("配置项已填写")

    # 步骤 2：拉取 + 解密
    print("→ 正在从 CookieCloud 拉取并解密……")
    result = await fetch_from_cookiecloud()
    if result is None:
        bad("拉取或解密失败。可能原因：")
        print("     • CC_ID / CC_PASSWORD 填写错误")
        print("     • CookieCloud 服务器地址不可达（检查 CC_URL）")
        print("     • 浏览器插件还没把 weread 的 Cookie 同步上去（先去微信读书网页版登录，再点插件同步）")
        return 1
    ok("成功拉取并解密 CookieCloud 数据")

    # 步骤 3：提取 weread Cookie
    cookies = result.cookies
    print(f"→ 提取到 Cookie 字段 {len(cookies)} 个")
    if not is_valid_weread_cookie(cookies):
        bad("解密成功，但没有找到有效的微信读书 Cookie（缺少 wr_vid / wr_skey）。")
        print("     • 请确认浏览器里已登录 weread.qq.com")
        print("     • 请确认 CookieCloud 插件已把 weread.qq.com 域名纳入同步范围")
        return 1
    ok("找到有效的微信读书 Cookie（含 wr_vid / wr_skey）")

    # 步骤 4：真实接口验证（可选）
    if args.test_api:
        print("→ 正在用 Cookie 调用微信读书书架接口验证……")
        try:
            client = WeReadClient(cookie_header=result.cookie_header)
            books, _progress, _web_ok = await client.get_bookshelf()
            if books:
                ok(f"微信读书接口验证通过！书架返回 {len(books)} 本书")
                for b in books[:5]:
                    print(f"     • {b.title}（{b.author}）")
                if len(books) > 5:
                    print(f"     ……其余 {len(books) - 5} 本")
            else:
                warn("接口返回了响应，但书架为空（可能账号没有书籍，或接口字段变化）")
        except Exception as exc:  # noqa: BLE001
            bad(f"调用微信读书接口失败：{exc}")
            return 1

    print("-" * 50)
    ok("全部校验通过！现在可以启动后端，Cookie 会自动每 2 小时刷新。")
    print("   启动：python -m app.main")
    print("   手动同步：POST http://localhost:8000/api/sync/trigger （在 /docs 里点）")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
