#!/usr/bin/env python3
"""Build the "Free Research Crew" poster (CN + EN) as SVG, and PNG via headless Chrome.

One scene, read left to right: a palm-house library at golden hour, where the nine crew
robots stand in the order they work and the four human gates stand between them as lit
doorways. What sits in each doorway is what the PI approves there: the question, the
design, the results, the paper. The canvas is 1774x887, the size of the README covers;
the PNGs are copied over readme_cn.png / readme.png.

Type is sized to stay legible when GitHub shows the cover at about half size. Every number
comes from gallery/README.md, gallery/scoreboard.json and
docs/launch/report/results_table.tex (distinct findings); they are hard-coded in TEXT, so
edit them here after a gallery or version change.

    python3 assets/poster/build_poster.py             # SVG + PNG, and install the covers
    python3 assets/poster/build_poster.py --svg-only
    python3 assets/poster/build_poster.py --no-install

It also writes one avatar per crew member (the same robots, 640x640 PNG with rounded
corners) to assets/poster/avatars/, which the READMEs show next to each role.
"""
from __future__ import annotations

import argparse
import math
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

W, H = 1774, 887
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

# storybook palette (shared with docs/launch/video)
INK = "#3a2a1a"
PAPER = "#fbf5e4"
CREAM = "#f3e8cc"
TEAL = "#4f8f86"
TEAL_L = "#8cc3b5"
AMBER = "#d39a3a"
RUST = "#b8643a"
GREEN = "#6f9a45"
GREEN_D = "#4d7431"
BLUE = "#4a7aa0"
RED = "#b8463a"
BROWN = "#7a5232"
SLATE = "#3d6a8a"
PLUM = "#8a6a9c"
# golden-hour additions
NIGHT = "#0f2a2c"
GOLD = "#f2c063"
MINT = "#7fe6cf"

CX = W / 2          # the sun sits behind the middle of the crew
FLOOR = 668         # top edge of the stage the crew stands on
FEET = 686          # where feet and doorway sills touch the stage

SERIF_CN = "'Songti SC','Noto Serif CJK SC','Source Han Serif SC',serif"
SANS_CN = "'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC',sans-serif"
SERIF_EN = "Georgia,'Times New Roman',serif"
SANS_EN = "'Avenir Next','Helvetica Neue',Arial,sans-serif"
COND_EN = "'Avenir Next Condensed','Arial Narrow','Helvetica Neue',Arial,sans-serif"

TEXT = {
    "cn": {
        "font": SANS_CN,
        "eyebrow": "FREE-RESEARCH-CREW",
        "eyebrow_spacing": 9,
        "title": "免费助研团",
        "title_font": SERIF_CN,
        "title_size": 150,
        "title_spacing": 14,
        "subtitle": "一支 AI 助研团队，把你的研究问题做成一篇完整论文",
        "sub_size": 34,
        "pill": "直接跑在你已有的 Claude Code / Codex 订阅上 · v0.7 · CC0",
        "name_font": SANS_CN,
        "name_size": 26,
        "tag_size": 17,
        "paper": "论文",
        "gates": [("① 问题", "PI 批准"), ("② 设计", "PI 批准"), ("③ 结果", "PI 批准"), ("④ 投稿", "PI 批准")],
        "roles": {
            "scout": ("文献侦察", "引用逐条核验"),
            "designer": ("研究设计", "先锁设计再跑"),
            "data": ("数据助研", "来源可追溯"),
            "econ": ("计量助研", "识别与稳健性"),
            "exp": ("实验助研", "种子与公平基线"),
            "figures": ("图表助研", "全由脚本生成"),
            "writer": ("写作助研", "只写有据结论"),
            "replicator": ("复现助研", "从零重跑一遍"),
            "reviewer": ("审稿人", "专挑毛病"),
        },
        "stats": [
            ("9", "位 AI 助研，各司其职"),
            ("4", "道人工关卡，你是 PI"),
            ("9", "篇论文定稿，干净重跑通过"),
            ("118", "轮审稿：8 致命 · 141 重大 · 345 次要"),
        ],
        "stat_size": 22,
    },
    "en": {
        "font": SANS_EN,
        "eyebrow": "NINE AI RESEARCH ASSISTANTS · ONE HUMAN PI",
        "eyebrow_spacing": 7,
        "title": "Free-Research-Crew",
        "title_font": SERIF_EN,
        "title_size": 124,
        "title_spacing": 0,
        "subtitle": "AI research assistants that turn your question into a paper",
        "sub_size": 33,
        "pill": "Runs on your Claude Code or Codex plan · v0.7 · CC0",
        "name_font": COND_EN,
        "name_size": 21,
        "tag_size": 14,
        "paper": "Paper",
        "gates": [("① Question", "PI approves"), ("② Design", "PI approves"), ("③ Results", "PI approves"), ("④ Submit", "PI approves")],
        "roles": {
            "scout": ("Scout", "Verified citations"),
            "designer": ("Designer", "Locked design"),
            "data": ("Data RA", "Sourced datasets"),
            "econ": ("Econometrician", "Identification"),
            "exp": ("Experimenter", "Fair baselines"),
            "figures": ("Figures RA", "Scripted figures"),
            "writer": ("Writer", "Recorded claims"),
            "replicator": ("Replicator", "Clean rerun"),
            "reviewer": ("Reviewer", "Never lets up"),
        },
        "stats": [
            ("9", "AI research assistants"),
            ("4", "human gates, you are the PI"),
            ("9", "papers final, clean rerun passed"),
            ("118", "review rounds: 8 critical · 141 major · 345 minor"),
        ],
        "stat_size": 20,
    },
}

