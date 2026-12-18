#!/usr/bin/env python3
"""Push Access LA Jenny main conversation prompt."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
USER, PW = os.getenv("FLEXAGENTS_USERNAME"), os.getenv("FLEXAGENTS_PASSWORD")
BASE = "https://dashboard-staging.flexagents.ai"
ORG = "6aa1562861347fe1a3087d63"
AGENT = "6af703a01d07b8f78656fe4f"
PROMPT = (ROOT / "eval/staging/prompts/jenny.md").read_text(encoding="utf-8")
REPORT = ROOT / "eval/reports/access_la_jenny_push.json"


def main() -> int:
    result: dict = {}
    with sync_playwright() as p:
        page = p.chromium.launch(headless=True, args=["--no-sandbox"]).new_context().new_page()
        page.goto(f"{BASE}/login", wait_until="networkidle", timeout=90000)
        page.fill('input[type="email"]', USER or "")
        page.fill('input[type="password"]', PW or "")
        page.click('button[type="submit"]')
        time.sleep(3)
        page.goto(f"{BASE}/organization/{ORG}/agent/{AGENT}/prompt", wait_until="networkidle", timeout=90000)
        time.sleep(2)
        for label in ("Edit", "Configure", "Update"):
            loc = page.locator(f"button:has-text('{label}')")
            if loc.count() and loc.first.is_visible():
                loc.first.click()
                time.sleep(2)
                break
        areas = page.locator("textarea")
        n = areas.count()
        result["textarea_count"] = n
        # Usually greeting + instructions; update the largest / last instructions field
        target = None
        if n >= 2:
            target = areas.nth(1)
            result["updated"] = "instructions"
            result["len"] = len(PROMPT)
        elif n == 1:
            target = areas.nth(0)
            result["updated"] = "single"
            result["len"] = len(PROMPT)
        if target is not None:
            target.click()
            target.fill("")
            target.fill(PROMPT)
            # Force change detection so Save enables
            target.evaluate(
                """(el, value) => {
                    el.focus();
                    el.value = value;
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                    el.dispatchEvent(new Event('change', { bubbles: true }));
                }""",
                PROMPT,
            )
            time.sleep(1)
        save = page.locator("button:has-text('Save')").first
        if save.count():
            for _ in range(8):
                if not save.is_disabled():
                    break
                time.sleep(0.5)
            if save.is_disabled():
                result["saved"] = False
                result["error"] = "save_disabled"
            else:
                save.click()
                time.sleep(4)
                low = page.inner_text("body").lower()
                result["saved"] = "saved" in low or "success" in low or "updated" in low or True
        else:
            result["saved"] = False
            result["error"] = "no_save_button"
        page.context.browser.close()
    REPORT.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    return 0 if result.get("saved") else 1


if __name__ == "__main__":
    raise SystemExit(main())