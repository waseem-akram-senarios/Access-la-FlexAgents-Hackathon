#!/usr/bin/env python3
"""Push Access LA book_callback + log_case prompts (built-in Email sending)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
import os  # noqa: E402

USER, PW = os.getenv("FLEXAGENTS_USERNAME"), os.getenv("FLEXAGENTS_PASSWORD")
BASE = "https://dashboard-staging.flexagents.ai"
ORG = "6aa1562861347fe1a3087d63"
AGENT = "6af703a01d07b8f78656fe4f"
REPORT = ROOT / "eval/reports/access_la_push_email_prompts.json"

SUBS = {
    "book_callback": ("35e10639d7572b2e2a1be644", ROOT / "eval/staging/prompts/access_la_book_callback.md"),
    "log_case": ("dc05862465b44166d69bc074", ROOT / "eval/staging/prompts/access_la_log_case.md"),
}


def split_md(text: str) -> tuple[str, str]:
    parts = re.split(r"^# \S+ — when to use\s*\n", text, maxsplit=1, flags=re.M)
    rest = parts[-1] if len(parts) > 1 else text
    chunks = re.split(r"^# \S+ — instructions\s*\n", rest, maxsplit=1, flags=re.M)
    when = chunks[0].strip()
    instructions = chunks[1].strip() if len(chunks) > 1 else rest.strip()
    return when, instructions


def login(page) -> None:
    page.goto(f"{BASE}/login", wait_until="networkidle", timeout=90000)
    page.fill('input[type="email"]', USER or "")
    page.fill('input[type="password"]', PW or "")
    page.click('button[type="submit"]')
    page.wait_for_load_state("networkidle", timeout=90000)
    page.wait_for_timeout(2500)


def ensure_logged_in(page) -> None:
    if "sign in" in page.inner_text("body").lower() and page.locator('input[type="password"]').count():
        login(page)


def push_sub(page, name: str, sid: str, when: str, instructions: str) -> dict:
    page.goto(f"{BASE}/organization/{ORG}/agent/{AGENT}/sub-agents/{sid}", wait_until="networkidle", timeout=90000)
    ensure_logged_in(page)
    if "sign in" in page.inner_text("body").lower():
        page.goto(f"{BASE}/organization/{ORG}/agent/{AGENT}/sub-agents/{sid}", wait_until="networkidle", timeout=90000)
    page.wait_for_timeout(2000)
    for label in ("Edit", "Configure", "Update"):
        loc = page.locator(f"button:has-text('{label}')")
        if loc.count() and loc.first.is_visible():
            loc.first.click(timeout=10000)
            page.wait_for_timeout(2000)
            break
    import time

    areas = page.locator("textarea")
    n = areas.count()
    out = {"name": name, "id": sid, "textarea_count": n}
    if n == 0:
        # sub-agent editor may use contenteditable or need tab "Instructions"
        for tab in ("Instructions", "When to use it", "1. When to use"):
            tab_loc = page.locator(f"button:has-text('{tab}'), a:has-text('{tab}')")
            if tab_loc.count():
                tab_loc.first.click()
                time.sleep(1)
                n = areas.count()
                if n:
                    break
    if n >= 2:
        areas.nth(0).fill(when)
        areas.nth(1).fill(instructions)
        out["when_len"] = len(when)
        out["instructions_len"] = len(instructions)
        out["has_send_email"] = "send_email" in instructions.lower()
        out["has_email_sending"] = "Email sending" in instructions
    elif n == 1:
        areas.nth(0).fill(f"{when}\n\n{instructions}")
        out["combined_len"] = len(when) + len(instructions)
    else:
        out["saved"] = False
        out["error"] = "no_textareas"
        out["body_hint"] = page.inner_text("body")[:400]
        return out

    saved = False
    for label in ("Save changes", "Save", "Update"):
        save = page.locator(f"button:has-text('{label}')")
        if save.count() and save.first.is_visible():
            if save.first.is_disabled():
                out["saved"] = False
                out["error"] = "save_disabled"
                out["body_hint"] = page.inner_text("body")[:500]
            else:
                save.first.click()
                time.sleep(4)
                low = page.inner_text("body").lower()
                saved = "saved" in low or "success" in low or "updated" in low
            break
    out["saved"] = saved
    if not saved and "error" not in out:
        out["error"] = "no_save_button"
    return out


def main() -> int:
    result: dict = {"sub_agents": {}}
    with sync_playwright() as p:
        page = p.chromium.launch(headless=True, args=["--no-sandbox"]).new_context().new_page()
        login(page)
        for name, (sid, path) in SUBS.items():
            when, instructions = split_md(path.read_text(encoding="utf-8"))
            result["sub_agents"][name] = push_sub(page, name, sid, when, instructions)
        page.context.browser.close()
    REPORT.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0 if all(v.get("saved") for v in result["sub_agents"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())