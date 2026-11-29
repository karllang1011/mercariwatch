#!/usr/bin/env python3
"""
Mercari price watcher.

Checks a list of Mercari item pages every few minutes and sends a push
notification to your phone when an item's price is at or below your target
(or drops further after the first alert).

Setup:
  1. pip install requests
  2. Install the free "ntfy" app on your phone and subscribe to a topic name
     only you know (e.g. "mercari-alerts-x7k2q9"). Put it in NTFY_TOPIC below.
  3. Edit watchlist.json (created on first run) with your item URLs + targets.
  4. python mercari_watch.py

watchlist.json example:
[
  {"url": "https://jp.mercari.com/item/m12345678901", "target": 3000},
  {"url": "https://jp.mercari.com/item/m98765432109", "target": 5500}
]
Prices are in yen.
"""

import json
import re
import sys
import time
from pathlib import Path

import requests

NTFY_TOPIC = "CHANGE-ME-to-a-secret-topic-name"
CHECK_EVERY_SECONDS = 300  # 5 min; don't go much lower, to stay polite
WATCHLIST_FILE = Path("watchlist.json")
STATE_FILE = Path("state.json")  # remembers last alerted price per item

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "ja,en;q=0.8",
}


def load_json(path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def notify(title, message, url):
    try:
        r = requests.post(
            f"https://ntfy.sh/{NTFY_TOPIC}",
            data=message.encode("utf-8"),
            headers={"Title": title, "Click": url, "Priority": "high"},
            timeout=15,
        )
        if r.status_code == 200:
            print(f"[ok] notification sent to topic '{NTFY_TOPIC[:4]}...'")
        else:
            print(f"[warn] ntfy refused the notification: "
                  f"HTTP {r.status_code} {r.text[:200]}")
    except requests.RequestException as e:
        print(f"[warn] notification failed: {e}")


def parse_item(html):
    """Return (price_yen or None, sold_out bool, name or None)."""
    price, sold_out, name = None, False, None

    # Preferred: JSON-LD structured data
    for block in re.findall(
        r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>',
        html,
        flags=re.S,
    ):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        for node in data if isinstance(data, list) else [data]:
            if not isinstance(node, dict):
                continue
            name = name or node.get("name")
            offers = node.get("offers")
            if isinstance(offers, list) and offers:
                offers = offers[0]
            if isinstance(offers, dict):
                if offers.get("price") is not None:
                    try:
                        price = int(float(offers["price"]))
                    except (TypeError, ValueError):
                        pass
                if "OutOfStock" in str(offers.get("availability", "")):
                    sold_out = True

    # Fallback: meta tags
    if price is None:
        m = re.search(
            r'<meta[^>]+(?:product:price:amount|og:price:amount)[^>]+content="([\d.,]+)"',
            html,
        )
        if m:
            price = int(float(m.group(1).replace(",", "")))

    # Fallback 2: a "price" field inside the page's embedded data
    # (used by some page types, such as Mercari Shops)
    if price is None:
        m = re.search(r'"price"\s*:\s*"?(\d{2,7})"?', html)
        if m:
            price = int(m.group(1))

    return price, sold_out, name


def check_item(entry, state):
    url, target = entry["url"], entry["target"]
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
        r.raise_for_status()
    except requests.RequestException as e:
        print(f"[warn] {url}: {e}")
        return

    price, sold_out, name = parse_item(r.text)
    label = name or url
    if price is None:
        print(f"[warn] could not read price for {url}")
        print(f"   diagnostics: HTTP {r.status_code}, {len(r.text)} chars, "
              f"ld+json={'ld+json' in r.text}, "
              f"next_data={'__NEXT_DATA__' in r.text}")
        snippets = re.findall(r".{0,40}price.{0,60}", r.text, flags=re.I)[:4]
        for s in snippets:
            print("   hint:", s.replace("\n", " ")[:120])
        return

    print(f"{time.strftime('%H:%M:%S')}  ¥{price:>7,}  target ¥{target:,}  {label[:50]}")

    if sold_out:
        print("   -> page says SOLD OUT / out of stock, no alert sent")
        return

    last_alert = state.get(url)
    if price <= target and (last_alert is None or price < last_alert):
        notify(
            f"Mercari: ¥{price:,} (target ¥{target:,})",
            f"{label}\nNow ¥{price:,}. Tap to open.",
            url,
        )
        state[url] = price
        STATE_FILE.write_text(json.dumps(state), encoding="utf-8")


def main():
    if not WATCHLIST_FILE.exists():
        WATCHLIST_FILE.write_text(
            json.dumps(
                [{"url": "https://jp.mercari.com/item/mXXXXXXXXXXX", "target": 3000}],
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"Created {WATCHLIST_FILE}. Edit it, then run again.")
        sys.exit(0)

    if NTFY_TOPIC.startswith("CHANGE-ME"):
        print("Set NTFY_TOPIC at the top of the script first.")
        sys.exit(1)

    state = load_json(STATE_FILE, {})
    while True:
        for entry in load_json(WATCHLIST_FILE, []):
            check_item(entry, state)
            time.sleep(3)  # small gap between items
        time.sleep(CHECK_EVERY_SECONDS)


if __name__ == "__main__":
    main()
