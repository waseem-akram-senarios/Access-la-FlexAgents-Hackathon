#!/usr/bin/env python3
"""Regenerate Senior QA evidence with strong PASS/FAIL bounding boxes + Session ID on every case."""
from __future__ import annotations

import json
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "eval/reports/gific223_senior_qa"
EV, BOX = OUT / "evidence", OUT / "boxed"
DESK = Path("/home/senarios/Desktop/GIFIC223_senior_qa")
RESULTS = OUT / "results.json"

COLORS = {
    "PASS": {
        "fg": "#14532d",
        "bg": "#dcfce7",
        "box": "#16a34a",
        "banner": "#15803d",
        "label": "PASS — BOUNDING BOX = VERIFIED AREA",
    },
    "FAIL": {
        "fg": "#7f1d1d",
        "bg": "#fee2e2",
        "box": "#dc2626",
        "banner": "#b91c1c",
        "label": "FAIL — BOUNDING BOX = DEFECT AREA / EVIDENCE",
    },
    "BLOCKED": {
        "fg": "#1e3a5f",
        "bg": "#dbeafe",
        "box": "#2563eb",
        "banner": "#1d4ed8",
        "label": "BLOCKED — BOUNDING BOX = BLOCKED SURFACE",
    },
}


def fonts(scale: int):
    return (
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 26 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 28 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 14 * scale),
    )


