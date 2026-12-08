#!/usr/bin/env python3
"""Build easy PARTIAL/BLOCKED images from latest live Peer Reviews evidence."""
from __future__ import annotations

import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
LIVE_EV = ROOT / "eval/reports/platform_qa_mission/peer_reviews_live/evidence"
FALLBACK_EV = ROOT / "eval/reports/platform_qa_mission/partial_blocked_indepth/evidence"
OUT = ROOT / "eval/reports/platform_qa_mission/partial_blocked_indepth/boxed"
MD = ROOT / "eval/reports/platform_qa_mission/partial_blocked_indepth/PARTIAL_BLOCKED_WITH_IMAGES.md"
OUT.mkdir(parents=True, exist_ok=True)

ITEMS = [
    {
        "status": "PARTIAL",
        "key": "GIFIC-57",
        "title": "CSV import button is missing",
        "whats_wrong": "Knowledge base only shows + Add Website and Filter. There is NO Import CSV button.",
        "look_for": "Orange box = where Import CSV should appear.",
        "live": "GIFIC-57.png",
        "fallback": "GIFIC-57_62_qna.png",
        "hotspots": [(0.58, 0.52, 0.88, 0.60, "MISSING: Import CSV button")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-62",
        "title": "Import QnA button is missing",
        "whats_wrong": "No Import QnA / Upload CSV control on Knowledge base tabs for this agent.",
        "look_for": "Orange box = where Import QnA should appear.",
        "live": "GIFIC-62.png",
        "fallback": "GIFIC-57_62_qna.png",
        "hotspots": [(0.58, 0.52, 0.88, 0.60, "MISSING: Import QnA button")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-111",
        "title": "Turn detector setting not found",
        "whats_wrong": "Voice/config pages checked. No Turn detector / Endpointing / VAD setting found.",
        "look_for": "Orange box = config area searched.",
        "live": "GIFIC-111.png",
        "fallback": "GIFIC-111_voice.png",
        "hotspots": [(0.22, 0.26, 0.96, 0.90, "MISSING: Turn detector setting")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-201",
        "title": "MCP settings not found",
        "whats_wrong": "No MCP section found on Tools / related pages in this live run.",
        "look_for": "Orange box = page checked; MCP missing.",
        "live": "GIFIC-201.png",
        "fallback": "GIFIC-201_tools.png",
        "hotspots": [(0.22, 0.16, 0.96, 0.55, "MISSING: MCP section")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-159",
        "title": "Reasoning control visible — unclear if wrong",
        "whats_wrong": "Reasoning UI is shown (model gemma-4-31b-it). Not proven that model is non-reasoning.",
        "look_for": "Orange box = Reasoning Level control.",
        "live": "GIFIC-159.png",
        "fallback": "GIFIC-159_subagent.png",
        "hotspots": [(0.22, 0.40, 0.78, 0.58, "Reasoning UI shown here")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-161",
        "title": "Need a reasoning call to finish check",
        "whats_wrong": "Could not open a call detail that proves reasoning level is missing from history.",
        "look_for": "Orange box = history area.",
        "live": "GIFIC-161.png",
        "fallback": "GIFIC-161_history.png",
        "hotspots": [(0.22, 0.28, 0.97, 0.92, "Need a reasoning call detail")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-163",
        "title": "Model list Load more hard to reach",
        "whats_wrong": "Load more was not visible/reachable clearly in the model picker.",
        "look_for": "Orange box = model picker area.",
        "live": "GIFIC-163.png",
        "fallback": "GIFIC-163_picker.png",
        "hotspots": [(0.22, 0.28, 0.72, 0.42, "Hard to reach: Load more")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-108",
        "title": "Umbrella ticket — no single failing case",
        "whats_wrong": "Sub-agents list loads. Ticket has many checks; no one failing case proven.",
        "look_for": "Orange box = sub-agents list.",
        "live": "GIFIC-108.png",
        "fallback": "GIFIC-108_112.png",
        "hotspots": [(0.22, 0.30, 0.97, 0.88, "Needs separate test cases")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-112",
        "title": "Subagent fixes umbrella — leftovers unclear",
        "whats_wrong": "Related checks passed earlier. Leftover bugs not listed, so stays PARTIAL.",
        "look_for": "Orange box = sub-agents list.",
        "live": "GIFIC-112.png",
        "fallback": "GIFIC-108_112.png",
        "hotspots": [(0.22, 0.30, 0.97, 0.88, "List leftover bugs to retest")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-145",
        "title": "Parent ticket waiting on children",
        "whats_wrong": "Children 159/160/161/163 are PARTIAL or BLOCKED. No child FAIL → parent not FAIL.",
        "look_for": "Orange box = Reasoning settings.",
        "live": "GIFIC-145.png",
        "fallback": "GIFIC-160_model.png",
        "hotspots": [(0.22, 0.40, 0.80, 0.58, "Parent waits on child tickets")],
    },
    {
        "status": "BLOCKED",
        "key": "GIFIC-64",
        "title": "Cannot delete agent to prove cleanup",
        "whats_wrong": "Delete Agent exists, but deleting Access LA / customer agent is not allowed.",
        "look_for": "Blue sticker = stopped on purpose.",
        "live": "GIFIC-64.png",
        "fallback": "GIFIC-64_120_danger.png",
        "hotspots": [(0.55, 0.12, 0.88, 0.20, "BLOCKED: do not Delete this agent")],
        "sticker": "WE DID NOT DELETE\n(safety rule)",
    },
    {
        "status": "BLOCKED",
        "key": "GIFIC-120",
        "title": "Same delete test as GIFIC-64",
        "whats_wrong": "Cleanup after delete cannot be proven without actually deleting an agent.",
        "look_for": "Blue sticker = same delete safety block.",
        "live": "GIFIC-120.png",
        "fallback": "GIFIC-64_120_danger.png",
        "hotspots": [(0.55, 0.12, 0.88, 0.20, "BLOCKED: needs disposable delete")],
        "sticker": "WE DID NOT DELETE\n(same as GIFIC-64)",
    },
    {
        "status": "BLOCKED",
        "key": "GIFIC-160",
        "title": "Cannot Save model / reasoning change",
        "whats_wrong": "Would need to change model/reasoning and Save on customer agent — blocked.",
        "look_for": "Blue box = settings we must not Save.",
        "live": "GIFIC-160.png",
        "fallback": "GIFIC-160_model.png",
        "hotspots": [(0.22, 0.40, 0.80, 0.72, "BLOCKED: do not Save changes here")],
        "sticker": "READ ONLY\n(no Save)",
    },
]


def fonts():
    try:
        return {
            "title": ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 28),
            "body": ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 17),
            "badge": ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20),
            "label": ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 16),
            "sticker": ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22),
        }
    except Exception:
        f = ImageFont.load_default()
        return {k: f for k in ("title", "body", "badge", "label", "sticker")}


def draw_label(draw, x, y, text, fill, font, pad=8):
    tb = draw.textbbox((0, 0), text, font=font)
    tw, th = tb[2] - tb[0] + pad * 2, tb[3] - tb[1] + pad * 2
    W = draw.im.size[0]
    x = max(6, min(x, W - tw - 6))
    y = max(6, y)
    draw.rectangle([x, y, x + tw, y + th], fill=fill)
    draw.text((x + pad, y + pad - 1), text, fill="white", font=font)


def draw_hotspot(draw, box, label, color, font):
    x0, y0, x1, y1 = box
    for t in range(5):
        draw.rectangle([x0 - t, y0 - t, x1 + t, y1 + t], outline=color)
    c = 18
    for a, b, dx, dy in [(x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)]:
        draw.line([(a, b), (a + dx * c, b)], fill=color, width=5)
        draw.line([(a, b), (a, b + dy * c)], fill=color, width=5)
    ly = y0 - 40
    if ly < 8:
        ly = y1 + 8
    draw_label(draw, x0, ly, label, color, font)


def draw_sticker(draw, text, color, font, W):
    lines = text.split("\n")
    pad = 14
    widths, heights = [], []
    for line in lines:
        tb = draw.textbbox((0, 0), line, font=font)
        widths.append(tb[2] - tb[0])
        heights.append(tb[3] - tb[1])
    tw = max(widths) + pad * 2
    th = sum(heights) + 8 * (len(lines) - 1) + pad * 2
    x, y = W - tw - 24, 70
    draw.rectangle([x, y, x + tw, y + th], fill=color)
    draw.rectangle([x + 3, y + 3, x + tw - 3, y + th - 3], outline="white", width=2)
    cy = y + pad
    for i, line in enumerate(lines):
        draw.text((x + pad, cy), line, fill="white", font=font)
        cy += heights[i] + 8


def resolve_src(item):
    live = LIVE_EV / item["live"]
    if live.exists():
        return live
    fb = FALLBACK_EV / item["fallback"]
    if fb.exists():
        return fb
    return None


def build(item):
    status = item["status"]
    palette = {
        "PARTIAL": ("#7c2d12", "#fff7ed", "#ea580c"),
        "BLOCKED": ("#1e3a8a", "#eff6ff", "#2563eb"),
    }
    fg, bg, accent = palette[status]
    F = fonts()
    src = resolve_src(item)
    if src is None:
        shot = Image.new("RGB", (1280, 720), (248, 250, 252))
        ImageDraw.Draw(shot).text((40, 40), f"No screenshot for {item['key']}", fill=fg, font=F["title"])
    else:
        shot = Image.open(src).convert("RGB")

    base = shot.copy()
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    W, H = base.size
    r, g, b = tuple(int(accent.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))
    for x0, y0, x1, y1, _ in item["hotspots"]:
        od.rectangle((int(x0 * W), int(y0 * H), int(x1 * W), int(y1 * H)), fill=(r, g, b, 55))
    shot = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(shot)
    for x0, y0, x1, y1, label in item["hotspots"]:
        draw_hotspot(draw, (int(x0 * W), int(y0 * H), int(x1 * W), int(y1 * H)), label, accent, F["label"])
    if item.get("sticker"):
        draw_sticker(draw, item["sticker"], accent, F["sticker"], W)
    for t in range(7):
        draw.rectangle([3 - t, 3 - t, W - 3 + t, H - 3 + t], outline=accent)
    draw_label(draw, 16, 16, status, accent, F["badge"], pad=10)

    lines = [
        (f"{item['key']}  —  {item['title']}", F["title"]),
        ("", F["body"]),
        (f"What is wrong: {item['whats_wrong']}", F["body"]),
        (f"Where to look: {item['look_for']}", F["body"]),
    ]
    tmp = Image.new("RGB", (W, 360), bg)
    dr = ImageDraw.Draw(tmp)
    y = 18
    wrap = max(36, W // 10)
    for text, font in lines:
        if not text:
            y += 8
            continue
        for part in textwrap.wrap(text, wrap) or [""]:
            dr.text((18, y), part, fill=fg, font=font)
            y = dr.textbbox((18, y), part, font=font)[3] + 7
    banner = tmp.crop((0, 0, W, y + 16))
    out = Image.new("RGB", (W, H + banner.size[1]), (255, 255, 255))
    out.paste(banner, (0, 0))
    out.paste(shot, (0, banner.size[1]))
    dest = OUT / f"{status}_{item['key']}.png"
    out.save(dest, quality=95)
    return dest


def main():
    built = []
    for item in ITEMS:
        dest = build(item)
        built.append((item, dest))
        print("updated", dest.name)

    lines = [
        "# PARTIAL & BLOCKED — images + details",
        "",
        "From the latest headed Peer Reviews live run. Orange = PARTIAL. Blue = BLOCKED.",
        "",
        "## PARTIAL (10)",
        "",
    ]
    for item, dest in built:
        if item["status"] != "PARTIAL":
            continue
        uri = dest.resolve().as_uri()
        lines += [
            f"### {item['key']} — {item['title']}",
            "",
            f"- **Status:** PARTIAL",
            f"- **What is wrong:** {item['whats_wrong']}",
            f"- **Where to look:** {item['look_for']}",
            f"- **Image:** [{dest.name}]({uri})",
            "",
            f"![{item['key']}]({uri})",
            "",
        ]
    lines += ["## BLOCKED (3)", ""]
    for item, dest in built:
        if item["status"] != "BLOCKED":
            continue
        uri = dest.resolve().as_uri()
        lines += [
            f"### {item['key']} — {item['title']}",
            "",
            f"- **Status:** BLOCKED",
            f"- **What is wrong:** {item['whats_wrong']}",
            f"- **Where to look:** {item['look_for']}",
            f"- **Image:** [{dest.name}]({uri})",
            "",
            f"![{item['key']}]({uri})",
            "",
        ]
    MD.write_text("\n".join(lines))
    print("wrote", MD)


if __name__ == "__main__":
    main()
