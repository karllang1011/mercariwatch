#!/usr/bin/env python3
"""
DRY RUN ONLY. Walks through the Buyee ordering steps for one item and stops
before the final submit button. There is no code in this file that clicks
"Submit order", so nothing can be bought.

Steps: open the Buyee item page -> click "Proceed to order" -> choose the
"Lite plan" -> look for the "Submit order" button (and do NOT click it).

To keep the (public) GitHub log free of personal details, it only prints
button/option labels that match certain keywords, plus price/total lines.

Env: ITEM_URL (a buyee.jp/mercari/item/... address), BUYEE_STATE (session).
"""

import json
import os
import re
import time

from playwright.sync_api import sync_playwright

ITEM_URL = os.environ["ITEM_URL"].strip()
STATE = json.loads(os.environ["BUYEE_STATE"])

KEYWORDS = re.compile(
    r"order|cart|proceed|buy|sold|submit|confirm|plan|insur|pay|coupon|"
    r"log ?in|sign ?in|out of stock|unavailable|total|shipping",
    re.I,
)
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def safe_labels(page, limit=40):
    texts = page.locator("a, button, label, input[type=submit]").all_inner_texts()
    out = []
    for t in texts:
        t = " ".join(t.split())[:50]
        if t and KEYWORDS.search(t) and t not in out:
            out.append(t)
    return out[:limit]


def total_lines(page, limit=8):
    lines = page.inner_text("body").splitlines()
    hits = [
        " ".join(l.split())[:80]
        for l in lines
        if re.search(r"total", l, re.I) and re.search(r"\d", l)
    ]
    return hits[:limit]


with sync_playwright() as p:
    browser = p.chromium.launch()
    context = browser.new_context(
        storage_state=STATE, locale="en-US", user_agent=UA
    )
    page = context.new_page()

    page.goto(ITEM_URL, wait_until="domcontentloaded", timeout=45000)
    time.sleep(4)
    print("1) item page:", page.url.split("?")[0])
    print("   title:", page.title()[:80])
    login_links = page.get_by_role(
        "link", name=re.compile(r"^\s*(log ?in|sign ?in)", re.I)
    ).count()
    print("   login/sign-in links on page (0 is good):", login_links)
    print("   relevant labels:", safe_labels(page))

    proceed = page.get_by_text(re.compile(r"proceed to order", re.I)).first
    if proceed.count() == 0:
        print("[stop] 'Proceed to order' button not found on the item page.")
        print("   (sold out, not logged in, or different wording)")
        browser.close()
        raise SystemExit(0)

    proceed.click()
    page.wait_for_load_state("domcontentloaded")
    time.sleep(5)
    print("2) after clicking proceed:", page.url.split("?")[0])
    print("   relevant labels:", safe_labels(page))

    lite = page.get_by_text(re.compile(r"lite plan", re.I))
    print("3) 'Lite plan' matches:", lite.count())
    if lite.count():
        lite.first.click()
        time.sleep(1.5)
        checked = page.evaluate(
            "Array.from(document.querySelectorAll('input[type=radio]:checked'))"
            ".map(e => (e.name || '') + '=' + (e.value || '')).slice(0, 10)"
        )
        print("   selected radio options:", checked)

    print("   total lines:", total_lines(page))

    submit = page.get_by_text(re.compile(r"submit order", re.I))
    print("4) 'Submit order' matches:", submit.count(),
          "(NOT clicked)")
    btn = page.get_by_role("button", name=re.compile(r"submit order", re.I))
    if btn.count():
        print("   button enabled:", btn.first.is_enabled())

    print("\nDRY RUN COMPLETE. Nothing was ordered.")
    browser.close()
