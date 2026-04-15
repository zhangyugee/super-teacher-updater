#!/usr/bin/env python3
"""
Read, diff, and update premierTeacher.conf via config center API.
Cookie auto-refresh: when cache is missing or expired, automatically reads
cookies from Chrome via pycookiecheat and retries.

Usage:
  # Read current config (outputs JSON to stdout)
  python3 update_config.py --env prod --action read

  # Diff feishu-extracted IDs against config center (read + compare in one step)
  python3 update_config.py --env prod --action diff \
      --feishu-file /tmp/feishu_ids.json \
      --mapping "KSA Major=sa.OTHER" "trial=sa.TRIAL" \
      --output /tmp/premierTeacher_new.json

  # Update config with new content
  python3 update_config.py --env prod --action update --content '{"k2":...}'

  # Update config from a file
  python3 update_config.py --env prod --action update --content-file /tmp/new.json

  # Manually save cookie from a cURL command (fallback)
  python3 update_config.py --env prod --action save-cookie --curl "curl 'https://...' -H 'Cookie: SESSION=abc'"

Cookie cache: ~/.config-center/cookie-<env>.txt
"""
import argparse
import json
import re
import sys
from pathlib import Path

try:
    import requests
except ImportError:
    print("requests library is required: pip install requests", file=sys.stderr)
    sys.exit(1)

try:
    from pycookiecheat import chrome_cookies
    HAS_PYCOOKIECHEAT = True
except ImportError:
    HAS_PYCOOKIECHEAT = False

ENV_URLS = {
    "pre":  "https://config-admin.vipkid.com.cn",
    "prod": "https://config-admin.vipkid.com.cn",
}

CONFIG_ENV_MAP = {
    "pre":  "pre",
    "prod": "prod_ali",
}

APP_ID = 144  # international-gw
CONFIG_NAME = "premierTeacher.conf"
COOKIE_CACHE_DIR = Path.home() / ".config-center"


# ---------------------------------------------------------------------------
# Cookie management
# ---------------------------------------------------------------------------

def _cookie_path(env: str) -> Path:
    return COOKIE_CACHE_DIR / f"cookie-{env}.txt"


def load_cookie(env: str) -> str | None:
    p = _cookie_path(env)
    if p.exists():
        return p.read_text(encoding="utf-8").strip() or None
    return None


def save_cookie(env: str, cookie_str: str):
    COOKIE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _cookie_path(env).write_text(cookie_str, encoding="utf-8")


def refresh_cookie_from_chrome(env: str) -> str | None:
    """Try to read config center cookies from Chrome via pycookiecheat."""
    if not HAS_PYCOOKIECHEAT:
        return None
    try:
        url = ENV_URLS[env]
        cookies = chrome_cookies(url)
        if not cookies:
            return None
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
        save_cookie(env, cookie_str)
        print(f"已从 Chrome 自动获取并缓存 {env} 环境 cookie ({len(cookies)} 项)", file=sys.stderr)
        return cookie_str
    except Exception as e:
        print(f"从 Chrome 读取 cookie 失败: {e}", file=sys.stderr)
        return None


def extract_cookie_from_curl(curl_cmd: str) -> str | None:
    patterns = [
        r"-H\s+'[Cc]ookie:\s*([^']+)'",
        r'-H\s+"[Cc]ookie:\s*([^"]+)"',
        r"--header\s+'[Cc]ookie:\s*([^']+)'",
        r'--header\s+"[Cc]ookie:\s*([^"]+)"',
        r"-b\s+'([^']+)'",
        r'-b\s+"([^"]+)"',
    ]
    for pattern in patterns:
        m = re.search(pattern, curl_cmd)
        if m:
            return m.group(1).strip()
    return None


def make_session(env: str) -> requests.Session:
    cookie_str = load_cookie(env)
    if not cookie_str:
        print(f"未找到 {env} 环境的 cookie 缓存，尝试从 Chrome 自动获取...", file=sys.stderr)
        cookie_str = refresh_cookie_from_chrome(env)
    if not cookie_str:
        print(f"无法获取 {env} 环境的 cookie。", file=sys.stderr)
        if not HAS_PYCOOKIECHEAT:
            print("建议安装 pycookiecheat 以支持自动获取: pip install pycookiecheat", file=sys.stderr)
        print("请确保已在 Chrome 浏览器中登录配置中心。", file=sys.stderr)
        print(f"或手动保存: python3 {__file__} --env {env} --action save-cookie --curl \"<cURL>\"", file=sys.stderr)
        sys.exit(1)
    session = requests.Session()
    session.headers["Cookie"] = cookie_str
    return session


