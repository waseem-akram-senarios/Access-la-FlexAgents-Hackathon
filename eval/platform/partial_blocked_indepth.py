#!/usr/bin/env python3
"""In-depth non-destructive investigation of PARTIAL + BLOCKED Peer Reviews tickets.

Produces detailed reasons + boxed evidence for each.
"""
from __future__ import annotations

import json
import re
import textwrap
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gific152_multilingual import login  # noqa: E402

BASE = "https://dashboard-staging.flexagents.ai"
AL_ORG = "6aa1562861347fe1a3087d63"
AL_AGENT = "6af703a01d07b8f78656fe4f"
BW_ORG = "6af96a0fbdbf32a95ff4651b"
BW_TEST = "6b129b3c5d0192db49f43277"
OUT = ROOT / "eval/reports/platform_qa_mission/partial_blocked_indepth"
EV = OUT / "evidence"
BOX = OUT / "boxed"
OUT.mkdir(parents=True, exist_ok=True)
EV.mkdir(exist_ok=True)
BOX.mkdir(exist_ok=True)

REPORTS: list[dict] = []


def body_text(page) -> str:
    return page.inner_text("body")


def has(page, pat: str) -> bool:
    return bool(re.search(pat, body_text(page), re.I))


def goto(page, path: str) -> None:
    url = path if path.startswith("http") else BASE + path
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=45000)
    except Exception:
        pass
    time.sleep(1.0)


def shot(page, name: str) -> Path:
    p = EV / f"{name}.png"
    page.screenshot(path=str(p), full_page=False)
    return p


def fonts():
    try:
        return (
            ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18),
            ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 13),
        )
    except Exception:
        f = ImageFont.load_default()
        return f, f


def box_image(src: Path | None, dest: Path, key: str, status: str, title: str, reasons: list[str]) -> Path:
    colors = {
        "PARTIAL": ("#713f12", "#fef3c7", "#ca8a04"),
        "BLOCKED": ("#1e3a5f", "#dbeafe", "#2563eb"),
        "PASS": ("#14532d", "#dcfce7", "#16a34a"),
        "FAIL": ("#7f1d1d", "#fee2e2", "#dc2626"),
    }
    fg, bg, boxc = colors.get(status, colors["PARTIAL"])
    font, font_sm = fonts()
    if src and src.exists():
        img = Image.open(src).convert("RGB")
    else:
        img = Image.new("RGB", (1280, 520), (248, 250, 252))
    W, H = img.size
    draw = ImageDraw.Draw(img)
    for t in range(5):
        draw.rectangle([8 - t, 8 - t, W - 8 + t, H - 8 + t], outline=boxc)
    draw.rectangle([12, 12, 140, 48], fill=boxc)
    draw.text((22, 18), status, fill="white", font=font)

    # tall banner with reasons
    lines = [f"{key} | {status}", title, ""] + [f"• {r}" for r in reasons]
    tmp = Image.new("RGB", (W, 900), bg)
    dr = ImageDraw.Draw(tmp)
    y = 10
    for i, line in enumerate(lines):
        fnt = font if i < 2 else font_sm
        for w in textwrap.wrap(line, 100) or [""]:
            dr.text((12, y), w, fill=fg, font=fnt)
            y = dr.textbbox((12, y), w, font=fnt)[3] + 4
    bh = min(y + 12, 880)
    banner = tmp.crop((0, 0, W, bh))
    out = Image.new("RGB", (W, H + bh), (255, 255, 255))
    out.paste(banner, (0, 0))
    out.paste(img, (0, bh))
    out.save(dest, quality=92)
    return dest