def wrap(dr, text, x, y, font, fill, max_w, gap):
    avg = max(7, font.size // 2)
    width_chars = max(40, max_w // avg)
    for line in textwrap.wrap(str(text), width_chars) or [""]:
        dr.text((x, y), line, fill=fill, font=font)
        y = dr.textbbox((x, y), line, font=font)[3] + gap
    return y


def draw_bounding_box(img: Image.Image, color: str, thickness: int, label: str, font) -> Image.Image:
    """Draw a thick colored bounding box around the full screenshot + corner tags."""
    framed = img.copy()
    d = ImageDraw.Draw(framed)
    W, H = framed.size
    for t in range(thickness):
        d.rectangle([t, t, W - 1 - t, H - 1 - t], outline=color)
    # Inner second ring
    inset = thickness + 4
    for t in range(3):
        d.rectangle([inset + t, inset + t, W - 1 - inset - t, H - 1 - inset - t], outline=color)

    # Corner brackets (extra visual bounding)
    L = min(80, W // 8, H // 8)
    tw = thickness + 2
    # TL
    d.rectangle([inset, inset, inset + L, inset + tw], fill=color)
    d.rectangle([inset, inset, inset + tw, inset + L], fill=color)
    # TR
    d.rectangle([W - inset - L, inset, W - inset, inset + tw], fill=color)
    d.rectangle([W - inset - tw, inset, W - inset, inset + L], fill=color)
    # BL
    d.rectangle([inset, H - inset - tw, inset + L, H - inset], fill=color)
    d.rectangle([inset, H - inset - L, inset + tw, H - inset], fill=color)
    # BR
    d.rectangle([W - inset - L, H - inset - tw, W - inset, H - inset], fill=color)
    d.rectangle([W - inset - tw, H - inset - L, W - inset, H - inset], fill=color)

    # Top status strip on screenshot
    strip_h = max(42, thickness * 4)
    d.rectangle([0, 0, W, strip_h], fill=color)
    d.text((16, 10), label, fill="white", font=font)
    return framed


def rebuild(case: dict, suite_sid: str) -> Path:
    status = case["status"]
    key = case["test_case_id"]
    pal = COLORS[status]
    src = EV / f"{key}.png"
    img = Image.open(src).convert("RGB") if src.exists() else Image.new("RGB", (1600, 900), (241, 245, 249))
    W, H = img.size
    scale = 2 if W >= 1800 else 1
    font_title, font_h, font_body, font_badge, font_small = fonts(scale)

    # Ensure every case has a Session ID
    sid = case.get("session_id") or "—"
    if sid in ("—", "", None, "n/a", "N/A"):
        sid = suite_sid
        case["session_id"] = sid
        case["session_id_note"] = "Suite Session ID (no separate call SID for this case)"
    else:
        case["session_id_note"] = "Call / Conversation Session ID"

    thickness = 14 * scale
    framed = draw_bounding_box(
        img,
        pal["box"],
        thickness,
        f"{status}  |  {key}  |  Session ID: {sid}",
        font_small,
    )

    # Build explanation panel
    panel_w = W
    tmp = Image.new("RGB", (panel_w, 4200 * scale), pal["bg"])
    dr = ImageDraw.Draw(tmp)
    pad = 20 * scale
    max_w = panel_w - 2 * pad
    y = 18 * scale

    # Top banner
    dr.rectangle([0, 0, panel_w, 70 * scale], fill=pal["banner"])
    dr.text((pad, 18 * scale), f"{status}  ·  {case['jira']}  ·  {key}", fill="white", font=font_title)
    y = 86 * scale

    y = wrap(dr, case["feature"], pad, y, font_h, "#0f172a", max_w, 8 * scale)

    # Session ID highlight box
    sid_box_text = f"SESSION ID: {sid}"
    note = case.get("session_id_note", "")
    tb = dr.textbbox((pad, y), sid_box_text, font=font_h)
    dr.rectangle([pad - 6, y - 6, panel_w - pad + 6, tb[3] + 28 * scale], fill="#fde68a", outline="#ca8a04", width=3 * scale)
    dr.text((pad, y), sid_box_text, fill="#0f172a", font=font_h)
    y = tb[3] + 8 * scale
    y = wrap(dr, note, pad, y, font_body, "#713f12", max_w, 4 * scale)
    y += 14 * scale

    # Result box
    dr.rectangle([pad - 6, y - 4, panel_w - pad + 6, y + 40 * scale], fill=pal["box"])
    dr.text((pad + 8, y + 6 * scale), COLORS[status]["label"], fill="white", font=font_h)
    y += 52 * scale

    for heading, text in (
        ("PRIORITY / CATEGORY", f"{case.get('priority')} · {case.get('category')}"),
        ("EXPECTED", case.get("expected")),
        ("STEPS", case.get("steps")),
        ("ACTUAL", case.get("actual")),
        (f"WHY {status}", case.get("why") or case.get("actual")),
        ("SEVERITY / ACTION", f"{case.get('severity') or 'n/a'} — {case.get('action') or 'n/a'}"),
        ("CONSOLE / API", f"Console: {case.get('console_errors') or 'none'} | API: {case.get('api_errors') or 'none'}"),
    ):
        y = wrap(dr, heading, pad, y, font_h, pal["fg"], max_w, 4 * scale)
        y = wrap(dr, text, pad, y, font_body, "#0f172a", max_w, 4 * scale)
        y += 10 * scale

    panel_h = min(y + 16 * scale, 1600 * scale)
    out = Image.new("RGB", (W, int(panel_h) + framed.size[1] + 24 * scale), (255, 255, 255))
    out.paste(tmp.crop((0, 0, W, int(panel_h))), (0, 0))

    # Screenshot section title
    d2 = ImageDraw.Draw(out)
    shot_y = int(panel_h) + 4 * scale
    d2.rectangle([0, shot_y, W, shot_y + 36 * scale], fill=pal["box"])
    d2.text(
        (pad, shot_y + 6 * scale),
        f"SCREENSHOT WITH {status} BOUNDING BOX  ·  Session ID: {sid}",
        fill="white",
        font=font_h,
    )
    out.paste(framed, (0, shot_y + 36 * scale))

    # Huge badge overlay top-left of full composition
    badge_w, badge_h = 220 * scale, 64 * scale
    d2.rectangle([16 * scale, 16 * scale, 16 * scale + badge_w, 16 * scale + badge_h], fill=pal["box"])
    d2.text((28 * scale, 28 * scale), status, fill="white", font=font_badge)

    for old in DESK.glob(f"*_{key}.png"):
        try:
            old.unlink()
        except Exception:
            pass
    dest_box = BOX / f"{status}_{key}.png"
    dest_desk = DESK / f"{status}_{key}.png"
    BOX.mkdir(parents=True, exist_ok=True)
    DESK.mkdir(parents=True, exist_ok=True)
    out.save(dest_box, quality=95)
    out.save(dest_desk, quality=95)
    case["evidence"] = str(dest_desk.resolve())
    case["image_link"] = dest_desk.resolve().as_uri()
    return dest_desk


def write_html(data: dict):
    cases = [data["cases"][f"QA-F7-{i:02d}"] for i in range(1, 13)]
    counts = {s: sum(1 for c in cases if c["status"] == s) for s in ("PASS", "FAIL", "BLOCKED")}
    parts = [
        "<!DOCTYPE html><html><head><meta charset=utf-8><title>GIFIC-223 Evidence — Bounding Boxes + Session ID</title>",
        "<style>body{margin:0;background:#f1f5f9;font-family:system-ui}.wrap{max-width:1200px;margin:0 auto;padding:28px}",
        ".hero{background:#0f172a;color:#fff;padding:24px;border-radius:14px}",
        "table{width:100%;border-collapse:collapse;background:#fff;margin:16px 0}th,td{padding:10px;border-bottom:1px solid #e2e8f0;text-align:left;font-size:13px;vertical-align:top}th{background:#e2e8f0}",
        ".pass{color:#16a34a;font-weight:800}.fail{color:#dc2626;font-weight:800}.blocked{color:#2563eb;font-weight:800}",
        "article{margin:22px 0;background:#fff;border-radius:14px;overflow:hidden}",
        "header{padding:14px 16px;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}",
        ".sid{display:inline-block;background:#fde68a;color:#0f172a;padding:8px 12px;border-radius:8px;font-weight:800;margin:8px 0}",
        "img{max-width:100%;border-radius:0 0 12px 12px;display:block}",
        "a.code{background:#334155;color:#e2e8f0;padding:2px 8px;border-radius:6px;word-break:break-all}</style></head><body><div class=wrap>",
        "<div class=hero><h1 style='margin:0 0 8px'>GIFIC-223 — Bounding-box evidence + Session ID per case</h1>",
        f"<p>PASS {counts['PASS']} · FAIL {counts['FAIL']} · BLOCKED {counts['BLOCKED']}<br>",
        f"Suite Session ID: <code>{data.get('suite_session_id')}</code></p>",
        "<p>Green box = PASS · Red box = FAIL · Blue box = BLOCKED. Every image includes Session ID.</p></div>",
        "<table><tr><th>ID</th><th>Status</th><th>Session ID</th><th>Feature</th><th>Image</th></tr>",
    ]
    for c in cases:
        cls = {"PASS": "pass", "FAIL": "fail", "BLOCKED": "blocked"}[c["status"]]
        name = Path(c["evidence"]).name
        border = {"PASS": "#16a34a", "FAIL": "#dc2626", "BLOCKED": "#2563eb"}[c["status"]]
        bg = {"PASS": "#dcfce7", "FAIL": "#fee2e2", "BLOCKED": "#dbeafe"}[c["status"]]
        parts.append(
            f"<tr><td>{c['test_case_id']}</td><td class={cls}>{c['status']}</td>"
            f"<td><code>{c['session_id']}</code></td><td>{c['feature']}</td>"
            f"<td><a href='{c['image_link']}'>{name}</a></td></tr>"
        )
    parts.append("</table><h2>Cases with bounding-box images</h2>")
    for c in cases:
        border = {"PASS": "#16a34a", "FAIL": "#dc2626", "BLOCKED": "#2563eb"}[c["status"]]
        bg = {"PASS": "#dcfce7", "FAIL": "#fee2e2", "BLOCKED": "#dbeafe"}[c["status"]]
        fg = {"PASS": "#14532d", "FAIL": "#7f1d1d", "BLOCKED": "#1e3a5f"}[c["status"]]
        name = Path(c["evidence"]).name
        parts.append(
            f"<article style='border:4px solid {border}'>"
            f"<header style='background:{bg};color:{fg}'>"
            f"<div><div style='font:800 12px system-ui;opacity:.8'>{c['jira']} · {c['priority']} · {c['category']}</div>"
            f"<h2 style='margin:4px 0 0'>{c['test_case_id']} — {c['feature']}</h2></div>"
            f"<div style='background:{border};color:#fff;padding:10px 16px;border-radius:999px;font:800 16px system-ui'>{c['status']}</div>"
            f"</header><div style='padding:16px'>"
            f"<div class=sid>SESSION ID: {c['session_id']}</div>"
            f"<div style='font-size:12px;color:#713f12;margin-bottom:10px'>{c.get('session_id_note','')}</div>"
            f"<p><b>Expected:</b> {c.get('expected')}<br><b>Actual:</b> {c.get('actual')}<br><b>Why:</b> {c.get('why')}</p>"
            f"<p><a class=code href='{c['image_link']}'>{c['image_link']}</a></p>"
            f"</div><img src='{name}' alt='{c['test_case_id']} {c['status']}'/></article>"
        )
    parts.append("</div></body></html>")
    html = "\n".join(parts)
    (DESK / "BOUNDING_BOX_REPORT.html").write_text(html)
    (OUT / "BOUNDING_BOX_REPORT.html").write_text(html)
    (DESK / "SENIOR_QA_REPORT.html").write_text(html)
    (OUT / "SENIOR_QA_REPORT.html").write_text(html)


def main():
    data = json.loads(RESULTS.read_text())
    suite_sid = (data.get("session_ids") or ["UNKNOWN"])[-1]
    data["suite_session_id"] = suite_sid
    for i in range(1, 13):
        key = f"QA-F7-{i:02d}"
        case = data["cases"][key]
        path = rebuild(case, suite_sid)
        print(f"{key} {case['status']} SID={case['session_id']} -> {path.name}")
    RESULTS.write_text(json.dumps(data, indent=2))
    write_html(data)
    print("REPORT", (DESK / "BOUNDING_BOX_REPORT.html").resolve().as_uri())


if __name__ == "__main__":
    main()
