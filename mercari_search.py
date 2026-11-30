#!/usr/bin/env python3
"""
Mercari new-listing watcher for GitHub Actions.

Opens each saved Mercari search (set up with your brand / category / max price
filters, sorted by newest) in a headless browser, and sends a phone alert for
every listing it has not seen before.

Secrets used: NTFY_TOPIC, SEARCHES
SEARCHES looks like:
[
  {"name": "Goki Kato coats", "url": "https://jp.mercari.com/search?keyword=..."}
]
Requires mercari_watch.py in the same folder.
"""

import json
import os
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import mercari_watch as mw
from playwright.sync_api import sync_playwright

mw.NTFY_TOPIC = os.environ["NTFY_TOPIC"]
searches = json.loads(os.environ["SEARCHES"])

SEEN_FILE = Path("seen.json")
seen_all = mw.load_json(SEEN_FILE, {})
MAX_ALERTS_PER_SEARCH = 8
KEEP_SEEN = 500

LINK_SELECTOR = 'a[href*="/item/m"], a[href*="/shops/product/"]'

COLLECT_JS = r"""
() => {
  const out = {};
  let anchors = document.querySelectorAll('[data-testid="item-cell"] a[href]');
  if (anchors.length === 0) {
    anchors = document.querySelectorAll('a[href*="/item/m"], a[href*="/shops/product/"]');
  }
  anchors.forEach(a => {
    const m = (a.getAttribute('href') || '').match(/\/(item\/m\d+|shops\/product\/[A-Za-z0-9]+)/);
    if (!m) return;
    const id = m[1];
    const labels = [...a.querySelectorAll('[aria-label]')]
      .map(e => e.getAttribute('aria-label')).join(' ');
    const text = (a.innerText || '') + ' ' + labels;
    if (!(id in out)) out[id] = text;
  });
  return out;
}
"""


def save_seen():
    SEEN_FILE.write_text(json.dumps(seen_all), encoding="utf-8")


def parse_card(text):
    """Best-effort price and title from a result card's text."""
    price = None
    m = re.search(r"[¥￥]\s*([\d,]+)|([\d,]+)\s*円", text)
    if m:
        price = int((m.group(1) or m.group(2)).replace(",", ""))
    title = re.sub(r"[¥￥]\s*[\d,]+|[\d,]+\s*円|の画像", " ", text)
    title = re.sub(r"\s+", " ", title).strip()[:90]
    return price, title or "(new listing)"


def run_search(page, s):
    name, url = s["name"], s["url"].strip()
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_selector(LINK_SELECTOR, timeout=25000)
        time.sleep(2)
        # Results load as you scroll: scroll down several times so the
        # whole first pages of results are present before we read them.
        items = {}
        stale = 0
        for _ in range(25):
            batch = page.evaluate(COLLECT_JS)
            before = len(items)
            for k, v in batch.items():
                items.setdefault(k, v)
            if len(items) == before:
                stale += 1
                if stale >= 3 and len(items) > 0:
                    break
            else:
                stale = 0
            print(f"   scroll {_}: {len(items)} listings so far")
            if len(items) >= 60:
                break
            try:
                page.get_by_text("もっと見る").first.click(timeout=800)
            except Exception:
                pass
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.mouse.wheel(0, 2500)
            time.sleep(2)
    except Exception as ex:
        print(f"[warn] [{name}] could not load results: {str(ex)[:200]}")
        return

    # Ignore anything outside the price range of the search (safety net
    # against recommended / unrelated listings on the page).
    qs = parse_qs(urlparse(url).query)

    def _num(key):
        try:
            return int(qs[key][0])
        except Exception:
            return None

    pmin, pmax = _num("price_min"), _num("price_max")

    def in_range(i):
        price, _t = parse_card(items[i])
        if price is None:
            return True
        if pmax is not None and price > pmax:
            return False
        if pmin is not None and price < pmin:
            return False
        return True

    all_ids = list(items.keys())
    ids = [i for i in all_ids if in_range(i)]
    print(f"[{name}] {len(all_ids)} listings on the page, "
          f"{len(ids)} within your price range")
    if not ids:
        return

    seen = seen_all.get(name)
    if seen is None:
        # First run for this search: remember what exists, don't alert for it.
        seen_all[name] = ids[:KEEP_SEEN]
        save_seen()
        mw.notify(
            "Mercari search active",
            f"'{name}' is now being watched. {len(ids)} current listings "
            "were ignored; you'll be alerted about new ones.",
            url,
        )
        return

    # Newest first: walk down from the top and stop at the first listing we
    # already know. Everything above it is genuinely new.
    seen_set = set(seen)
    new_ids = []
    for i in ids:
        if i in seen_set:
            break
        new_ids.append(i)
    print(f"[{name}] {len(new_ids)} new")

    for i in new_ids[:MAX_ALERTS_PER_SEARCH]:
        price, title = parse_card(items[i])
        price_txt = f"¥{price:,}" if price else "new"
        mw.notify(
            f"Mercari new item {price_txt}",
            f"[{name}] {title}",
            f"https://jp.mercari.com/{i}",
        )
    extra = len(new_ids) - MAX_ALERTS_PER_SEARCH
    if extra > 0:
        mw.notify(
            "Mercari: more new items",
            f"[{name}] and {extra} more new listings. Tap to see them all.",
            url,
        )

    seen_all[name] = list(dict.fromkeys(ids + seen))[:KEEP_SEEN]
    save_seen()


with sync_playwright() as p:
    browser = p.chromium.launch()
    context = browser.new_context(
        locale="ja-JP",
        user_agent=mw.HEADERS["User-Agent"],
        viewport={"width": 1280, "height": 5000},
    )
    page = context.new_page()
    for s in searches:
        run_search(page, s)
        time.sleep(2)
    browser.close()