# ---------------------------------------------------------------------------
# Config API (with auto-refresh on expired cookie)
# ---------------------------------------------------------------------------

def _is_login_redirect(resp: requests.Response) -> bool:
    return resp.status_code == 302 or "login" in resp.url


def _try_refresh_session(env: str, session: requests.Session) -> bool:
    """Attempt to refresh cookie from Chrome and update the session."""
    cookie_str = refresh_cookie_from_chrome(env)
    if cookie_str:
        session.headers["Cookie"] = cookie_str
        return True
    return False


def read_config(base_url: str, config_env: str, session: requests.Session, env: str = "prod") -> dict | None:
    resp = session.get(
        f"{base_url}/config/list",
        params={"app": APP_ID, "env": config_env, "name": CONFIG_NAME},
        timeout=15,
        allow_redirects=False,
    )
    if _is_login_redirect(resp):
        print("Cookie 已过期，尝试从 Chrome 自动刷新...", file=sys.stderr)
        if _try_refresh_session(env, session):
            resp = session.get(
                f"{base_url}/config/list",
                params={"app": APP_ID, "env": config_env, "name": CONFIG_NAME},
                timeout=15,
                allow_redirects=False,
            )
            if _is_login_redirect(resp):
                print("刷新后仍然过期，请在 Chrome 中重新登录配置中心。", file=sys.stderr)
                sys.exit(2)
        else:
            print("自动刷新失败，请在 Chrome 中重新登录配置中心。", file=sys.stderr)
            sys.exit(2)

    resp.raise_for_status()
    data = resp.json()
    configs = data if isinstance(data, list) else data.get("data", [])
    for c in configs:
        if c.get("name") == CONFIG_NAME:
            return c
    return None


def update_config(base_url: str, config_obj: dict, new_content: str, session: requests.Session, env: str = "prod") -> dict:
    payload = dict(config_obj)
    payload["content"] = new_content
    resp = session.post(f"{base_url}/config/edit", json=payload, timeout=30, allow_redirects=False)
    if _is_login_redirect(resp):
        print("Cookie 已过期，尝试从 Chrome 自动刷新...", file=sys.stderr)
        if _try_refresh_session(env, session):
            resp = session.post(f"{base_url}/config/edit", json=payload, timeout=30, allow_redirects=False)
            if _is_login_redirect(resp):
                print("刷新后仍然过期，请在 Chrome 中重新登录配置中心。", file=sys.stderr)
                sys.exit(2)
        else:
            print("自动刷新失败，请在 Chrome 中重新登录配置中心。", file=sys.stderr)
            sys.exit(2)

    resp.raise_for_status()
    return resp.json()


# ---------------------------------------------------------------------------
# Diff helpers
# ---------------------------------------------------------------------------

def parse_mapping(mapping_strs: list[str]) -> dict:
    """Parse 'Name=country.TYPE' into {name: (country, type_key)}."""
    result = {}
    for m in mapping_strs:
        name, target = m.split("=", 1)
        country, type_key = target.split(".", 1)
        result[name.strip()] = (country.strip(), type_key.strip())
    return result