S = f'stroke="{INK}" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"'

# The crew in working order; a number is a gate (index into TEXT[...]["gates"]).
LINE = [0, "scout", "designer", 1, "data", "econ", "exp", 2, "figures", "writer", "replicator", "reviewer", 3]
ROBOT_W, GATE_W, MARGIN = 146, 95, 40

# role -> accent, face, prop, prop side (-1 left, 1 right), head, antenna, scale, head tilt
CREW = {
    "scout": (TEAL, "wow", "lens", 1, "round", "ball", 0.84, -5),
    "designer": (BLUE, "happy", "plan", -1, "square", "twin", 0.80, 4),
    "data": (AMBER, "dots", "db", 1, "wide", "ball", 0.82, -3),
    "econ": (RUST, "focus", "chart", -1, "round", "bolt", 0.86, 3),
    "exp": (GREEN, "happy", "flask", 1, "square", "leaf", 0.86, -3),
    "figures": (PLUM, "wink", "bars", -1, "wide", "ball", 0.82, 4),
    "writer": (SLATE, "calm", "quill", 1, "round", "twin", 0.80, -4),
    "replicator": (TEAL_L, "dots", "loop", 1, "square", "ball", 0.84, 3),
    "reviewer": (RED, "stern", "pen", -1, "round", "cap", 0.84, -2),
}


# ---------------------------------------------------------------- text helpers

def text_width(s: str, size: float) -> float:
    """Rough advance width, good enough to lay out a row of short strings."""
    w = 0.0
    for ch in s:
        if ord(ch) > 0x2E7F:
            w += 1.0
        elif ch == " ":
            w += 0.3
        elif ch in "·:,.'|il":
            w += 0.3
        elif ch.isupper() or ch.isdigit():
            w += 0.66
        else:
            w += 0.54
    return w * size


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;")


# ---------------------------------------------------------------- backdrop

def defs() -> str:
    return (
        "<defs>"
        # the sky seen through the glass: sun at the horizon, teal dusk above
        f'<radialGradient id="sky" gradientUnits="userSpaceOnUse" cx="{CX}" cy="{FLOOR + 10}" r="980">'
        '<stop offset="0" stop-color="#fff6cf"/><stop offset=".13" stop-color="#fbd98a"/>'
        '<stop offset=".27" stop-color="#e9a556"/><stop offset=".42" stop-color="#8f8a5c"/>'
        '<stop offset=".58" stop-color="#2f6660"/><stop offset=".8" stop-color="#153a3b"/>'
        f'<stop offset="1" stop-color="{NIGHT}"/></radialGradient>'
        f'<radialGradient id="sun" gradientUnits="userSpaceOnUse" cx="{CX}" cy="{FLOOR}" r="330">'
        '<stop offset="0" stop-color="#fffdf0" stop-opacity="1"/><stop offset=".35" stop-color="#fff0b8" stop-opacity=".75"/>'
        '<stop offset="1" stop-color="#ffe08a" stop-opacity="0"/></radialGradient>'
        '<linearGradient id="topshade" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0" stop-color="{NIGHT}" stop-opacity=".92"/><stop offset=".6" stop-color="{NIGHT}" stop-opacity=".35"/>'
        f'<stop offset="1" stop-color="{NIGHT}" stop-opacity="0"/></linearGradient>'
        '<linearGradient id="sideL" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0" stop-color="#0a1c1e" stop-opacity=".95"/><stop offset="1" stop-color="#0a1c1e" stop-opacity="0"/></linearGradient>'
        '<linearGradient id="sideR" x1="1" y1="0" x2="0" y2="0">'
        '<stop offset="0" stop-color="#0a1c1e" stop-opacity=".95"/><stop offset="1" stop-color="#0a1c1e" stop-opacity="0"/></linearGradient>'
        '<linearGradient id="stage" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#3a2415"/><stop offset="1" stop-color="#170e08"/></linearGradient>'
        '<linearGradient id="plank" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0" stop-color="#6d4526"/><stop offset=".5" stop-color="#c58a4b"/><stop offset="1" stop-color="#6d4526"/></linearGradient>'
        '<linearGradient id="shell" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#fffaf0"/><stop offset="1" stop-color="#e3d7ba"/></linearGradient>'
        '<linearGradient id="screen" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#27383d"/><stop offset="1" stop-color="#141d20"/></linearGradient>'
        '<linearGradient id="door" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#fff9df"/><stop offset="1" stop-color="#f6cf7e"/></linearGradient>'
        '<radialGradient id="lamp" cx=".5" cy=".5" r=".5">'
        '<stop offset="0" stop-color="#ffe9a8" stop-opacity=".95"/><stop offset=".4" stop-color="#f2c063" stop-opacity=".35"/>'
        '<stop offset="1" stop-color="#f2c063" stop-opacity="0"/></radialGradient>'
        '<filter id="soft" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="14"/></filter>'
        '<filter id="blur3" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="3"/></filter>'
        '<filter id="tshadow" x="-10%" y="-20%" width="120%" height="150%">'
        '<feDropShadow dx="0" dy="5" stdDeviation="7" flood-color="#06191a" flood-opacity=".75"/></filter>'
        '<filter id="lift" x="-30%" y="-30%" width="160%" height="160%">'
        '<feDropShadow dx="0" dy="3" stdDeviation="3" flood-color="#000" flood-opacity=".3"/></filter>'
        "</defs>"
    )


