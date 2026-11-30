#!/usr/bin/env python3
"""
One-shot runner for GitHub Actions.
Reads the secrets NTFY_TOPIC and WATCHLIST from environment variables,
checks every item once, then exits. GitHub re-runs it every ~5 minutes.
Requires mercari_watch.py in the same folder.

Regular items (/item/...) are read with a plain download (fast).
Mercari Shops items (/shops/product/...) load their price with JavaScript,
so they are opened in a headless browser (Playwright).
"""

import json
import os
import re
import time

import mercari_watch as mw

mw.NTFY_TOPIC = os.environ["NTFY_TOPIC"]
watchlist = json.loads(os.environ["WATCHLIST"])
state = mw.load_json(mw.STATE_FILE, {})

shop_entries = [e for e in watchlist if "/shops/product/" in e["url"]]
normal_entries = [e for e in watchlist if "/shops/product/" not in e["url"]]


def check_shop(page, entry):
    url, target = entry["url"].strip(), entry["target"]
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_selector("text=¥", timeout=25000)
        time.sleep(1)
        text = page.inner_text("body")
        title = page.title()
    except Exception as ex:
        print(f"[warn] could not load shop page {url}: {str(ex)[:200]}")
        return

    m = re.search(r"¥\s*([\d,]+)", text)
    if not m:
        print(f"[warn] could not read price for {url}")
        print("   page text starts with:", text[:300].replace("\n", " | "))
        return

    price = int(m.group(1).replace(",", ""))
    available = "購入手続きへ" in text
    print(f"{time.strftime('%H:%M:%S')}  ¥{price:>7,}  target ¥{target:,}  {url}")

    if not available:
        print("   -> no buy button found (sold out?), no alert sent")
        return

    last_alert = state.get(url)
    if price <= target and (last_alert is None or price < last_alert):
        mw.notify(
            f"Mercari: ¥{price:,} (target ¥{target:,})",
            f"{title}\nNow ¥{price:,}. Tap to open.",
            url,
        )
        state[url] = price
        mw.STATE_FILE.write_text(json.dumps(state), encoding="utf-8")


# 1) Regular items: fast method
for entry in normal_entries:
    mw.check_item(entry, state)
    time.sleep(3)

# 2) Shops items: headless browser
if shop_entries:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(
                locale="ja-JP", user_agent=mw.HEADERS["User-Agent"]
            )
            page = context.new_page()
            for entry in shop_entries:
                check_shop(page, entry)
                time.sleep(2)
            browser.close()
    except Exception as ex:
        print(f"[warn] browser check failed: {str(ex)[:300]}")
