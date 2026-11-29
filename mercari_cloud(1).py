#!/usr/bin/env python3
"""
One-shot runner for GitHub Actions.
Reads the secrets NTFY_TOPIC and WATCHLIST from environment variables,
checks every item once, then exits. GitHub re-runs it every ~5 minutes.
Requires mercari_watch.py in the same folder.
"""

import json
import os
import time

import mercari_watch as mw

mw.NTFY_TOPIC = os.environ["NTFY_TOPIC"]
watchlist = json.loads(os.environ["WATCHLIST"])
state = mw.load_json(mw.STATE_FILE, {})

for entry in watchlist:
    mw.check_item(entry, state)
    time.sleep(3)