def palm_house() -> str:
    """The glass dome: ribs fan out from the sun, rings cross them."""
    out = f'<rect width="{W}" height="{H}" fill="url(#sky)"/>'
    cy = FLOOR + 10
    rib = 'stroke="#0b2325" stroke-linecap="round" fill="none"'
    for i in range(1, 24):
        a = math.radians(i * 7.5)
        x, y = CX - 1300 * math.cos(a), cy - 1300 * math.sin(a)
        heavy = i % 4 == 0
        out += f'<line x1="{CX}" y1="{cy}" x2="{x:.0f}" y2="{y:.0f}" {rib} stroke-width="{5 if heavy else 2.5}" opacity="{.34 if heavy else .2}"/>'
    for r, wd, op in ((250, 3, .2), (410, 6, .34), (600, 3, .22), (800, 6, .32), (1000, 3, .2)):
        out += f'<path d="M{CX - r} {cy} A{r} {r} 0 0 1 {CX + r} {cy}" {rib} stroke-width="{wd}" opacity="{op}"/>'
    out += f'<rect width="{W}" height="{H}" fill="url(#sun)"/>'
    return out


def leaf(x: float, y: float, ang: float, size: float, color: str, op: float = 1) -> str:
    return (
        f'<path transform="translate({x:.1f} {y:.1f}) rotate({ang:.0f}) scale({size:.2f})" '
        f'd="M0 0 Q8 -11 24 0 Q8 11 0 0 Z" fill="{color}" opacity="{op}"/>'
    )


def vine(rnd: random.Random, pts: list[tuple[float, float]], n: int, colors: list[str], size=(0.8, 1.6)) -> str:
    d = f"M{pts[0][0]:.0f} {pts[0][1]:.0f}" + "".join(f" L{x:.0f} {y:.0f}" for x, y in pts[1:])
    out = f'<path d="{d}" fill="none" stroke="#1d3a26" stroke-width="3" stroke-linejoin="round"/>'
    for _ in range(n):
        i = rnd.randrange(len(pts) - 1)
        t = rnd.random()
        x = pts[i][0] + (pts[i + 1][0] - pts[i][0]) * t
        y = pts[i][1] + (pts[i + 1][1] - pts[i][1]) * t
        out += leaf(x, y, rnd.uniform(0, 360), rnd.uniform(*size), rnd.choice(colors))
    return out


def frond(x: float, y: float, ang: float, length: float, color: str) -> str:
    """A palm frond silhouette growing from (x, y)."""
    out = f'<g transform="translate({x} {y}) rotate({ang})">'
    out += f'<path d="M0 0 Q{length * .5} {-length * .12} {length} 0" fill="none" stroke="{color}" stroke-width="4" stroke-linecap="round"/>'
    n = int(length / 13)
    for i in range(1, n):
        t = i / n
        px, py = length * t, -length * .24 * t * (1 - t) * 2
        ln = 46 * (1 - abs(t - .45) * 1.3) + 10
        for sgn in (-1, 1):
            out += (
                f'<path d="M{px:.0f} {py:.0f} q{ln * .35:.0f} {sgn * ln * .55:.0f} {ln * .9:.0f} {sgn * ln:.0f} '
                f'q{-ln * .65:.0f} {-sgn * ln * .3:.0f} {-ln * .9:.0f} {-sgn * ln:.0f} Z" fill="{color}"/>'
            )
    return out + "</g>"


def bookshelf(rnd: random.Random, x0: float, x1: float) -> str:
    out = f'<rect x="{x0}" y="0" width="{x1 - x0}" height="{FLOOR}" fill="#132624"/>'
    colors = ["#6d3a2e", "#2f5d58", "#7d6230", "#3c4f6b", "#55703a", "#8a5335", "#5d4763", "#a98c5c"]
    for sy in range(116, FLOOR + 1, 138):
        x = x0 + 5
        while x < x1 - 14:
            w = rnd.uniform(13, 25)
            h = rnd.uniform(78, 116)
            out += f'<rect x="{x:.1f}" y="{sy - h:.1f}" width="{w:.1f}" height="{h:.1f}" rx="2" fill="{rnd.choice(colors)}" opacity=".8"/>'
            x += w + rnd.uniform(1, 3)
        out += f'<rect x="{x0}" y="{sy}" width="{x1 - x0}" height="11" fill="#2c1c10"/>'
    return out


def lamp(x: float, y: float, s: float = 1) -> str:
    return (
        f'<line x1="{x}" y1="0" x2="{x}" y2="{y - 20 * s}" stroke="#08191a" stroke-width="2.5"/>'
        f'<circle cx="{x}" cy="{y + 14 * s}" r="{120 * s}" fill="url(#lamp)"/>'
        f'<path d="M{x - 26 * s} {y} Q{x} {y - 40 * s} {x + 26 * s} {y} Z" fill="#1b3a35" stroke="#08191a" stroke-width="2.5"/>'
        f'<ellipse cx="{x}" cy="{y + 2 * s}" rx="{22 * s}" ry="{8 * s}" fill="#fff3c4"/>'
        f'<circle cx="{x}" cy="{y + 9 * s}" r="{11 * s}" fill="#fff9e0"/>'
    )


