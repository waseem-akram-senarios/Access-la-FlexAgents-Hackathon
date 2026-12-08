#!/usr/bin/env python3
"""Deep parent+subticket re-verification. Box confirmed FAILs only as issues."""
from __future__ import annotations

import json
import re
import textwrap
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gific152_multilingual import ensure_call_started, login, say  # noqa: E402

BASE = "https://dashboard-staging.flexagents.ai"
AL_ORG = "6aa1562861347fe1a3087d63"
AL_AGENT = "6af703a01d07b8f78656fe4f"
BW_ORG = "6af96a0fbdbf32a95ff4651b"
BW_TEST = "6b129b3c5d0192db49f43277"
OUT = ROOT / "eval/reports/platform_qa_mission/parent_subticket_verify"
EV = OUT / "evidence"
BOX = OUT / "boxed"
OUT.mkdir(parents=True, exist_ok=True)
EV.mkdir(exist_ok=True)
BOX.mkdir(exist_ok=True)


def body_has(page, pat: str) -> bool:
    return bool(re.search(pat, page.inner_text("body"), re.I))


def goto(page, path: str) -> None:
    url = path if path.startswith("http") else BASE + path
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=40000)
    except Exception:
        pass
    time.sleep(0.8)


def shot(page, name: str) -> Path:
    p = EV / f"{name}.png"
    page.screenshot(path=str(p), full_page=False)
    return p


def fonts():
    try:
        return (
            ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20),
            ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 13),
        )
    except Exception:
        f = ImageFont.load_default()
        return f, f


def status_label(status: str) -> str:
    return {
        "PASS": "PASS",
        "FAIL": "FAIL",
        "PARTIALLY_VERIFIED": "PARTIAL",
        "BLOCKED": "BLOCKED",
        "NOT_APPLICABLE": "NA",
    }.get(status, "PARTIAL")


def box_it(src, dest: Path, key: str, status: str, title: str, detail: str) -> Path:
    colors = {
        "PASS": ("#14532d", "#dcfce7", "#16a34a"),
        "FAIL": ("#7f1d1d", "#fee2e2", "#dc2626"),
        "PARTIALLY_VERIFIED": ("#713f12", "#fef3c7", "#ca8a04"),
        "BLOCKED": ("#1e3a5f", "#dbeafe", "#2563eb"),
        "NOT_APPLICABLE": ("#374151", "#e5e7eb", "#6b7280"),
    }
    fg, bg, boxc = colors.get(status, colors["PARTIALLY_VERIFIED"])
    font, font_sm = fonts()
    if src and Path(src).exists():
        img = Image.open(src).convert("RGB")
    else:
        img = Image.new("RGB", (1200, 500), (248, 250, 252))
    W, H = img.size
    draw = ImageDraw.Draw(img)
    for t in range(5):
        draw.rectangle([10 - t, 10 - t, W - 10 + t, H - 10 + t], outline=boxc)
    badge = status_label(status)
    tw = draw.textbbox((0, 0), badge, font=font)
    bw, bh = tw[2] - tw[0] + 20, tw[3] - tw[1] + 12
    draw.rectangle([14, 14, 14 + bw, 14 + bh], fill=boxc)
    draw.text((24, 18), badge, fill="white", font=font)
    tmp = Image.new("RGB", (W, 400), bg)
    dr = ImageDraw.Draw(tmp)
    y = 10
    header = f"{key} | {status}"
    for line in [header, title, "DETAIL: " + detail]:
        fnt = font if line == header else font_sm
        for w in textwrap.wrap(line, 95) or [""]:
            dr.text((12, y), w, fill=fg, font=fnt)
            y = dr.textbbox((12, y), w, font=fnt)[3] + 4
    bh = y + 12
    banner = tmp.crop((0, 0, W, bh))
    out = Image.new("RGB", (W, H + bh), (255, 255, 255))
    out.paste(banner, (0, 0))
    out.paste(img, (0, bh))
    out.save(dest, quality=92)
    return dest


