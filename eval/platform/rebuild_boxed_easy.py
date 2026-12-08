#!/usr/bin/env python3
"""Rebuild PARTIAL/BLOCKED images: big plain-language labels + clear hotspot boxes."""
from __future__ import annotations

import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
EV = ROOT / "eval/reports/platform_qa_mission/partial_blocked_indepth/evidence"
BOX = ROOT / "eval/reports/platform_qa_mission/partial_blocked_indepth/boxed"
BOX.mkdir(parents=True, exist_ok=True)

# hotspot fractions of screenshot: (x0,y0,x1,y1, short label on box)
ITEMS = [
    {
        "status": "PARTIAL",
        "key": "GIFIC-57",
        "title": "CSV import button is missing",
        "whats_wrong": "Knowledge base only shows + Add Website and Filter. There is NO Import CSV button.",
        "look_for": "Orange box = where Import CSV should appear (next to Add Website).",
        "evidence": "GIFIC-57_62_qna.png",
        "hotspots": [(0.58, 0.52, 0.88, 0.60, "MISSING: Import CSV button")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-62",
        "title": "Import QnA button is missing",
        "whats_wrong": "On Knowledge base tabs (Websites / Documents / QnAs) there is NO Import QnA button.",
        "look_for": "Orange box = where Import QnA should appear.",
        "evidence": "GIFIC-57_62_qna.png",
        "hotspots": [(0.58, 0.52, 0.88, 0.60, "MISSING: Import QnA button")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-111",
        "title": "Turn detector setting not found",
        "whats_wrong": "Searched Voice and other config pages. No Turn detector / Endpointing / VAD setting.",
        "look_for": "Orange box = config area checked; setting not present.",
        "evidence": "GIFIC-111_voice.png",
        "hotspots": [(0.22, 0.26, 0.96, 0.90, "MISSING: Turn detector setting")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-201",
        "title": "MCP settings not found",
        "whats_wrong": "No MCP section on Tools / Sub-agents / Webhooks / org Overview.",
        "look_for": "Orange box = page checked; MCP heading missing.",
        "evidence": "GIFIC-201_tools.png",
        "hotspots": [(0.22, 0.16, 0.96, 0.55, "MISSING: MCP section")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-159",
        "title": "Reasoning control is visible — unclear if wrong",
        "whats_wrong": "Reasoning Level is shown. We cannot prove this model is non-reasoning, so not a FAIL yet.",
        "look_for": "Orange box = Reasoning Level control.",
        "evidence": "GIFIC-159_subagent.png",
        "hotspots": [(0.22, 0.40, 0.78, 0.58, "Reasoning UI shown here")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-161",
        "title": "Need a reasoning call to finish this check",
        "whats_wrong": "History list is here, but we have no proven reasoning-enabled call missing the level field.",
        "look_for": "Orange box = call history; open a reasoning call next.",
        "evidence": "GIFIC-161_history.png",
        "hotspots": [(0.22, 0.28, 0.97, 0.92, "Need a reasoning call detail")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-163",
        "title": "Model 'Load more' hard to reach",
        "whats_wrong": "Model page loads, but Load more / full model list was not clearly reachable.",
        "look_for": "Orange box = Model picker area.",
        "evidence": "GIFIC-163_picker.png",
        "hotspots": [(0.22, 0.28, 0.72, 0.42, "Hard to reach: Load more models")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-108",
        "title": "Umbrella ticket — no single failing case",
        "whats_wrong": "Sub-agents page works. This ticket is many checks in one; needs separate failing examples.",
        "look_for": "Orange box = sub-agents list (page OK; ticket incomplete).",
        "evidence": "GIFIC-108_112.png",
        "hotspots": [(0.22, 0.30, 0.97, 0.88, "Needs separate test cases")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-112",
        "title": "Subagent fixes umbrella — leftovers unclear",
        "whats_wrong": "Related checks already passed. Leftover bugs are not listed, so stays PARTIAL.",
        "look_for": "Orange box = sub-agents list.",
        "evidence": "GIFIC-108_112.png",
        "hotspots": [(0.22, 0.30, 0.97, 0.88, "List leftover bugs to retest")],
    },
    {
        "status": "PARTIAL",
        "key": "GIFIC-145",
        "title": "Parent ticket waiting on children",
        "whats_wrong": "Children 159/160/161/163 are PARTIAL or BLOCKED. No child FAIL → parent not FAIL.",
        "look_for": "Orange box = Reasoning Level on Model page.",
        "evidence": "GIFIC-160_model.png",
        "hotspots": [(0.22, 0.40, 0.80, 0.58, "Parent waits on child tickets")],
    },
    {
        "status": "BLOCKED",
        "key": "GIFIC-64",
        "title": "Cannot delete agent to prove cleanup",
        "whats_wrong": "Delete Agent exists in UI, but deleting Access LA (customer/staging) is NOT allowed here.",
        "look_for": "Blue sticker = we stopped on purpose. Need a disposable test agent.",
        "evidence": "GIFIC-64_120_danger.png",
        "hotspots": [(0.55, 0.12, 0.88, 0.20, "BLOCKED: do not Delete this agent")],
        "sticker": "WE DID NOT DELETE\n(safety rule)",
    },
    {
        "status": "BLOCKED",
        "key": "GIFIC-120",
        "title": "Same delete test as GIFIC-64",
        "whats_wrong": "Cleanup after delete cannot be proven without actually deleting an agent.",
        "look_for": "Blue sticker = blocked by same delete safety rule.",
        "evidence": "GIFIC-64_120_danger.png",
        "hotspots": [(0.55, 0.12, 0.88, 0.20, "BLOCKED: needs disposable delete")],
        "sticker": "WE DID NOT DELETE\n(same as GIFIC-64)",
    },
    {
        "status": "BLOCKED",
        "key": "GIFIC-160",
        "title": "Cannot Save model / reasoning change",
        "whats_wrong": "Reasoning=None is visible, but Saving a model switch would change this customer agent.",
        "look_for": "Blue box = Reasoning settings we must not Save on Access LA.",
        "evidence": "GIFIC-160_model.png",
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
    return tw, th


def draw_hotspot(draw, box, label, color, font):
    x0, y0, x1, y1 = box
    # solid-ish overlay via dense lines + thick border
    overlay_color = color
    for t in range(5):
        draw.rectangle([x0 - t, y0 - t, x1 + t, y1 + t], outline=overlay_color)
    # corner markers (easy to see)
    c = 18
    for (a, b, dx, dy) in [
        (x0, y0, 1, 1),
        (x1, y0, -1, 1),
        (x0, y1, 1, -1),
        (x1, y1, -1, -1),
    ]:
        draw.line([(a, b), (a + dx * c, b)], fill=overlay_color, width=5)
        draw.line([(a, b), (a, b + dy * c)], fill=overlay_color, width=5)

    ly = y0 - 40
    if ly < 8:
        ly = y1 + 8
    draw_label(draw, x0, ly, label, color, font)


def draw_sticker(draw, text, color, font, W, H):
    lines = text.split("\n")
    pad = 14
    widths = []
    heights = []
    for line in lines:
        tb = draw.textbbox((0, 0), line, font=font)
        widths.append(tb[2] - tb[0])
        heights.append(tb[3] - tb[1])
    tw = max(widths) + pad * 2
    th = sum(heights) + 8 * (len(lines) - 1) + pad * 2
    x = W - tw - 24
    y = 70
    draw.rectangle([x, y, x + tw, y + th], fill=color)
    # white inner border for contrast
    draw.rectangle([x + 3, y + 3, x + tw - 3, y + th - 3], outline="white", width=2)
    cy = y + pad
    for i, line in enumerate(lines):
        draw.text((x + pad, cy), line, fill="white", font=font)
        cy += heights[i] + 8


def build(item: dict) -> Path:
    status = item["status"]
    palette = {
        "PARTIAL": ("#7c2d12", "#fff7ed", "#ea580c"),
        "BLOCKED": ("#1e3a8a", "#eff6ff", "#2563eb"),
    }
    fg, bg, accent = palette[status]
    F = fonts()

    shot = Image.open(EV / item["evidence"]).convert("RGB")
    # lighten overlay layer for hotspots
    base = shot.copy()
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    W, H = base.size

    for x0, y0, x1, y1, _label in item["hotspots"]:
        box = (int(x0 * W), int(y0 * H), int(x1 * W), int(y1 * H))
        # translucent fill
        r, g, b = tuple(int(accent.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))
        od.rectangle(box, fill=(r, g, b, 55))

    shot = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(shot)

    for x0, y0, x1, y1, label in item["hotspots"]:
        box = (int(x0 * W), int(y0 * H), int(x1 * W), int(y1 * H))
        draw_hotspot(draw, box, label, accent, F["label"])

    if item.get("sticker"):
        draw_sticker(draw, item["sticker"], accent, F["sticker"], W, H)

    # outer border
    for t in range(7):
        draw.rectangle([3 - t, 3 - t, W - 3 + t, H - 3 + t], outline=accent)

    # status badge
    draw_label(draw, 16, 16, status, accent, F["badge"], pad=10)

    # header
    lines = [
        (f"{item['key']}  —  {item['title']}", F["title"], fg),
        ("", F["body"], fg),
        (f"What is wrong: {item['whats_wrong']}", F["body"], fg),
        (f"Where to look: {item['look_for']}", F["body"], fg),
    ]
    tmp = Image.new("RGB", (W, 360), bg)
    dr = ImageDraw.Draw(tmp)
    y = 18
    wrap = max(36, W // 10)
    for text, font, color in lines:
        if not text:
            y += 8
            continue
        for part in textwrap.wrap(text, wrap) or [""]:
            dr.text((18, y), part, fill=color, font=font)
            y = dr.textbbox((18, y), part, font=font)[3] + 7
    bh = y + 16
    banner = tmp.crop((0, 0, W, bh))

    out = Image.new("RGB", (W, H + bh), (255, 255, 255))
    out.paste(banner, (0, 0))
    out.paste(shot, (0, bh))
    dest = BOX / f"{status}_{item['key']}.png"
    out.save(dest, quality=95)
    return dest


def main():
    for item in ITEMS:
        dest = build(item)
        print(f"updated {dest.name}")


if __name__ == "__main__":
    main()