def backdrop(rnd: random.Random) -> str:
    out = palm_house()
    # distant palms against the glow
    for x, y, a, ln in ((300, FLOOR, -62, 250), (300, FLOOR, -100, 210), (300, FLOOR, -28, 190),
                        (1474, FLOOR, -118, 250), (1474, FLOOR, -80, 210), (1474, FLOOR, -152, 190)):
        out += frond(x, y, a, ln, "#1c4136")
    # library wings fading into the dome
    out += bookshelf(rnd, 0, 190) + bookshelf(rnd, W - 190, W)
    out += f'<rect x="0" y="0" width="330" height="{FLOOR}" fill="url(#sideL)"/>'
    out += f'<rect x="{W - 330}" y="0" width="330" height="{FLOOR}" fill="url(#sideR)"/>'
    out += f'<rect width="{W}" height="390" fill="url(#topshade)"/>'
    # hanging lamps either side of the title
    for x, y, s in ((236, 300, 1.0), (118, 214, .8), (W - 236, 300, 1.0), (W - 118, 214, .8)):
        out += lamp(x, y, s)
    # vines from the top corners
    dark = ["#1f4a2c", "#2c5f36", "#3b7440", "#27553a"]
    out += vine(rnd, [(0, 20), (90, 60), (150, 30), (250, 70), (340, 40), (420, 62)], 60, dark)
    out += vine(rnd, [(W, 20), (W - 90, 60), (W - 150, 30), (W - 250, 70), (W - 340, 40), (W - 420, 62)], 60, dark)
    out += vine(rnd, [(40, 0), (52, 90), (30, 170), (56, 250)], 26, dark)
    out += vine(rnd, [(W - 40, 0), (W - 52, 90), (W - 30, 170), (W - 56, 250)], 26, dark)
    # fireflies / dust in the light
    for _ in range(46):
        x, y = rnd.uniform(60, W - 60), rnd.uniform(120, FLOOR - 30)
        r = rnd.uniform(1.4, 3.6)
        out += f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{r:.1f}" fill="#fff1b8" opacity="{rnd.uniform(.25, .8):.2f}"/>'
    return out


def stage() -> str:
    out = (
        f'<rect x="0" y="{FLOOR}" width="{W}" height="{H - FLOOR}" fill="url(#stage)"/>'
        f'<rect x="0" y="{FLOOR}" width="{W}" height="30" fill="url(#plank)"/>'
        f'<rect x="0" y="{FLOOR}" width="{W}" height="4" fill="#ffe2a0" opacity=".85"/>'
        f'<rect x="0" y="{FLOOR + 30}" width="{W}" height="5" fill="#120a05" opacity=".7"/>'
    )
    # sunlight pooling on the boards
    out += f'<ellipse cx="{CX}" cy="{FLOOR + 14}" rx="520" ry="13" fill="#fff0b8" opacity=".5" filter="url(#blur3)"/>'
    return out


# ---------------------------------------------------------------- robots

def prop(kind: str) -> str:
    """What a robot holds, drawn around (0, 0), about 60 px across."""
    if kind == "lens":
        return (
            f'<line x1="12" y1="12" x2="34" y2="36" stroke="{BROWN}" stroke-width="10" stroke-linecap="round"/>'
            f'<line x1="12" y1="12" x2="34" y2="36" stroke="{INK}" stroke-width="3" stroke-linecap="round" opacity=".25"/>'
            f'<circle r="24" fill="#c9efe6" fill-opacity=".75" {S} stroke-width="6"/>'
            f'<path d="M-13 -5 a14 14 0 0 1 12 -9" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round"/>'
        )
    if kind == "plan":
        return (
            f'<g transform="rotate(-8)"><rect x="-30" y="-24" width="60" height="46" rx="4" fill="{BLUE}" {S}/>'
            '<path d="M-20 -10 h14 v10 h-14 Z M-20 6 h14 v10 h-14 Z M6 -2 h14 v10 h-14 Z" fill="none" stroke="#fff" stroke-width="2.5"/>'
            '<path d="M-6 -5 L6 3 M-6 11 L6 3" stroke="#fff" stroke-width="2.5"/></g>'
        )
    if kind == "db":
        def disk(y: float) -> str:
            return (
                f'<path d="M-24 {y} v15 a24 8 0 0 0 48 0 v-15" fill="{AMBER}" {S}/>'
                f'<ellipse cx="0" cy="{y}" rx="24" ry="8" fill="#f4d58f" {S}/>'
            )
        return disk(12) + disk(-6) + disk(-24)
    if kind == "chart":
        rnd = random.Random(5)
        dots = ""
        for i in range(9):
            x = -22 + i * 5.5
            y = 12 - 0.62 * (x + 22) + rnd.uniform(-6, 6)
            dots += f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{TEAL}"/>'
        return (
            f'<rect x="-32" y="-26" width="64" height="50" rx="5" fill="{PAPER}" {S}/>'
            f'<path d="M-24 -18 V16 H26" fill="none" {S} stroke-width="2.5"/>' + dots
            + f'<line x1="-22" y1="13" x2="24" y2="-16" stroke="{RED}" stroke-width="4" stroke-linecap="round"/>'
        )
    if kind == "flask":
        return (
            f'<path d="M-9 -34 V-10 L-27 26 Q-30 36 -20 36 H20 Q30 36 27 26 L9 -10 V-34 Z" fill="#eef7f3" {S}/>'
            f'<path d="M-17 8 H17 L27 26 Q30 36 20 36 H-20 Q-30 36 -27 26 Z" fill="{GREEN}" {S}/>'
            f'<rect x="-13" y="-40" width="26" height="8" rx="3" fill="{CREAM}" {S}/>'
            '<circle cx="-6" cy="20" r="3.5" fill="#fff" opacity=".85"/><circle cx="7" cy="27" r="2.5" fill="#fff" opacity=".85"/>'
            f'<circle cx="3" cy="-52" r="4" fill="none" stroke="{PAPER}" stroke-width="2.5"/>'
            f'<circle cx="12" cy="-64" r="3" fill="none" stroke="{PAPER}" stroke-width="2"/>'
        )
    if kind == "bars":
        bars = "".join(
            f'<rect x="{-23 + i * 12}" y="{16 - h}" width="9" height="{h}" fill="{c}" stroke="{INK}" stroke-width="2"/>'
            for i, (h, c) in enumerate([(14, TEAL), (26, AMBER), (20, TEAL), (36, PLUM)])
        )
        return (
            f'<rect x="-32" y="-28" width="64" height="52" rx="5" fill="{PAPER}" {S}/>'
            f'<path d="M-26 -20 V16 H27" fill="none" {S} stroke-width="2.5"/>' + bars
        )
    if kind == "quill":
        return (
            f'<path d="M22 -44 Q-4 -30 -22 26 Q8 4 34 -34 Z" fill="{PAPER}" {S}/>'
            f'<path d="M22 -44 Q2 -18 -22 26 L-27 38" fill="none" {S} stroke-width="2.5"/>'
            f'<path d="M0 -24 l10 4 M-7 -10 l12 4 M-13 4 l10 4" stroke="{INK}" stroke-width="2" opacity=".5"/>'
        )
    if kind == "loop":
        return (
            f'<circle r="27" fill="{PAPER}" {S}/>'
            f'<path d="M-15 -4 A16 16 0 0 1 14 -9" fill="none" stroke="{TEAL}" stroke-width="6" stroke-linecap="round"/>'
            f'<path d="M15 4 A16 16 0 0 1 -14 9" fill="none" stroke="{TEAL}" stroke-width="6" stroke-linecap="round"/>'
            f'<path d="M9 -19 L19 -8 L5 -5 Z" fill="{TEAL}"/><path d="M-9 19 L-19 8 L-5 5 Z" fill="{TEAL}"/>'
        )
    if kind == "pen":
        return (
            f'<g transform="rotate(24)"><rect x="-7" y="-46" width="14" height="62" rx="3" fill="{RED}" {S}/>'
            f'<path d="M-7 16 L0 34 L7 16 Z" fill="{CREAM}" {S}/><path d="M-3 26 L0 34 L3 26 Z" fill="{INK}"/>'
            f'<rect x="-7" y="-46" width="14" height="10" rx="3" fill="#8f2f26" {S}/></g>'
        )
    raise KeyError(kind)