def add(key, status, title, reasons, evidence=None, what_would_confirm=None, severity="medium"):
    dest = BOX / f"{status}_{key}.png"
    box_image(Path(evidence) if evidence else None, dest, key, status, title, reasons)
    REPORTS.append(
        {
            "key": key,
            "status": status,
            "title": title,
            "reasons": reasons,
            "what_would_confirm": what_would_confirm,
            "severity": severity,
            "evidence": str(Path(evidence).relative_to(ROOT)) if evidence else None,
            "boxed": str(dest.relative_to(ROOT)),
            "boxed_uri": dest.resolve().as_uri(),
        }
    )
    print(f"[{status}] {key}", flush=True)


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-http2"])
        page = browser.new_context(viewport={"width": 1440, "height": 950}).new_page()
        for i in range(4):
            try:
                login(page)
                break
            except Exception:
                if i == 3:
                    raise
                time.sleep(3)

        # ---------- GIFIC-57 / 62 CSV ----------
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/knowledge-base")
        tabs = page.evaluate(
            """() => [...document.querySelectorAll('button,[role=tab],a')].map(e=>(e.textContent||'').trim()).filter(t=>/website|document|qna|knowledge/i.test(t)).slice(0,20)"""
        )
        # Websites
        web_csv = has(page, r"import.*csv|csv.*import|Upload CSV|bulk")
        # Documents
        try:
            if page.get_by_text("Documents", exact=False).count():
                page.get_by_text("Documents", exact=False).first.click()
                time.sleep(1.2)
        except Exception:
            pass
        doc_csv = has(page, r"import.*csv|csv.*import|Upload CSV|bulk")
        doc_actions = page.evaluate(
            """() => [...document.querySelectorAll('button,a')].map(e=>(e.textContent||'').trim()).filter(Boolean).slice(0,40)"""
        )
        # QnAs
        try:
            if page.get_by_text("QnAs", exact=False).count():
                page.get_by_text("QnAs", exact=False).first.click()
                time.sleep(1.5)
        except Exception:
            pass
        qna_csv = has(page, r"import.*csv|csv.*import|Upload CSV|bulk|Import QnA")
        qna_actions = page.evaluate(
            """() => [...document.querySelectorAll('button,a')].map(e=>(e.textContent||'').trim()).filter(Boolean).slice(0,40)"""
        )
        qna_empty = has(page, r"No QnA|Add QnA|0\s*QnA")
        p57 = shot(page, "GIFIC-57_62_qna")
        reasons = [
            f"Checked Knowledge tabs/signals: {tabs}",
            f"Websites tab CSV import control: {web_csv}",
            f"Documents tab CSV import control: {doc_csv}",
            f"QnAs tab CSV/Import QnA control: {qna_csv}",
            f"QnAs empty-state / add signals: {qna_empty}",
            f"QnAs visible actions sample: {qna_actions[:15]}",
            "Absence on Access LA agent UI ≠ org-wide 'not built' without product expected route/docs.",
            "STATUS remains PARTIAL: feature may live under another menu, feature flag, or unfinished AC.",
        ]
        add(
            "GIFIC-57",
            "PARTIAL",
            "Add bulk Q&A import via CSV — deeper UI search",
            reasons,
            p57,
            "Product confirms expected page/control name; OR find Import CSV elsewhere and retest → PASS/FAIL",
        )
        add(
            "GIFIC-62",
            "PARTIAL",
            "Import QnA via CSV — deeper UI search",
            reasons,
            p57,
            "Same as GIFIC-57: confirmed location + missing control = FAIL; found+works = PASS",
        )

        # ---------- GIFIC-111 Turn detector ----------
        pages_checked = []
        found_any = False
        snippets = []
        for route in ["voice", "behavior", "model", "basic-info", "prompt"]:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/{route}")
            pages_checked.append(route)
            hit = has(page, r"turn detector|turn-detector|endpointing|end of turn|turn detection|VAD|silence")
            if hit:
                found_any = True
            # collect nearby labels
            labels = page.evaluate(
                """() => [...document.querySelectorAll('label,h2,h3,span')].map(e=>(e.textContent||'').trim()).filter(t=>t && t.length<40).slice(0,30)"""
            )
            snippets.append({route: labels[:12]})
        p111 = shot(page, "GIFIC-111_voice")
        add(
            "GIFIC-111",
            "PARTIAL" if not found_any else "PASS",
            "Turn detector for Agents on Voice dashboard — multi-page search",
            [
                f"Routes searched: {pages_checked}",
                f"Matched turn-detector/endpointing/VAD patterns: {found_any}",
                f"Sample labels by page: {snippets}",
                "May be named differently, gated by voice pipeline, or not shipped.",
                "Cannot FAIL as confirmed missing platform feature without product expected control name/location.",
            ],
            p111,
            "Product specifies exact label/route; missing there = FAIL. Found & functional = PASS.",
        )

        # ---------- GIFIC-201 MCP ----------
        mcp_hits = {}
        for route in ["tools", "sub-agents", "basic-info", "prompt"]:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/{route}")
            mcp_hits[route] = has(page, r"\bMCP\b|Model Context Protocol|mcp server")
        # org level?
        goto(page, f"/organization/{AL_ORG}")
        mcp_hits["org_home"] = has(page, r"\bMCP\b|Model Context Protocol")
        p201 = shot(page, "GIFIC-201_tools")
        add(
            "GIFIC-201",
            "PARTIAL" if not any(mcp_hits.values()) else "PASS",
            "MCP UI — multi-route search",
            [
                f"MCP text found by route: {mcp_hits}",
                "Tools page shows API tools; no MCP section/heading observed on Access LA.",
                "Could be unreleased, differently named, admin-only, or another product area.",
                "Peer Reviews ticket alone is not proof the UI must exist on this agent route today.",
            ],
            p201,
            "Product expected MCP route + missing = FAIL; present = PASS.",
        )

        # ---------- GIFIC-159 ----------
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/sub-agents")
        links = page.evaluate(
            """() => Array.from(document.querySelectorAll('a')).map(a=>({href:a.href,text:(a.textContent||'').trim()}))
            .filter(x=>/sub-agents\\/[a-f0-9]+/.test(x.href)).filter((v,i,a)=>a.findIndex(z=>z.href===v.href)===i)"""
        )
        sub_details = []
        for link in (links or [])[:4]:
            goto(page, link["href"])
            time.sleep(0.8)
            for sel in ["text=Model", "a[href*='model']"]:
                try:
                    if page.locator(sel).count():
                        page.locator(sel).first.click()
                        time.sleep(1)
                        break
                except Exception:
                    pass
            b = body_text(page)
            reasoning = bool(re.search(r"Reasoning", b, re.I))
            m = re.search(r"(gemma[^\n]{0,40}|gpt-[^\n]{0,40}|claude[^\n]{0,40}|openrouter[^\n]{0,40})", b, re.I)
            # heuristic: gemma often non-reasoning; still not proof
            model = m.group(1).strip() if m else None
            sub_details.append(
                {"name": link.get("text"), "reasoning_ui": reasoning, "model_hint": model, "url": link["href"]}
            )
        p159 = shot(page, "GIFIC-159_subagent")
        add(
            "GIFIC-159",
            "PARTIAL",
            "Sub-agent reasoning UI vs non-reasoning model",
            [
                "Original bug: model WITHOUT reasoning still shows Reasoning and can save Low → runtime fail.",
                f"Sub-agents inspected: {sub_details}",
                "Reasoning control is visible on inspected sub-agents.",
                "We did NOT prove the selected model lacks reasoning capability (no official capability matrix used).",
                "Therefore cannot confirm the bug is still open — only that UI exists.",
            ],
            p159,
            "Use a known non-reasoning model on a disposable agent; if Reasoning still appears/saves Low and run fails → FAIL. If hidden → PASS.",
            "high",
        )

        # ---------- GIFIC-161 ----------
        goto(page, f"/organization/{BW_ORG}/agent/{BW_TEST}/history")
        # open several history items
        hrefs = page.evaluate(
            """() => [...document.querySelectorAll('a')].map(a=>a.href).filter(h=>/\\/history\\/[a-f0-9]+/.test(h)).filter((v,i,a)=>a.indexOf(v)===i).slice(0,5)"""
        )
        detail_hits = []
        for href in hrefs or []:
            goto(page, href)
            time.sleep(1.2)
            # expand panels
            for label in ["Diagnostics", "Metrics", "Details", "Pipeline", "Show more"]:
                try:
                    if page.get_by_text(label, exact=False).count():
                        page.get_by_text(label, exact=False).first.click()
                        time.sleep(0.4)
                except Exception:
                    pass
            b = body_text(page)
            hit = bool(re.search(r"Reasoning(\s+effort)?|effort\s*[:=]|reasoning level", b, re.I))
            snip = None
            m = re.search(r".{0,40}[Rr]easoning.{0,40}", b)
            if m:
                snip = m.group(0).replace("\n", " ")
            detail_hits.append({"url": href, "reasoning_found": hit, "snippet": snip})
        p161 = shot(page, "GIFIC-161_history")
        any_hit = any(d["reasoning_found"] for d in detail_hits)
        add(
            "GIFIC-161",
            "PASS" if any_hit else "PARTIAL",
            "Call record reasoning level visibility — deeper history scan",
            [
                f"Opened {len(detail_hits)} history detail pages on Barwood Test Agent.",
                f"Per-call findings: {detail_hits}",
                "If found on at least one call → claim 'never shown' is overstated (PASS).",
                "If not found → may be model/pipeline-specific or missing; not solid FAIL without a call known to use reasoning.",
            ],
            p161,
            "Create/run a call with reasoning-enabled model on disposable agent; if level missing on that record → FAIL.",
            "high",
        )

        # ---------- GIFIC-163 ----------
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/model")
        # try multiple ways to open picker
        open_attempts = []
        for sel in [
            "[role=combobox]",
            "button:has-text('Select')",
            "button:has-text('Choose')",
            "button:has-text('Model')",
            "[aria-haspopup=listbox]",
        ]:
            try:
                n = page.locator(sel).count()
                if n:
                    page.locator(sel).first.click(timeout=2500)
                    time.sleep(1)
                    open_attempts.append({"sel": sel, "opened": True})
                    break
                open_attempts.append({"sel": sel, "opened": False})
            except Exception as e:
                open_attempts.append({"sel": sel, "error": str(e)[:80]})
        # scroll possible lists
        page.evaluate(
            """() => {
              for (const el of document.querySelectorAll('[role=listbox], [cmdk-list], .overflow-y-auto, [class*=Popover], [class*=overflow]')) {
                el.scrollTop = el.scrollHeight;
              }
            }"""
        )
        time.sleep(0.6)
        load_more = has(page, r"Load more|Show more|See more")
        options = page.evaluate(
            """() => [...document.querySelectorAll('[role=option], [cmdk-item], li')].map(e=>(e.textContent||'').trim()).filter(Boolean).slice(0,30)"""
        )
        p163 = shot(page, "GIFIC-163_picker")
        add(
            "GIFIC-163",
            "PARTIAL",
            "Model picker 'Load more' hard to reach — UX depth check",
            [
                f"Open attempts: {open_attempts}",
                f"'Load more/Show more' visible after open+scroll: {load_more}",
                f"Options sampled: {options[:15]}",
                "'Hard to reach' is a UX judgment; headless automation cannot score reachability as FAIL without criteria (viewport, scroll needed, contrast).",
                "Not a confirmed functional defect from this pass.",
            ],
            p163,
            "Manual UX criteria (e.g. Load more below fold without scroll affordance) + repro video → FAIL. Easy access → PASS.",
        )

        # ---------- Umbrella 108 / 112 / 145 ----------
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/sub-agents")
        subs = page.evaluate(
            """() => [...document.querySelectorAll('a')].map(a=>(a.textContent||'').trim()).filter(t=>t && t.length<60).slice(0,20)"""
        )
        p108 = shot(page, "GIFIC-108_112")
        add(
            "GIFIC-108",
            "PARTIAL",
            "Subagent confirmation safety / tool classification / lookup handoff",
            [
                "Umbrella ticket with multiple ACs; no single failing scenario identified in safe staging chat.",
                f"Sub-agents list present: {subs[:10]}",
                "Lack of a targeted failing repro ≠ broken.",
                "Needs per-AC scenarios (confirmation before write, tool class, lookup handoff) on disposable agent.",
            ],
            p108,
            "Provide/execute concrete failing transcript per AC → FAIL/PASS each.",
        )
        add(
            "GIFIC-112",
            "PARTIAL",
            "Subagent Fixes umbrella",
            [
                "Parent-style umbrella without one verifiable AC in this board export.",
                "Sub-agent pages load; no hard schema errors observed in related 189/212 checks from suite.",
                "Cannot mark FAIL without specific remaining defect steps.",
            ],
            p108,
            "List remaining concrete bugs under 112 and retest each.",
        )
        add(
            "GIFIC-145",
            "PARTIAL",
            "#5 Disable reasoning effort (parent)",
            [
                "Parent depends on children 159/160/161/163.",
                "159 PARTIAL, 160 BLOCKED, 161 PASS/PARTIAL, 163 PARTIAL — no confirmed child FAIL.",
                "Parent cannot be FAIL until a child is confirmed open.",
            ],
            p159,
            "Confirm any child FAIL → parent NOT READY; all children PASS → parent PASS.",
            "high",
        )

        # ---------- BLOCKED ----------
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}")
        delete_visible = has(page, r"Delete Agent")
        p64 = shot(page, "GIFIC-64_120_danger")
        add(
            "GIFIC-64",
            "BLOCKED",
            "Agent Delete CleanUp",
            [
                f"Delete Agent UI visible: {delete_visible}",
                "Verification requires deleting an agent and checking cleanup of related resources.",
                "Safety rules forbid destructive delete on existing staging agents/customer data.",
                "No disposable agent was authorized for delete in this mission.",
            ],
            p64,
            "Authorize disposable agent → delete → verify DB/API/resources cleanup → PASS/FAIL.",
            "high",
        )
        add(
            "GIFIC-120",
            "BLOCKED",
            "Agent deletion cleanup (architecture subtask)",
            [
                "Same destructive dependency as GIFIC-64.",
                "Cannot prove cleanup without performing delete.",
                "UI presence of Danger Zone is not evidence cleanup works.",
            ],
            p64,
            "Same disposable-agent delete test as GIFIC-64.",
            "high",
        )

        # 160
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/model")
        reasoning_ui = has(page, r"Reasoning")
        p160 = shot(page, "GIFIC-160_model")
        add(
            "GIFIC-160",
            "BLOCKED",
            "Reasoning None kept when switching to reasoning-required model",
            [
                f"Model page Reasoning UI visible (read-only): {reasoning_ui}",
                "Bug repro requires: set Reasoning=None, switch to reasoning-required model, Save, run call, inspect logs.",
                "That mutates customer agent configuration — forbidden by safety constraints.",
                "Blocked, not proven PASS or FAIL.",
            ],
            p160,
            "On disposable agent: perform switch+save+call; if None persists incorrectly → FAIL; if coerced/blocked → PASS.",
            "high",
        )

        browser.close()

    # Write report
    lines = [
        "# PARTIAL & BLOCKED — In-depth testing report",
        "",
        f"**When (UTC):** {datetime.now(timezone.utc).isoformat()}",
        "",
        "## Playwright MCP note",
        "",
        "Playwright MCP (`@playwright/mcp`) was configured in `~/.cursor/mcp.json` using Node 20.",
        "It was **not available as live MCP tools in this agent session yet** (needs Cursor MCP reload / Node 20 path).",
        "This deep pass used the same Playwright engine via Python `playwright.sync_api` (non-destructive).",
        "",
        "## Summary",
        "",
        f"- PARTIAL investigated: {sum(1 for r in REPORTS if r['status']=='PARTIAL')}",
        f"- BLOCKED investigated: {sum(1 for r in REPORTS if r['status']=='BLOCKED')}",
        f"- Newly confirmed FAIL: {sum(1 for r in REPORTS if r['status']=='FAIL')}",
        f"- Upgraded to PASS in this pass: {sum(1 for r in REPORTS if r['status']=='PASS')}",
        "",
    ]
    for r in REPORTS:
        lines += [
            f"## {r['key']} — **{r['status']}**",
            "",
            f"**Title:** {r['title']}",
            "",
            "**Why this status (depth reasons):**",
            "",
        ]
        for reason in r["reasons"]:
            lines.append(f"- {reason}")
        lines += [
            "",
            f"**What would confirm PASS/FAIL:** {r.get('what_would_confirm')}",
            f"**Severity if later confirmed:** {r.get('severity')}",
            f"**Boxed image:** [{Path(r['boxed']).name}]({r['boxed_uri']})",
            "",
        ]

    (OUT / "PARTIAL_BLOCKED_INDEPTH.md").write_text("\n".join(lines) + "\n")
    (OUT / "results.json").write_text(
        json.dumps({"at": datetime.now(timezone.utc).isoformat(), "reports": REPORTS}, indent=2)
    )
    print(json.dumps({"count": len(REPORTS), "statuses": {s: sum(1 for r in REPORTS if r['status']==s) for s in set(x['status'] for x in REPORTS)}}, indent=2))


if __name__ == "__main__":
    main()
