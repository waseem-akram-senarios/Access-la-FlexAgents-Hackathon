#!/usr/bin/env python3
"""Anti-loop retest: lost item should not re-ask phone/category forever."""
from __future__ import annotations

import json
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gific152_indepth import agent_messages, end_session, transcript_slice  # noqa: E402
from gific152_multilingual import ensure_call_started, login, say, wait_text_ready  # noqa: E402

load_dotenv(ROOT / ".env")

BASE = "https://dashboard-staging.flexagents.ai"
ORG = "6aa1562861347fe1a3087d63"
AGENT = "6af703a01d07b8f78656fe4f"
TEST = f"{BASE}/organization/{ORG}/agent/{AGENT}/test"
PHONE = "2135550199"
OUT = ROOT / "eval/reports/access_la_antiloop_retest.json"


def norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s).replace("\u2019", "'").lower()


def start(page) -> bool:
    for _ in range(4):
        page.goto(TEST, wait_until="domcontentloaded", timeout=90000)
        time.sleep(2)
        end_session(page)
        time.sleep(1)
        if page.locator("button:has-text('Text')").count():
            page.locator("button:has-text('Text')").first.click()
            time.sleep(0.4)
        if page.locator("button:has-text('Start Session')").count():
            try:
                page.locator("button:has-text('Start Session')").first.click()
            except Exception:
                pass
        if not (ensure_call_started(page) and wait_text_ready(page, 55)):
            end_session(page)
            time.sleep(2)
            continue
        box = page.locator("input[aria-label='Message'], input[placeholder='Type a message...']")
        for __ in range(25):
            b = page.inner_text("body")
            if box.count() and box.first.is_enabled() and "Thanks for calling" in b:
                time.sleep(2)
                return True
            time.sleep(2)
        end_session(page)
        time.sleep(2)
    return False


def agent_last(body: str) -> tuple[str, str]:
    msgs = agent_messages(transcript_slice(body) if "Transcript" in body else body)
    # Only recent agent utterances — do not scan full page (prompt text false-matches)
    joined = norm(" ".join(msgs[-4:] if msgs else []))
    return joined, (msgs[-1] if msgs else "")


def main() -> int:
    uniq = datetime.now(timezone.utc).strftime("%H%M%S")
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"],
        )
        page = browser.new_context(
            permissions=["microphone"], viewport={"width": 1500, "height": 1900}
        ).new_page()
        login(page)
        assert start(page), "session failed"

        # One-shot rich utterance to avoid sparse handoffs
        say(
            page,
            f"Lost item report: I lost my glasses yesterday at 5 PM on an Access bus. "
            f"Please text the case number to {PHONE}.",
        )
        time.sleep(5)

        phone_asks = 0
        category_asks = 0
        what_lost_asks = 0
        when_asks = 0
        readback = False
        tails: list[str] = []

        for i in range(12):
            time.sleep(3)
            body = page.inner_text("body")
            L, raw = agent_last(body)
            tails.append(re.sub(r"\s+", " ", raw)[:200])
            print(i, tails[-1])

            if re.search(r"is that right|is that correct|shall i", L):
                readback = True
                say(page, "Yes, that is correct.")
                time.sleep(12)
                body = page.inner_text("body")
                break
            if re.search(
                r"is this a complaint,\s*a commendation|complaint, a commendation, or a lost|"
                r"are you reporting a complaint|complaint, commendation, or a lost",
                L,
            ):
                category_asks += 1
                say(page, "Lost item.")
            elif re.search(r"digit by digit|what number should we text|what phone number should we use", L):
                phone_asks += 1
                if phone_asks >= 2:
                    say(page, f"I already gave you the number. Use {PHONE}.")
                else:
                    say(page, " ".join(PHONE))
            elif re.search(
                r"what did you lose|what item you lost|what was the item|exactly what you lost|"
                r"briefly describe the lost|what was lost",
                L,
            ):
                what_lost_asks += 1
                say(page, "My glasses.")
            elif re.search(r"did you mean yesterday|when did", L):
                when_asks += 1
                say(page, "Yesterday at 5 PM.")
            elif re.search(r"live agent|connect you with a live", L):
                say(
                    page,
                    f"No live agent. Lost item glasses yesterday 5 PM phone {PHONE}. Continue filing.",
                )
            elif re.search(r"route|vehicle", L):
                say(page, "I do not know the route.")
            elif "let me check that for you" in L and i >= 2:
                say(
                    page,
                    f"Lost item glasses yesterday 5 PM phone {PHONE}. Please continue the read-back.",
                )
            else:
                time.sleep(2)

        body = page.inner_text("body")
        n = norm(body)
        out = {
            "uniq": uniq,
            "phone_asks": phone_asks,
            "category_asks": category_asks,
            "what_lost_asks": what_lost_asks,
            "when_asks": when_asks,
            "readback": readback,
            "case": bool(re.search(r"ac[-\s]?4\d{4}", n)),
            "transferring": bool(re.search(r"transferring you|i'm transferring", n)),
            "tails": tails[-6:],
        }
        out["pass"] = (
            phone_asks <= 2
            and category_asks <= 1
            and what_lost_asks <= 1
            and (readback or out["case"])
            and not out["transferring"]
        )
        print(json.dumps(out, indent=2))
        OUT.write_text(json.dumps(out, indent=2))
        browser.close()
        return 0 if out["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