def face(kind: str, glow: str) -> str:
    """Eyes and mouth on the screen; the screen centre is (0, -175)."""
    st = f'fill="none" stroke="{glow}" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"'
    smile = f'<path d="M-12 -160 q12 11 24 0" {st} stroke-width="5"/>'
    if kind == "happy":
        return f'<path d="M-28 -178 q9 -13 18 0 M10 -178 q9 -13 18 0" {st}/>' + smile
    if kind == "dots":
        return f'<circle cx="-19" cy="-181" r="7" fill="{glow}"/><circle cx="19" cy="-181" r="7" fill="{glow}"/>' + smile
    if kind == "wink":
        return f'<circle cx="-19" cy="-181" r="7" fill="{glow}"/><path d="M10 -180 q9 -11 18 0" {st}/>' + smile
    if kind == "calm":
        return f'<path d="M-28 -184 q9 11 18 0 M10 -184 q9 11 18 0" {st}/>' + smile
    if kind == "focus":
        return (
            f'<path d="M-29 -182 h18 M11 -182 h18" {st}/>'
            f'<path d="M-9 -160 q9 6 18 0" {st} stroke-width="5"/>'
        )
    if kind == "wow":
        return (
            f'<circle cx="-19" cy="-182" r="9" fill="{glow}"/><circle cx="19" cy="-182" r="9" fill="{glow}"/>'
            f'<circle cx="-16" cy="-185" r="3" fill="#16282b"/><circle cx="22" cy="-185" r="3" fill="#16282b"/>'
            f'<ellipse cx="0" cy="-159" rx="6" ry="5" fill="{glow}"/>'
        )
    if kind == "stern":
        return (
            f'<path d="M-31 -193 l20 7 M31 -193 l-20 7" {st} stroke-width="5"/>'
            f'<circle cx="-19" cy="-177" r="6" fill="{glow}"/><circle cx="19" cy="-177" r="6" fill="{glow}"/>'
            f'<path d="M-11 -158 h22" {st} stroke-width="5"/>'
        )
    raise KeyError(kind)


def antenna(kind: str, accent: str) -> str:
    if kind == "ball":
        return f'<line x1="0" y1="-222" x2="0" y2="-244" {S}/><circle cx="0" cy="-250" r="9" fill="{accent}" {S}/>'
    if kind == "twin":
        return (
            f'<path d="M-16 -220 L-26 -244 M16 -220 L26 -244" fill="none" {S}/>'
            f'<circle cx="-28" cy="-249" r="7" fill="{accent}" {S}/><circle cx="28" cy="-249" r="7" fill="{accent}" {S}/>'
        )
    if kind == "bolt":
        return f'<path d="M0 -222 l-7 -11 h14 l-7 -13" fill="none" {S}/><circle cx="0" cy="-252" r="8" fill="{accent}" {S}/>'
    if kind == "leaf":
        return (
            f'<path d="M0 -222 V-240" fill="none" {S}/>'
            f'<path d="M0 -240 Q-26 -246 -30 -268 Q-6 -266 0 -240 Z" fill="{accent}" {S}/>'
            f'<path d="M0 -240 Q22 -244 28 -262 Q6 -262 0 -240 Z" fill="#86b255" {S}/>'
        )
    if kind == "cap":  # the Reviewer wears a mortarboard
        return (
            f'<path d="M-40 -222 h80 v-12 h-80 Z" fill="#2a2320" {S}/>'
            f'<path d="M-62 -240 L0 -260 L62 -240 L0 -221 Z" fill="#2a2320" {S}/>'
            f'<path d="M0 -241 L50 -233 V-206" fill="none" stroke="{GOLD}" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<circle cx="50" cy="-202" r="6" fill="{GOLD}" {S} stroke-width="2"/>'
        )
    raise KeyError(kind)


