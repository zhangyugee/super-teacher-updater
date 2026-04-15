#!/usr/bin/env python3
"""
Extract numeric IDs from column A of a Feishu (Lark) spreadsheet.

Uses Playwright + pycookiecheat to:
1. Auto-read Chrome cookies (user must be logged into Feishu in Chrome)
2. Open the spreadsheet in a headless browser
3. Select all + copy → read from clipboard
4. Parse IDs from column A

Usage:
    python3 extract_ids.py --url "https://xxx.feishu.cn/wiki/xxx?sheet=yyy"
    python3 extract_ids.py --urls "url1" "url2" --names "Name1" "Name2"

Dependencies: pip3 install playwright pycookiecheat
              python3 -m playwright install chromium
"""

import argparse
import asyncio
import json
import re
import sys
from urllib.parse import urlparse, parse_qs

try:
    from pycookiecheat import chrome_cookies
except ImportError:
    print("ERROR: pip3 install pycookiecheat", file=sys.stderr)
    sys.exit(1)

try:
    from playwright.async_api import async_playwright
except ImportError:
    print("ERROR: pip3 install playwright && python3 -m playwright install chromium", file=sys.stderr)
    sys.exit(1)


def parse_feishu_url(url: str) -> tuple:
    """Extract base_url and sheet_id from feishu URL."""
    parsed = urlparse(url)
    base_url = f"{parsed.scheme}://{parsed.hostname}"
    sheet_id = parse_qs(parsed.query).get("sheet", [None])[0]
    return base_url, sheet_id


def extract_ids_from_clipboard(text: str) -> list[int]:
    """Extract numeric IDs (5+ digits) from column A of tab-separated data."""
    ids = []
    for line in text.strip().split("\n"):
        if not line.strip():
            continue
        cols = line.split("\t")
        val = cols[0].strip()
        if re.match(r"^\d{5,}$", val):
            ids.append(int(val))
    return ids


async def extract_from_sheet(url: str, cookies_dict: dict) -> dict:
    """Open a feishu sheet in headless browser, select all, copy, parse IDs."""
    base_url, sheet_id = parse_feishu_url(url)
    if not sheet_id:
        return {"sheet_id": None, "error": "URL missing ?sheet= parameter", "ids": [], "count": 0}

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            permissions=["clipboard-read", "clipboard-write"],
            viewport={"width": 1280, "height": 800},
        )

        cookie_list = [
            {"name": k, "value": v, "domain": urlparse(base_url).hostname, "path": "/"}
            for k, v in cookies_dict.items()
        ]
        await context.add_cookies(cookie_list)

        page = await context.new_page()
        print(f"  Loading {url} ...", file=sys.stderr)
        await page.goto(url, wait_until="networkidle", timeout=30000)
        await page.wait_for_timeout(3000)

        title = await page.title()
        if "登录" in title or "login" in title.lower():
            await browser.close()
            return {"sheet_id": sheet_id, "error": "login_required", "ids": [], "count": 0}

        await page.keyboard.press("Meta+a")
        await page.wait_for_timeout(500)
        await page.keyboard.press("Meta+c")
        await page.wait_for_timeout(500)

        try:
            clipboard = await page.evaluate("navigator.clipboard.readText()")
        except Exception as e:
            await browser.close()
            return {"sheet_id": sheet_id, "error": f"clipboard: {e}", "ids": [], "count": 0}

        await browser.close()

    if not clipboard or not clipboard.strip():
        return {"sheet_id": sheet_id, "error": "empty_clipboard", "ids": [], "count": 0}

    ids = extract_ids_from_clipboard(clipboard)
    return {"sheet_id": sheet_id, "count": len(ids), "ids": ids}


async def main_async(args):
    urls = args.urls if args.urls else [args.url]
    names = args.names if args.names else [None] * len(urls)

    if len(names) < len(urls):
        names.extend([None] * (len(urls) - len(names)))

    first_url = urls[0]
    base_url, _ = parse_feishu_url(first_url)
    print(f"Reading Chrome cookies for {base_url} ...", file=sys.stderr)
    cookies_dict = chrome_cookies(base_url)
    if not cookies_dict:
        print("ERROR: No cookies found. Please log into Feishu in Chrome first.", file=sys.stderr)
        sys.exit(1)
    print(f"  Got {len(cookies_dict)} cookies", file=sys.stderr)

    results = []
    for i, url in enumerate(urls):
        name = names[i] if i < len(names) else None
        result = await extract_from_sheet(url, cookies_dict)
        if name:
            result["name"] = name
        results.append(result)

    print(json.dumps(results, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description="Extract IDs from Feishu spreadsheet column A")
    parser.add_argument("--url", help="Single Feishu wiki URL with ?sheet= parameter")
    parser.add_argument("--urls", nargs="+", help="Multiple Feishu URLs")
    parser.add_argument("--names", nargs="+", help="Names corresponding to each URL")
    args = parser.parse_args()

    if not args.url and not args.urls:
        parser.print_help()
        sys.exit(1)

    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