def compute_diff(current_ids: list[int], new_ids: list[int]) -> dict:
    cur_set, new_set = set(current_ids), set(new_ids)
    return {
        "current_count": len(cur_set),
        "new_count": len(new_set),
        "added": sorted(new_set - cur_set),
        "removed": sorted(cur_set - new_set),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    p = argparse.ArgumentParser(description="读取/对比/更新 premierTeacher.conf 或管理 cookie")
    p.add_argument("--env", required=True, choices=["pre", "prod"])
    p.add_argument("--action", required=True, choices=["read", "diff", "update", "save-cookie"])
    p.add_argument("--content", help="新的 JSON 配置内容（字符串）")
    p.add_argument("--content-file", help="从文件读取新配置内容")
    p.add_argument("--curl", help="cURL 命令字符串（用于 save-cookie）")
    p.add_argument("--feishu-file", help="飞书提取结果 JSON 文件路径（diff 用，不提供则从 stdin 读取）")
    p.add_argument("--mapping", nargs="+", help="名称到配置路径映射，格式: 'Name=country.TYPE'（diff 用）")
    p.add_argument("--output", help="输出合并后的新配置 JSON 到文件（diff 用）")
    args = p.parse_args()

    if args.action == "save-cookie":
        curl_cmd = args.curl if args.curl else sys.stdin.read()
        cookie = extract_cookie_from_curl(curl_cmd)
        if not cookie:
            print("未能从 cURL 命令中提取到 Cookie。", file=sys.stderr)
            print("请确保使用: 右键请求 → Copy as cURL (bash)", file=sys.stderr)
            sys.exit(1)
        save_cookie(args.env, cookie)
        print(json.dumps({
            "status": "ok",
            "env": args.env,
            "cookie_length": len(cookie),
            "cache_path": str(_cookie_path(args.env)),
        }, ensure_ascii=False))
        return

    base_url = ENV_URLS[args.env]
    config_env = CONFIG_ENV_MAP[args.env]
    session = make_session(args.env)

    if args.action == "read":
        cfg = read_config(base_url, config_env, session, env=args.env)
        if cfg is None:
            print(f"未找到 {CONFIG_NAME}", file=sys.stderr)
            sys.exit(1)
        content = cfg.get("content", "")
        try:
            obj = json.loads(content)
            print(json.dumps(obj, ensure_ascii=False))
        except json.JSONDecodeError:
            print(content)

    elif args.action == "diff":
        if not args.mapping:
            print("diff 操作需要 --mapping 参数", file=sys.stderr)
            sys.exit(1)

        if args.feishu_file:
            feishu_data = json.loads(Path(args.feishu_file).read_text(encoding="utf-8"))
        else:
            feishu_data = json.loads(sys.stdin.read())
        name_to_ids = {item["name"]: item["ids"] for item in feishu_data if "name" in item}
        mapping = parse_mapping(args.mapping)

        cfg = read_config(base_url, config_env, session, env=args.env)
        if cfg is None:
            print(f"未找到 {CONFIG_NAME}", file=sys.stderr)
            sys.exit(1)
        current_config = json.loads(cfg.get("content", "{}"))
        new_config = json.loads(json.dumps(current_config))

        has_changes = False
        print(f"\n=== premierTeacher.conf 变更预览 ===\n")
        for name, (country, type_key) in mapping.items():
            if name not in name_to_ids:
                print(f"⚠ 未找到名称 '{name}' 的飞书数据，跳过", file=sys.stderr)
                continue
            current_ids = current_config.get(country, {}).get(type_key, [])
            new_ids = name_to_ids[name]
            diff = compute_diff(current_ids, new_ids)
            added_count = len(diff["added"])
            removed_count = len(diff["removed"])

            print(f"{country}.{type_key}: {diff['current_count']}个 → {diff['new_count']}个"
                  f"（+{added_count} 新增, -{removed_count} 移除）")
            if diff["added"]:
                has_changes = True
                display = diff["added"][:20]
                suffix = f" ...共{added_count}个" if added_count > 20 else ""
                print(f"  新增: {display}{suffix}")
            if diff["removed"]:
                has_changes = True
                display = diff["removed"][:20]
                suffix = f" ...共{removed_count}个" if removed_count > 20 else ""
                print(f"  移除: {display}{suffix}")
            if not diff["added"] and not diff["removed"]:
                print(f"  （无变化）")

            if country not in new_config:
                new_config[country] = {}
            new_config[country][type_key] = new_ids

        unchanged = [k for k in current_config if k not in {c for c, _ in mapping.values()}]
        if unchanged:
            print(f"\n其他国家/类型（{', '.join(unchanged)}）不变。")

        if not has_changes:
            print(f"\n✓ 配置已是最新，无需更新。")
            sys.exit(0)

        if args.output:
            Path(args.output).write_text(
                json.dumps(new_config, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            print(f"\n已将合并后配置写入: {args.output}")
        print(json.dumps({"has_changes": has_changes}, ensure_ascii=False))

    elif args.action == "update":
        new_content = None
        if args.content_file:
            new_content = Path(args.content_file).read_text(encoding="utf-8").strip()
        elif args.content:
            new_content = args.content
        else:
            new_content = sys.stdin.read().strip()

        if not new_content:
            print("请提供新配置内容: --content / --content-file / stdin", file=sys.stderr)
            sys.exit(1)

        try:
            json.loads(new_content)
        except json.JSONDecodeError as e:
            print(f"配置内容不是有效 JSON: {e}", file=sys.stderr)
            sys.exit(1)

        cfg = read_config(base_url, config_env, session, env=args.env)
        if cfg is None:
            print(f"未找到 {CONFIG_NAME}", file=sys.stderr)
            sys.exit(1)

        result = update_config(base_url, cfg, new_content, session, env=args.env)
        code = result.get("code") if isinstance(result, dict) else None
        if code == 200:
            print(json.dumps({"status": "ok", "message": result.get("msg", "success")}, ensure_ascii=False))
        else:
            print(json.dumps({"status": "error", "response": result}, ensure_ascii=False), file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