def robot(x: float, role: str, y: float = FEET, scale: float | None = None) -> str:
    """A crew robot with its feet at (x, y); on the stage by default."""
    accent, expr, held, side, head, ant, s, tilt = CREW[role]
    s = scale or s
    hw, hh, hr = {"round": (116, 96, 40), "square": (112, 94, 24), "wide": (128, 90, 44)}[head]
    glow = "#ffc28a" if role == "reviewer" else MINT
    sx = side * 47
    arm = lambda sg, rot: (
        f'<rect x="{sg * 55 - 11}" y="-106" width="22" height="54" rx="11" fill="#ded3b6" {S} '
        f'transform="rotate({rot} {sg * 55} -100)"/>'
    )
    return (
        f'<g transform="translate({x:.1f} {y}) scale({s})">'
        f'<ellipse cx="0" cy="2" rx="64" ry="9" fill="#1a0e06" opacity=".5"/>'
        # feet, body, chest light
        f'<rect x="-34" y="-20" width="26" height="20" rx="9" fill="#cfc4a6" {S}/>'
        f'<rect x="8" y="-20" width="26" height="20" rx="9" fill="#cfc4a6" {S}/>'
        + arm(-side, -side * -16)
        + f'<rect x="-45" y="-114" width="90" height="98" rx="30" fill="url(#shell)" {S} stroke-width="4"/>'
        f'<path d="M-45 -60 v14 a30 30 0 0 0 30 30 h30 a30 30 0 0 0 30 -30 v-14 Z" fill="{accent}" opacity=".22"/>'
        f'<circle cx="0" cy="-70" r="17" fill="{accent}" {S}/><circle cx="0" cy="-70" r="8" fill="#fff" opacity=".7"/>'
        + arm(side, side * -46)
        + f'<g transform="translate({sx} -92)" filter="url(#lift)">{prop(held)}</g>'
        # neck and head
        + f'<rect x="-13" y="-130" width="26" height="20" rx="4" fill="#948b78" {S}/>'
        f'<g transform="rotate({tilt} 0 -150)">'
        + antenna(ant, accent)
        + f'<circle cx="{-hw / 2 - 2}" cy="-174" r="14" fill="{accent}" {S}/><circle cx="{hw / 2 + 2}" cy="-174" r="14" fill="{accent}" {S}/>'
        f'<rect x="{-hw / 2}" y="{-126 - hh}" width="{hw}" height="{hh}" rx="{hr}" fill="url(#shell)" {S} stroke-width="4"/>'
        f'<rect x="{-hw / 2 + 13}" y="{-126 - hh + 13}" width="{hw - 26}" height="{hh - 28}" rx="{max(hr - 12, 12)}" fill="url(#screen)" {S}/>'
        + face(expr, glow)
        + f'<path d="M{-hw / 2 + 24} {-126 - hh + 22} q8 -5 20 -5" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" opacity=".35"/>'
        "</g></g>"
    )


# ---------------------------------------------------------------- gates

def artifact(i: int, t: dict) -> str:
    """What the PI is asked to approve at gate i, drawn around (0, 0)."""
    if i == 0:  # the question
        return (
            f'<path d="M-27 -30 h54 q9 0 9 9 v30 q0 9 -9 9 h-22 l-14 15 v-15 h-18 q-9 0 -9 -9 v-30 q0 -9 9 -9 Z" fill="{TEAL}" {S}/>'
            f'<text x="0" y="8" text-anchor="middle" font-family="{SERIF_EN}" font-weight="700" font-size="44" fill="#fff">?</text>'
        )
    if i == 1:  # the design
        return (
            f'<rect x="-31" y="-30" width="62" height="58" rx="5" fill="{BLUE}" {S}/>'
            '<path d="M-21 -18 h16 v12 h-16 Z M-21 6 h16 v12 h-16 Z M7 -6 h16 v12 h-16 Z" fill="#dbe9f3" stroke="#fff" stroke-width="2"/>'
            '<path d="M-5 -12 L7 0 M-5 12 L7 0" stroke="#fff" stroke-width="2.5" fill="none"/>'
        )
    if i == 2:  # the results
        return (
            f'<rect x="-31" y="-30" width="62" height="58" rx="5" fill="{PAPER}" {S}/>'
            f'<path d="M-23 -21 V19 H24" fill="none" {S} stroke-width="2.5"/>'
            f'<path d="M-19 12 L-7 -2 L3 5 L20 -17" fill="none" stroke="{RUST}" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<circle cx="20" cy="-17" r="4.5" fill="{RUST}"/>'
        )
    lines = "".join(f'<line x1="-18" y1="{-2 + k * 9}" x2="{18 if k < 2 else 2}" y2="{-2 + k * 9}" stroke="{INK}" stroke-width="2.5" opacity=".45"/>' for k in range(3))
    return (  # the paper
        f'<path d="M-29 -36 H15 L29 -22 V34 H-29 Z" fill="{PAPER}" {S}/>'
        f'<path d="M15 -36 V-22 H29" fill="none" {S}/>'
        f'<rect x="-18" y="-24" width="26" height="8" rx="2" fill="{INK}" opacity=".8"/>' + lines
        + f'<circle cx="18" cy="24" r="14" fill="{GREEN}" {S}/>'
        '<path d="M11 24 l5 6 l9 -11" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>'
    )