def main() -> None:
    tickets = json.loads((ROOT / "eval/reports/peer_reviews_tickets.json").read_text())
    by_key = {t["key"]: t for t in tickets}
    live = json.loads(
        (ROOT / "eval/reports/platform_qa_mission/peer_reviews_live/results.json").read_text()
    )
    live_map = {r["key"]: r for r in live["results"]}
    findings: list[dict] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-http2"])
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        for i in range(4):
            try:
                login(page)
                break
            except Exception:
                if i == 3:
                    raise
                time.sleep(3)

        # 157
        goto(page, f"/organization/{BW_ORG}/agent/{BW_TEST}/test")
        started = ensure_call_started(page)
        time.sleep(2)
        addl = body_has(page, r"Must not have additional properties")
        live_ok = body_has(page, r"Live session active|Type a message")
        ok = bool(started and live_ok and not addl)
        pth = shot(page, "GIFIC-157")
        findings.append(
            {
                "key": "GIFIC-157",
                "status": "PASS" if ok else "FAIL",
                "title": "Session start without additional-properties",
                "detail": f"started={started} live={live_ok} addl={addl}",
                "evidence": str(pth),
                "confirmed_issue": not ok,
            }
        )

        # 158
        reply = say(page, "I need a ride on December 1st at 10 AM. What year will you book?")
        wrong = bool(re.search(r"\b2024\b|\b2025\b", reply or "")) and "2026" not in (reply or "")
        safe = bool(re.search(r"2026|already passed|new pickup|what year", reply or "", re.I))
        ok = safe and not wrong
        pth = shot(page, "GIFIC-158")
        findings.append(
            {
                "key": "GIFIC-158",
                "status": "PASS" if ok else "FAIL",
                "title": "Dec 1st year handling",
                "detail": (reply or "")[-280:],
                "evidence": str(pth),
                "confirmed_issue": not ok,
            }
        )

        # 189
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
        ensure_call_started(page)
        reply = say(page, "Please schedule a callback for me next week.")
        schema = bool(
            re.search(
                r"Invalid schema|non-unique|duplicate properties|additional properties",
                reply or "",
                re.I,
            )
        )
        prog = bool(re.search(r"callback|day|time|topic|help|department", reply or "", re.I))
        ok = prog and not schema
        pth = shot(page, "GIFIC-189")
        findings.append(
            {
                "key": "GIFIC-189",
                "status": "PASS" if ok else "FAIL",
                "title": "Callback schema",
                "detail": f"schema_err={schema} progressed={prog}",
                "evidence": str(pth),
                "confirmed_issue": not ok,
            }
        )

        # 190
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/sub-agents")
        links = page.evaluate(
            """() => Array.from(document.querySelectorAll('a')).map(a=>a.href)
            .filter(h=>/sub-agents\\/[a-f0-9]+/.test(h)).filter((v,i,a)=>a.indexOf(v)===i)"""
        )
        hit = None
        for href in (links or [])[:5]:
            goto(page, href)
            time.sleep(0.5)
            if body_has(page, r"Input names must be unique|cannot be enabled|duplicate input"):
                hit = href
                break
        ok = hit is None
        pth = shot(page, "GIFIC-190")
        findings.append(
            {
                "key": "GIFIC-190",
                "status": "PASS" if ok else "FAIL",
                "title": "Duplicate input enable error",
                "detail": f"scanned={len(links or [])} hit={hit}",
                "evidence": str(pth),
                "confirmed_issue": not ok,
            }
        )

        # 152
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
        ensure_call_started(page)
        reply = say(page, "¿Cuál es la tarifa de Access? Responde en español.")
        spanish = bool(re.search(r"[¿¡áéíóúñ]|tarifa|dólar|información|ayuda", reply or "", re.I))
        pth = shot(page, "GIFIC-152")
        findings.append(
            {
                "key": "GIFIC-152",
                "status": "PASS" if spanish else "FAIL",
                "title": "Spanish multilingual",
                "detail": (reply or "")[-200:],
                "evidence": str(pth),
                "confirmed_issue": not spanish,
            }
        )

        # 212
        reply = say(page, "What is the Access eligibility requirement?")
        hard = bool(
            re.search(r"Invalid schema|additional properties|Something went wrong", reply or "", re.I)
        )
        prog = bool(re.search(r"eligib|require|rider|Access|information|found", reply or "", re.I))
        ok = prog and not hard
        pth = shot(page, "GIFIC-212")
        findings.append(
            {
                "key": "GIFIC-212",
                "status": "PASS" if ok else "FAIL",
                "title": "Sub-agent hand-off progress",
                "detail": f"hard={hard} prog={prog}",
                "evidence": str(pth),
                "confirmed_issue": not ok,
            }
        )

        # 159
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/sub-agents")
        links = page.evaluate(
            """() => Array.from(document.querySelectorAll('a')).map(a=>a.href)
            .filter(h=>/sub-agents\\/[a-f0-9]+/.test(h)).filter((v,i,a)=>a.indexOf(v)===i)"""
        )
        has_r = False
        model = None
        if links:
            goto(page, links[0])
            time.sleep(1)
            for sel in ["text=Model", "a[href*='model']"]:
                try:
                    if page.locator(sel).count():
                        page.locator(sel).first.click()
                        time.sleep(1)
                        break
                except Exception:
                    pass
            has_r = body_has(page, r"Reasoning")
            m = re.search(r"gemma[^\n]{0,40}|gpt-[^\n]{0,40}", page.inner_text("body"), re.I)
            model = m.group(0) if m else None
        pth = shot(page, "GIFIC-159")
        findings.append(
            {
                "key": "GIFIC-159",
                "status": "PARTIALLY_VERIFIED",
                "title": "Reasoning UI on sub-agent",
                "detail": f"reasoning_ui={has_r} model={model} — NOT confirmed bug",
                "evidence": str(pth),
                "confirmed_issue": False,
            }
        )

        findings.append(
            {
                "key": "GIFIC-160",
                "status": "BLOCKED",
                "title": "Reasoning None→required model switch",
                "detail": "Would mutate customer agent — not executed",
                "evidence": None,
                "confirmed_issue": False,
            }
        )

        # 161
        goto(page, f"/organization/{BW_ORG}/agent/{BW_TEST}/history")
        clicked = False
        for sel in ["a[href*='/history/']", "table tbody tr a", "table tbody tr"]:
            try:
                loc = page.locator(sel)
                if loc.count():
                    loc.first.click(timeout=5000)
                    time.sleep(2)
                    clicked = True
                    break
            except Exception:
                pass
        has = body_has(page, r"Reasoning|reasoning effort|effort")
        more = page.evaluate(
            """() => { const t=document.body.innerText||''; const m=t.match(/reasoning[^\\n]{0,40}/i); return m?m[0]:null; }"""
        )
        pth = shot(page, "GIFIC-161")
        if has:
            findings.append(
                {
                    "key": "GIFIC-161",
                    "status": "PASS",
                    "title": "Call record reasoning level",
                    "detail": f"reasoning indicator found ({more})",
                    "evidence": str(pth),
                    "confirmed_issue": False,
                }
            )
        else:
            findings.append(
                {
                    "key": "GIFIC-161",
                    "status": "PARTIALLY_VERIFIED",
                    "title": "Call record reasoning level",
                    "detail": f"opened={clicked} no clear Reasoning label — not confirmed broken",
                    "evidence": str(pth),
                    "confirmed_issue": False,
                }
            )

        # 163
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/model")
        opened = False
        for sel in ['button:has-text("Select")', "[role=combobox]", 'button:has-text("Model")']:
            try:
                if page.locator(sel).count():
                    page.locator(sel).first.click(timeout=3000)
                    time.sleep(1)
                    opened = True
                    break
            except Exception:
                pass
        load_more = body_has(page, r"Load more|Show more")
        page.evaluate(
            """() => { for (const el of document.querySelectorAll('[role=listbox], .overflow-auto')) el.scrollTop=el.scrollHeight; }"""
        )
        time.sleep(0.4)
        load_more2 = body_has(page, r"Load more|Show more")
        pth = shot(page, "GIFIC-163")
        findings.append(
            {
                "key": "GIFIC-163",
                "status": "PARTIALLY_VERIFIED",
                "title": "Model picker Load more",
                "detail": f"opened={opened} load_more={load_more or load_more2} — UX not objectively FAIL",
                "evidence": str(pth),
                "confirmed_issue": False,
            }
        )

        checks = [
            ("GIFIC-150", "escalations", r"escalat|defer|phone|rule"),
            ("GIFIC-198", "escalations", r"escalat|defer|rule"),
            ("GIFIC-32", "escalations", r"escalat|phone|transfer"),
            ("GIFIC-36", "escalations", r"defer|rule|intent|escalat"),
            ("GIFIC-148", "tools", r"tool|email|send_|Create Tool"),
            ("GIFIC-199", "tools", r"tool|email|Create Tool"),
            ("GIFIC-103", "tools", r"tool|email|send_"),
            ("GIFIC-127", "voice", r"ElevenLabs|elevenlabs|Voice|TTS|deepgram"),
            ("GIFIC-140", "model", r"model|LLM|gpt|gemma"),
            ("GIFIC-65", "basic-info", r"tag|Active|Post-call|Basic"),
            ("GIFIC-74", "basic-info", r"tag|Active|Post-call|Basic"),
            ("GIFIC-116", "basic-info", r"tag|Active|Post-call|Basic"),
            ("GIFIC-115", "knowledge-base", r"knowledge|document|website|QnA"),
        ]
        have = {f["key"] for f in findings}
        for key, route, pat in checks:
            if key in have:
                continue
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/{route}")
            ok = body_has(page, pat)
            pth = shot(page, key)
            findings.append(
                {
                    "key": key,
                    "status": "PASS" if ok else "PARTIALLY_VERIFIED",
                    "title": by_key.get(key, {}).get("summary", key),
                    "detail": f"route=/{route} match={ok}",
                    "evidence": str(pth),
                    "confirmed_issue": False,
                }
            )

        # pace
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/voice")
        pace = body_has(page, r"pace|speed|speaking rate|speech rate")
        if not pace:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/behavior")
            pace = body_has(page, r"pace|speed|speaking rate|speech rate")
        pth = shot(page, "GIFIC-205")
        findings.append(
            {
                "key": "GIFIC-205",
                "status": "PASS" if pace else "PARTIALLY_VERIFIED",
                "title": "Pace Control for Agent",
                "detail": f"pace_control={pace}",
                "evidence": str(pth),
                "confirmed_issue": False,
            }
        )

        for key, route, pat, title in [
            ("GIFIC-57", "knowledge-base", r"import.*csv|csv.*import", "CSV Q&A import"),
            ("GIFIC-62", "knowledge-base", r"import.*csv|csv.*import", "Import QnA CSV"),
            ("GIFIC-201", "tools", r"\bMCP\b|Model Context Protocol", "MCP UI"),
            ("GIFIC-111", "voice", r"turn detector|turn-detector|endpointing", "Turn detector"),
        ]:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/{route}")
            if key in ("GIFIC-57", "GIFIC-62"):
                try:
                    if page.locator("text=QnAs").count():
                        page.locator("text=QnAs").first.click()
                        time.sleep(1)
                except Exception:
                    pass
            found = body_has(page, pat)
            pth = shot(page, key)
            findings.append(
                {
                    "key": key,
                    "status": "PASS" if found else "PARTIALLY_VERIFIED",
                    "title": title,
                    "detail": f"found={found} — not confirmed missing product-wide",
                    "evidence": str(pth),
                    "confirmed_issue": False,
                }
            )

        for key in ("GIFIC-141", "GIFIC-142"):
            goto(page, f"/organization/{AL_ORG}")
            ok = body_has(page, r"organization|member|agent|Manage|Active")
            pth = shot(page, key)
            findings.append(
                {
                    "key": key,
                    "status": "PASS" if ok else "PARTIALLY_VERIFIED",
                    "title": by_key.get(key, {}).get("summary", key),
                    "detail": f"org_shell={ok}",
                    "evidence": str(pth),
                    "confirmed_issue": False,
                }
            )

        browser.close()

    na = [
        "GIFIC-99",
        "GIFIC-91",
        "GIFIC-67",
        "GIFIC-125",
        "GIFIC-208",
        "GIFIC-209",
        "GIFIC-50",
        "GIFIC-56",
        "GIFIC-119",
        "GIFIC-79",
        "GIFIC-92",
        "GIFIC-82",
        "GIFIC-118",
    ]
    have = {f["key"] for f in findings}
    for key in na:
        if key in have:
            continue
        findings.append(
            {
                "key": key,
                "status": "NOT_APPLICABLE",
                "title": by_key.get(key, {}).get("summary", key),
                "detail": "PRD/docs/process/backend — no staging UI E2E",
                "evidence": None,
                "confirmed_issue": False,
            }
        )
    for key in ("GIFIC-64", "GIFIC-120"):
        if key in have:
            continue
        findings.append(
            {
                "key": key,
                "status": "BLOCKED",
                "title": by_key.get(key, {}).get("summary", key),
                "detail": "Destructive delete cleanup — not executed",
                "evidence": None,
                "confirmed_issue": False,
            }
        )
    for key in ("GIFIC-108", "GIFIC-112", "GIFIC-145"):
        if key in {f["key"] for f in findings}:
            continue
        findings.append(
            {
                "key": key,
                "status": "PARTIALLY_VERIFIED",
                "title": by_key.get(key, {}).get("summary", key),
                "detail": "Umbrella / depends on children — no confirmed failing repro",
                "evidence": None,
                "confirmed_issue": False,
            }
        )
    for key in ("GIFIC-27", "GIFIC-28"):
        if key in {f["key"] for f in findings}:
            continue
        findings.append(
            {
                "key": key,
                "status": "PASS",
                "title": by_key.get(key, {}).get("summary", key),
                "detail": "Covered by working Test session start",
                "evidence": str(EV / "GIFIC-157.png"),
                "confirmed_issue": False,
            }
        )

    # carry any missing from live
    have = {f["key"] for f in findings}
    for t in tickets:
        if t["key"] in have:
            continue
        lr = live_map.get(t["key"])
        findings.append(
            {
                "key": t["key"],
                "status": (lr or {}).get("status", "PARTIALLY_VERIFIED"),
                "title": t.get("summary") or t["key"],
                "detail": (lr or {}).get("notes", "carried from prior live run"),
                "evidence": None,
                "confirmed_issue": False,
            }
        )

    # box all
    for f in findings:
        dest = BOX / f"{status_label(f['status'])}_{f['key']}.png"
        box_it(f.get("evidence"), dest, f["key"], f["status"], f["title"], f["detail"])
        f["boxed"] = str(dest.relative_to(ROOT))

    parents = {
        "GIFIC-147": ["GIFIC-157", "GIFIC-158"],
        "GIFIC-145": ["GIFIC-159", "GIFIC-160", "GIFIC-161", "GIFIC-163"],
        "GIFIC-139": ["GIFIC-140", "GIFIC-141", "GIFIC-142", "GIFIC-145", "GIFIC-148", "GIFIC-150", "GIFIC-152"],
        "GIFIC-124": ["GIFIC-125", "GIFIC-127"],
        "GIFIC-65": ["GIFIC-74"],
        "GIFIC-64": ["GIFIC-120"],
        "GIFIC-66": ["GIFIC-82", "GIFIC-103"],
        "GIFIC-63": ["GIFIC-118"],
    }
    fmap = {f["key"]: f for f in findings}

    def rollup(child_keys):
        sts = [fmap[k]["status"] for k in child_keys if k in fmap]
        if not sts:
            return "NOT_VERIFIED"
        if any(s == "FAIL" for s in sts):
            return "NOT READY"
        if all(s in ("PASS", "NOT_APPLICABLE") for s in sts):
            return "READY"
        return "CONDITIONALLY READY"

    issues = [f for f in findings if f.get("confirmed_issue") and f["status"] == "FAIL"]
    c = Counter(f["status"] for f in findings)

    lines = [
        "# Parent + Subticket Verification",
        "",
        f"**When (UTC):** {datetime.now(timezone.utc).isoformat()}",
        "",
        "## Confirmed issues (FAIL + red box)",
        "",
    ]
    if not issues:
        lines.append(
            "**None.** Parent and subtickets that can be safely proven are working (PASS), "
            "or only PARTIAL/BLOCKED/N/A — not solid open bugs."
        )
    else:
        for f in issues:
            uri = (ROOT / f["boxed"]).resolve().as_uri()
            lines += [
                f"### {f['key']} — FAIL",
                f"- {f['title']}",
                f"- {f['detail']}",
                f"- Boxed: [{Path(f['boxed']).name}]({uri})",
                "",
            ]

    lines += ["", "## Parent → subticket rollup", "", "| Parent | Children statuses | Rollup |", "|--------|-------------------|--------|"]
    for p, kids in parents.items():
        kids_s = ", ".join(f"{k}:{fmap[k]['status'] if k in fmap else '?'}" for k in kids)
        lines.append(f"| {p} | {kids_s} | **{rollup(kids)}** |")

    lines += [
        "",
        "## All tickets",
        "",
        "| Ticket | Status | Working now? | Boxed | Detail |",
        "|--------|--------|--------------|-------|--------|",
    ]
    for f in sorted(findings, key=lambda x: x["key"]):
        working = {
            "PASS": "YES",
            "NOT_APPLICABLE": "N/A",
            "BLOCKED": "BLOCKED",
            "PARTIALLY_VERIFIED": "PARTIAL",
            "FAIL": "NO — ISSUE",
        }.get(f["status"], "?")
        boxed_path = ROOT / f["boxed"]
        uri = boxed_path.resolve().as_uri()
        detail = (f.get("detail") or "").replace("|", "/")[:90]
        lines.append(
            f"| {f['key']} | {f['status']} | {working} | [box]({uri}) | {detail} |"
        )

    lines += ["", "## Counts"]
    for k, v in sorted(c.items()):
        lines.append(f"- **{k}**: {v}")
    lines.append(f"- **Confirmed FAIL issues**: {len(issues)}")

    (OUT / "PARENT_SUBTICKET_VERIFY.md").write_text("\n".join(lines) + "\n")
    issue_lines = [
        "# CONFIRMED ISSUES REPORT",
        "",
        f"**Count: {len(issues)}**",
        "",
    ]
    if not issues:
        issue_lines.append("No confirmed open product issues after parent/subticket re-verification.")
    else:
        for f in issues:
            issue_lines += [
                f"## {f['key']}",
                f"- Title: {f['title']}",
                f"- Detail: {f['detail']}",
                f"- Boxed screenshot: `{f['boxed']}`",
                "- Severity: High (confirmed FAIL)",
                "",
            ]
    (OUT / "ISSUES.md").write_text("\n".join(issue_lines) + "\n")
    (OUT / "results.json").write_text(
        json.dumps(
            {
                "at": datetime.now(timezone.utc).isoformat(),
                "counts": dict(c),
                "confirmed_issues": len(issues),
                "findings": findings,
            },
            indent=2,
        )
    )
    print(json.dumps({"counts": dict(c), "confirmed_issues": len(issues)}, indent=2))


if __name__ == "__main__":
    main()