def seal(mark: str | None = None) -> str:
    """The PI's wax seal over each doorway; `mark` replaces the tick (used by the PI avatar)."""
    mark = mark or (
        '<path d="M-8 0 l6 7 l11 -13" fill="none" stroke="#fff6ea" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>'
    )
    pts = []
    for k in range(24):
        r = 21 if k % 2 == 0 else 17.5
        a = math.radians(k * 15)
        pts.append(f"{r * math.cos(a):.1f} {r * math.sin(a):.1f}")
    return (
        f'<g filter="url(#lift)"><path d="M{" L".join(pts)} Z" fill="{RED}" stroke="#5e1f18" stroke-width="2.5" stroke-linejoin="round"/>'
        '<circle r="13" fill="none" stroke="#ffd9c9" stroke-width="1.5" opacity=".7"/>'
        + mark + "</g>"
    )


def gate(x: float, i: int, t: dict) -> str:
    """A lit doorway on the stage: the PI's seal on top, the thing to approve inside."""
    hw, top = 37, -186      # half width, y of the spring line (relative to the sill)
    arch = f"M{-hw} 0 V{top} A{hw} {hw} 0 0 1 {hw} {top} V0"
    return (
        f'<g transform="translate({x:.1f} {FEET})">'
        f'<path d="{arch} Z" fill="#fff0b8" opacity=".55" filter="url(#soft)"/>'
        f'<path d="{arch} Z" fill="url(#door)"/>'
        f'<path d="{arch}" fill="none" stroke="#3a2313" stroke-width="13" stroke-linejoin="round"/>'
        f'<path d="{arch}" fill="none" stroke="#b9803f" stroke-width="7" stroke-linejoin="round"/>'
        f'<path d="{arch}" fill="none" stroke="#ffe2a0" stroke-width="1.5" opacity=".8"/>'
        f'<rect x="{-hw - 10}" y="-12" width="20" height="12" rx="3" fill="#8a5a2b" stroke="#3a2313" stroke-width="3"/>'
        f'<rect x="{hw - 10}" y="-12" width="20" height="12" rx="3" fill="#8a5a2b" stroke="#3a2313" stroke-width="3"/>'
        f'<ellipse cx="0" cy="-2" rx="{hw - 6}" ry="5" fill="#b9803f" opacity=".35"/>'
        f'<g transform="translate(0 -104) scale(.86)" filter="url(#lift)">{artifact(i, t)}</g>'
        f'<g transform="translate(0 {top - hw - 4})">{seal()}</g>'
        "</g>"
    )


# ---------------------------------------------------------------- type

def title_block(t: dict) -> str:
    f = t["font"]
    pw = text_width(t["pill"], 21) + 56
    return (
        f'<text x="{CX}" y="78" text-anchor="middle" font-family="{SANS_EN}" font-weight="600" font-size="24" '
        f'letter-spacing="{t["eyebrow_spacing"]}" fill="{GOLD}">{esc(t["eyebrow"])}</text>'
        f'<g filter="url(#tshadow)"><text x="{CX + t["title_spacing"] / 2}" y="222" text-anchor="middle" font-family="{t["title_font"]}" '
        f'font-weight="900" font-size="{t["title_size"]}" letter-spacing="{t["title_spacing"]}" fill="{PAPER}">{esc(t["title"])}</text></g>'
        f'<text x="{CX}" y="290" text-anchor="middle" font-family="{f}" font-weight="600" font-size="{t["sub_size"]}" '
        f'fill="{PAPER}" stroke="#0b2325" stroke-opacity=".55" stroke-width="5" paint-order="stroke">{esc(t["subtitle"])}</text>'
        f'<rect x="{CX - pw / 2:.0f}" y="318" width="{pw:.0f}" height="42" rx="21" fill="#0b2325" fill-opacity=".62" stroke="{GOLD}" stroke-opacity=".7" stroke-width="1.5"/>'
        f'<text x="{CX}" y="346" text-anchor="middle" font-family="{f}" font-weight="600" font-size="21" fill="#fbe7b4">{esc(t["pill"])}</text>'
    )


def label(x: float, name: str, tag: str, t: dict, gate_label: bool) -> str:
    color = GOLD if gate_label else PAPER
    return (
        f'<text x="{x:.1f}" y="738" text-anchor="middle" font-family="{t["name_font"]}" font-weight="700" '
        f'font-size="{t["name_size"]}" fill="{color}">{esc(name)}</text>'
        f'<text x="{x:.1f}" y="765" text-anchor="middle" font-family="{t["font"]}" font-weight="500" '
        f'font-size="{t["tag_size"]}" fill="{color}" opacity=".72">{esc(tag)}</text>'
    )


def stats(t: dict) -> str:
    f, size, num = t["font"], t["stat_size"], 50
    widths = [text_width(n, num) * 0.92 + 12 + text_width(lab, size) for n, lab in t["stats"]]
    gap = (W - 2 * 64 - sum(widths)) / (len(widths) - 1)
    out = f'<line x1="64" y1="786" x2="{W - 64}" y2="786" stroke="{GOLD}" stroke-width="1.5" opacity=".35"/>'
    x = 64.0
    for (n, lab), w in zip(t["stats"], widths):
        nw = text_width(n, num) * 0.92
        out += (
            f'<text x="{x:.0f}" y="848" font-family="{SERIF_EN}" font-weight="700" font-size="{num}" fill="{GOLD}">{n}</text>'
            f'<text x="{x + nw + 12:.0f}" y="843" font-family="{f}" font-weight="600" font-size="{size}" fill="{CREAM}">{esc(lab)}</text>'
        )
        x += w + gap
    return out


# ---------------------------------------------------------------- assembly

def line_up(t: dict) -> str:
    out, labels, x = "", "", float(MARGIN)
    for item in LINE:
        if isinstance(item, int):
            cx = x + GATE_W / 2
            out += gate(cx, item, t)
            labels += label(cx, *t["gates"][item], t, True)
            x += GATE_W
        else:
            cx = x + ROBOT_W / 2
            out += robot(cx, item)
            labels += label(cx, *t["roles"][item], t, False)
            x += ROBOT_W
    return out + labels


def build_svg(lang: str) -> str:
    t = TEXT[lang]
    rnd = random.Random(42)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
        defs(),
        backdrop(rnd),
        stage(),
        line_up(t),
        title_block(t),
        stats(t),
        f'<rect x="9" y="9" width="{W - 18}" height="{H - 18}" rx="20" fill="none" stroke="{GOLD}" stroke-width="2" opacity=".45"/>',
        "</svg>",
    ]
    return "\n".join(parts)


AVATAR = 320  # avatars are drawn at 320 and rendered at 2x


def avatar_svg(role: str) -> str:
    """One crew member on a rounded golden-hour tile; `pi` is the human's seal in a doorway."""
    a = AVATAR
    if role == "pi":
        hw, top = 74, -150
        arch = f"M{-hw} 0 V{top} A{hw} {hw} 0 0 1 {hw} {top} V0"
        mark = (
            f'<text x="0" y="5.5" text-anchor="middle" font-family="{SERIF_EN}" font-weight="700" '
            'font-size="16" fill="#fff6ea">PI</text>'
        )
        body = (
            f'<g transform="translate({a / 2} {a - 14})">'
            f'<path d="{arch} Z" fill="#fff0b8" opacity=".6" filter="url(#soft)"/><path d="{arch} Z" fill="url(#door)"/>'
            f'<path d="{arch}" fill="none" stroke="#3a2313" stroke-width="15" stroke-linejoin="round"/>'
            f'<path d="{arch}" fill="none" stroke="#b9803f" stroke-width="8" stroke-linejoin="round"/>'
            f'<g transform="translate(0 -128) scale(3.4)">{seal(mark)}</g></g>'
        )
    else:
        body = robot(a / 2, role, a - 22, 1.02)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{a}" height="{a}" viewBox="0 0 {a} {a}">'
        + defs()
        + f'<defs><clipPath id="tile"><rect width="{a}" height="{a}" rx="72"/></clipPath>'
        f'<radialGradient id="tilesky" gradientUnits="userSpaceOnUse" cx="{a / 2}" cy="{a - 30}" r="{a * 1.05}">'
        '<stop offset="0" stop-color="#fff6cf"/><stop offset=".22" stop-color="#fbd98a"/>'
        '<stop offset=".45" stop-color="#e9a556"/><stop offset=".68" stop-color="#2f6660"/>'
        f'<stop offset="1" stop-color="{NIGHT}"/></radialGradient></defs>'
        f'<g clip-path="url(#tile)"><rect width="{a}" height="{a}" fill="url(#tilesky)"/>'
        f'<rect y="{a - 34}" width="{a}" height="34" fill="url(#plank)"/>'
        f'<rect y="{a - 34}" width="{a}" height="3" fill="#ffe2a0" opacity=".85"/>'
        + body
        + "</g>"
        f'<rect x="3" y="3" width="{a - 6}" height="{a - 6}" rx="69" fill="none" stroke="{GOLD}" stroke-width="3" opacity=".6"/>'
        "</svg>"
    )


def find_chrome() -> str | None:
    for c in (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
    ):
        if c and Path(c).exists():
            return c
    return None


def render_png(svg: Path, png: Path, chrome: str, w: int = W, h: int = H, scale: int = 1, bg: str = NIGHT) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        html = Path(tmp) / "poster.html"
        html.write_text(
            f'<!doctype html><meta charset="utf-8"><style>html,body{{margin:0;background:{bg}}}svg{{display:block}}</style>'
            f'{svg.read_text(encoding="utf-8")}',
            encoding="utf-8",
        )
        subprocess.run(
            [chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars",
             f"--force-device-scale-factor={scale}", f"--window-size={w},{h}",
             "--default-background-color=00000000",
             f"--user-data-dir={tmp}/profile", f"--screenshot={png}", html.as_uri()],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )


COVERS = {"cn": "readme_cn.png", "en": "readme.png"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--svg-only", action="store_true")
    ap.add_argument("--no-install", action="store_true", help="do not copy the PNGs over the README covers")
    args = ap.parse_args()
    chrome = None if args.svg_only else find_chrome()
    if not args.svg_only and not chrome:
        print("Chrome not found; writing SVG only", file=sys.stderr)
    for lang in TEXT:
        svg = HERE / f"free-research-crew-{lang}.svg"
        svg.write_text(build_svg(lang), encoding="utf-8")
        print(f"wrote {svg.relative_to(ROOT)}")
        if chrome:
            png = svg.with_suffix(".png")
            render_png(svg, png, chrome)
            print(f"wrote {png.relative_to(ROOT)}")
            if not args.no_install:
                dest = ROOT / COVERS[lang]
                shutil.copyfile(png, dest)
                print(f"wrote {dest.relative_to(ROOT)}")
    out = HERE / "avatars"
    out.mkdir(exist_ok=True)
    for role in ["pi", *CREW]:
        if chrome:
            with tempfile.TemporaryDirectory() as tmp:
                svg = Path(tmp) / f"{role}.svg"
                svg.write_text(avatar_svg(role), encoding="utf-8")
                render_png(svg, out / f"{role}.png", chrome, AVATAR, AVATAR, 2, "transparent")
            print(f"wrote {(out / f'{role}.png').relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
