#!/usr/bin/env python3
"""Render a bright, narrated cartoon Short for kids from a story JSON.

Usage:
  python3 tools/make_kids_video.py story.json out.mp4 [thumb.jpg]
  ("format": "long" in the JSON -> 1920x1080 long video; thumb.jpg = optional 1280x720 thumbnail)

Story JSON:
{
  "title": "Pip and the Sleepy Moon",
  "kind": "bedtime",              # "bedtime" | "learning" | "folktale" (sets the top label, pace, music)
  "voice": "lessac",              # "lessac" (US, warm, default) | "amy" (US) | "southern" (UK)
  "lines": [
    {"text": "Pip the bunny could not fall asleep.", "scene": "night", "cast": ["bunny"]},
    {"text": "Then Ollie the owl flew down.", "cast": ["bunny", "owl"], "speaker": "owl"},
    {"text": "Let's count the stars!", "count": {"thing": "star", "n": 3}},
    {"text": "Red!", "big": {"text": "RED", "color": "red"}},
    {"text": "Night night!", "say": "Night, night!"}
  ]
}
- "scene" and "cast" carry over to the next lines until changed.
  Scenes:  meadow night forest village river beach playroom
  Cast:    bunny bear cat elephant owl turtle monkey crocodile duck lion
           boy girl king farmer   (max 3 at once; side-view animals face the middle)
- "speaker": a cast member who bounces while the line is read.
- "count": {"thing": apple|star|balloon|fish|flower|heart|ball|mango|coconut, "n": 1-10,
            "color": optional colour name} — objects pop in one by one with the number.
- "big": {"text": "RED", "color": "red"} — a huge coloured word in the middle.
- "say": what the voice reads when it differs from the caption.
- "action": {"who": "elephant", "do": "jump"} — a big cartoon move with a boing at the start of the line.
           do: jump shake spin fall grow. Give a list for several characters. Use one on MOST lines.
- "set": {"name": "boat"|"bed", "scale": 0.4-1.2, "wobble": true} — the cast (up to 5) rides in / stands on it.
           Carries over until changed; "set": null removes it.
- "icon": "toothbrush"|"bubbles"|"book" — a big moving object above the cast.
Shorts have no title card and no end card, start moving on frame 1 and cut closer/wider on every line.
Shorts: 6-9 very short lines, 17-28 s. Long ("format": "long"): 45-75 lines, 3-6 min, scene change every 4-8 lines. The last line should be a warm goodbye; a 3 s end card is added.
Motion is automatic: characters sway and blink, the speaker hops and lip-syncs to the voice, new cast members
walk in from the side, the camera slowly pushes in on each scene, fireflies/butterflies/bubbles float, and the
title, big words and counted objects pop in. A 1-minute Short takes ~2 min to render, a 5-minute long ~12 min.
Needs ffmpeg, Pillow, numpy, piper-tts and voices in $VOICE_DIR (tools/get_voices.sh).
"""
import json, math, os, random, subprocess, sys, tempfile, wave
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONTS = os.path.join(ROOT, "fonts")
VOICE_DIR = os.environ.get("VOICE_DIR", "/tmp/voices")
VOICES = {"lessac": "en-us-lessac-medium.onnx", "amy": "en-us-amy-low.onnx",
          "southern": "en-gb-southern_english_female-low.onnx"}
W, H, FPS, RATE = 1080, 1920, 30, 44100
GROUND = int(H * 0.735)
INK = (52, 40, 70)
END_SECONDS = 3.2
LABELS = {"bedtime": ("BEDTIME STORY", (92, 84, 190)), "learning": ("LET'S LEARN!", (240, 110, 60)),
          "folktale": ("SRI LANKAN FOLK TALE", (30, 150, 120))}
COLORS = {"red": (235, 60, 60), "blue": (60, 120, 235), "yellow": (250, 205, 40), "green": (70, 185, 90),
          "orange": (250, 145, 40), "purple": (150, 90, 210), "pink": (245, 120, 175), "brown": (150, 100, 60),
          "white": (250, 250, 250), "black": (40, 40, 45)}


def font(name, size):
    return ImageFont.truetype(os.path.join(FONTS, name), int(size))


def brand():
    try:
        return json.load(open(os.path.join(ROOT, "brand", "kids.json")))
    except Exception:
        return {"name": "Story Time", "tagline": "A new story every day"}


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient(w, h, top, bottom):
    col = np.linspace(0, 1, h)[:, None]
    arr = np.array(top)[None, :] * (1 - col) + np.array(bottom)[None, :] * col
    return Image.fromarray(np.repeat(arr[:, None, :], w, axis=1).astype("uint8"), "RGB")


# ---------------------------------------------------------------- drawing helpers
def E(d, cx, cy, rx, ry, fill, lw):
    d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=fill, outline=INK if lw else None, width=int(lw))


def eyes(d, cx, cy, gap, r, blink, lw):
    for sx in (-1, 1):
        x = cx + sx * gap
        if blink:
            d.arc([x - r, cy - r * 0.6, x + r, cy + r * 0.9], 200, 340, fill=INK, width=int(lw))
        else:
            d.ellipse([x - r * 0.8, cy - r, x + r * 0.8, cy + r], fill=INK)
            d.ellipse([x - r * 0.15, cy - r * 0.65, x + r * 0.35, cy - r * 0.15], fill=(255, 255, 255))


MOUTH_OPEN = False


def smile(d, cx, cy, r, lw):
    if MOUTH_OPEN:
        d.ellipse([cx - r * 0.75, cy - r * 0.15, cx + r * 0.75, cy + r * 0.95], fill=(120, 40, 60), outline=INK, width=int(lw))
        d.ellipse([cx - r * 0.4, cy + r * 0.45, cx + r * 0.4, cy + r * 0.85], fill=(245, 120, 140))
        return
    d.arc([cx - r, cy - r * 0.8, cx + r, cy + r * 0.6], 20, 160, fill=INK, width=int(lw))


def blush(d, cx, cy, gap, r, face):
    c = mix(face, (255, 120, 150), 0.45)
    for sx in (-1, 1):
        d.ellipse([cx + sx * gap - r, cy - r * 0.6, cx + sx * gap + r, cy + r * 0.6], fill=c)


def critter(d, cx, by, s, blink, body, belly, ears=None, muzzle=None, nose=INK, tail=None, extra=None):
    """Front-facing chubby animal. (cx, by) = feet centre, s = height."""
    lw = max(4, s * 0.016)
    hx, hy, hr = cx, by - s * 0.62, s * 0.21
    if tail:
        tail(d, cx, by, s, lw)
    if ears:
        ears(d, hx, hy, hr, lw)
    E(d, cx, by - s * 0.25, s * 0.2, s * 0.25, body, lw)            # body
    E(d, cx, by - s * 0.22, s * 0.13, s * 0.16, belly, 0)           # belly
    for sx in (-1, 1):
        E(d, cx + sx * s * 0.2, by - s * 0.3, s * 0.06, s * 0.1, body, lw)   # arms
        E(d, cx + sx * s * 0.1, by - s * 0.035, s * 0.09, s * 0.045, body, lw)  # feet
    E(d, hx, hy, hr, hr * 0.95, body, lw)                           # head
    if extra:
        extra(d, hx, hy, hr, lw)
    if muzzle:
        E(d, hx, hy + hr * 0.38, hr * 0.42, hr * 0.3, muzzle, 0)
    eyes(d, hx, hy - hr * 0.1, hr * 0.38, hr * 0.15, blink, lw)
    blush(d, hx, hy + hr * 0.3, hr * 0.62, hr * 0.13, body)
    if nose:
        E(d, hx, hy + hr * 0.25, hr * 0.1, hr * 0.07, nose, 0)
    smile(d, hx, hy + hr * 0.42, hr * 0.16, lw * 0.8)


def round_ears(col, inner):
    def f(d, hx, hy, hr, lw):
        for sx in (-1, 1):
            E(d, hx + sx * hr * 0.72, hy - hr * 0.72, hr * 0.3, hr * 0.3, col, lw)
            E(d, hx + sx * hr * 0.72, hy - hr * 0.72, hr * 0.15, hr * 0.15, inner, 0)
    return f


def long_ears(col, inner):
    def f(d, hx, hy, hr, lw):
        for sx in (-1, 1):
            E(d, hx + sx * hr * 0.42, hy - hr * 1.35, hr * 0.27, hr * 0.8, col, lw)
            E(d, hx + sx * hr * 0.42, hy - hr * 1.3, hr * 0.13, hr * 0.6, inner, 0)
    return f


def cat_ears(col, inner):
    def f(d, hx, hy, hr, lw):
        for sx in (-1, 1):
            p = [(hx + sx * hr * 0.25, hy - hr * 0.8), (hx + sx * hr * 0.95, hy - hr * 0.45), (hx + sx * hr * 0.8, hy - hr * 1.35)]
            d.polygon(p, fill=col, outline=INK, width=int(lw))
            q = [(hx + sx * hr * 0.42, hy - hr * 0.8), (hx + sx * hr * 0.82, hy - hr * 0.6), (hx + sx * hr * 0.75, hy - hr * 1.1)]
            d.polygon(q, fill=inner)
    return f


def curl_tail(col):
    def f(d, cx, by, s, lw):
        d.arc([cx + s * 0.05, by - s * 0.5, cx + s * 0.45, by - s * 0.05], 300, 120, fill=INK, width=int(s * 0.07))
        d.arc([cx + s * 0.05, by - s * 0.5, cx + s * 0.45, by - s * 0.05], 300, 120, fill=col, width=int(s * 0.045))
    return f


def ch_bunny(d, cx, by, s, b):
    critter(d, cx, by, s, b, (250, 250, 252), (255, 236, 240), long_ears((250, 250, 252), (255, 182, 200)),
            nose=(245, 130, 160))


def ch_bear(d, cx, by, s, b):
    critter(d, cx, by, s, b, (180, 122, 76), (232, 196, 150), round_ears((180, 122, 76), (232, 196, 150)),
            muzzle=(232, 196, 150))


def ch_cat(d, cx, by, s, b):
    def whiskers(d, hx, hy, hr, lw):
        for sx in (-1, 1):
            for dy in (-0.05, 0.12):
                d.line([(hx + sx * hr * 0.35, hy + hr * (0.3 + dy)), (hx + sx * hr * 1.05, hy + hr * (0.22 + dy * 2))], fill=INK, width=int(lw * 0.6))
    critter(d, cx, by, s, b, (250, 165, 75), (255, 228, 190), cat_ears((250, 165, 75), (255, 190, 200)),
            nose=(240, 110, 130), tail=curl_tail((250, 165, 75)), extra=whiskers)


def ch_monkey(d, cx, by, s, b):
    def face(d, hx, hy, hr, lw):
        E(d, hx, hy + hr * 0.12, hr * 0.78, hr * 0.68, (240, 204, 165), 0)
    def ears(d, hx, hy, hr, lw):
        for sx in (-1, 1):
            E(d, hx + sx * hr * 1.0, hy, hr * 0.3, hr * 0.3, (150, 96, 60), lw)
            E(d, hx + sx * hr * 1.0, hy, hr * 0.16, hr * 0.16, (240, 204, 165), 0)
    critter(d, cx, by, s, b, (150, 96, 60), (240, 204, 165), ears, tail=curl_tail((150, 96, 60)), extra=face,
            nose=(110, 70, 50))


def ch_lion(d, cx, by, s, b):
    def mane(d, hx, hy, hr, lw):
        for k in range(14):
            a = k / 14 * 2 * math.pi
            E(d, hx + math.cos(a) * hr * 1.05, hy + math.sin(a) * hr * 1.0, hr * 0.38, hr * 0.38, (215, 120, 45), lw)
        E(d, hx, hy, hr * 1.1, hr * 1.05, (215, 120, 45), 0)
        for sx in (-1, 1):
            E(d, hx + sx * hr * 0.75, hy - hr * 0.75, hr * 0.22, hr * 0.22, (250, 200, 90), lw)
    critter(d, cx, by, s, b, (250, 200, 90), (255, 232, 170), mane, muzzle=(255, 236, 190), nose=(150, 80, 60),
            tail=curl_tail((250, 200, 90)))


def ch_elephant(d, cx, by, s, b):
    col = (160, 180, 212)
    def ears(d, hx, hy, hr, lw):
        for sx in (-1, 1):
            E(d, hx + sx * hr * 1.0, hy + hr * 0.05, hr * 0.62, hr * 0.75, col, lw)
            E(d, hx + sx * hr * 1.0, hy + hr * 0.05, hr * 0.4, hr * 0.52, (240, 190, 205), 0)
    def trunk(d, hx, hy, hr, lw):
        for k in range(6):
            E(d, hx + math.sin(k * 0.5) * hr * 0.12 * k / 3, hy + hr * (0.35 + k * 0.17), hr * (0.2 - k * 0.012), hr * 0.13, col, lw if k == 5 else 0)
        d.line([(hx - hr * 0.2, hy + hr * 0.3), (hx - hr * 0.13, hy + hr * 1.2)], fill=INK, width=int(lw))
        d.line([(hx + hr * 0.2, hy + hr * 0.3), (hx + hr * 0.25, hy + hr * 1.2)], fill=INK, width=int(lw))
    critter(d, cx, by, s, b, col, (200, 212, 232), ears, nose=None, extra=trunk)


def ch_owl(d, cx, by, s, b):
    lw = max(4, s * 0.016)
    col, belly = (150, 112, 190), (225, 205, 240)
    for sx in (-1, 1):
        d.polygon([(cx + sx * s * 0.08, by - s * 0.82), (cx + sx * s * 0.27, by - s * 0.88), (cx + sx * s * 0.22, by - s * 0.66)], fill=col, outline=INK, width=int(lw))
    E(d, cx, by - s * 0.42, s * 0.27, s * 0.4, col, lw)
    E(d, cx, by - s * 0.3, s * 0.18, s * 0.24, belly, 0)
    for k in range(3):
        for j in range(-1, 2):
            x, y = cx + j * s * 0.07, by - s * (0.38 - k * 0.08)
            d.arc([x - s * 0.03, y - s * 0.02, x + s * 0.03, y + s * 0.03], 20, 160, fill=mix(col, belly, 0.4), width=int(lw * 0.6))
    for sx in (-1, 1):
        E(d, cx + sx * s * 0.27, by - s * 0.4, s * 0.07, s * 0.18, mix(col, INK, 0.15), lw)
        E(d, cx + sx * s * 0.11, by - s * 0.6, s * 0.11, s * 0.11, (255, 255, 255), lw)
        E(d, cx + sx * s * 0.08, by - s * 0.02, s * 0.06, s * 0.03, (250, 160, 50), lw * 0.7)
    eyes(d, cx, by - s * 0.6, s * 0.11, s * 0.05, b, lw)
    d.polygon([(cx - s * 0.035, by - s * 0.52), (cx + s * 0.035, by - s * 0.52), (cx, by - s * 0.46)], fill=(250, 160, 50), outline=INK)


def ch_duck(d, cx, by, s, b):
    lw = max(4, s * 0.016)
    col = (255, 214, 70)
    E(d, cx, by - s * 0.22, s * 0.25, s * 0.22, col, lw)
    E(d, cx + s * 0.13, by - s * 0.25, s * 0.12, s * 0.08, mix(col, INK, 0.08), lw)
    for sx in (-1, 1):
        E(d, cx + sx * s * 0.09, by - s * 0.01, s * 0.08, s * 0.03, (250, 140, 40), lw * 0.7)
    E(d, cx, by - s * 0.56, s * 0.18, s * 0.18, col, lw)
    d.polygon([(cx - s * 0.03, by - s * 0.73), (cx + s * 0.02, by - s * 0.8), (cx + s * 0.04, by - s * 0.72)], fill=col, outline=INK, width=int(lw * 0.7))
    E(d, cx, by - s * 0.5, s * 0.1, s * 0.04, (250, 140, 40), lw)
    eyes(d, cx, by - s * 0.6, s * 0.07, s * 0.03, b, lw)
    blush(d, cx, by - s * 0.53, s * 0.13, s * 0.025, col)


def ch_turtle(d, cx, by, s, b):
    lw = max(4, s * 0.016)
    shell, skin = (70, 165, 95), (150, 215, 120)
    for x in (-0.2, 0.15):
        E(d, cx + s * x, by - s * 0.06, s * 0.07, s * 0.07, skin, lw)
    E(d, cx + s * 0.38, by - s * 0.3, s * 0.15, s * 0.14, skin, lw)
    d.chord([cx - s * 0.36, by - s * 0.6, cx + s * 0.3, by + s * 0.02], 180, 360, fill=shell, outline=INK, width=int(lw))
    d.rectangle([cx - s * 0.36, by - s * 0.3, cx + s * 0.3, by - s * 0.24], fill=mix(shell, (255, 255, 255), 0.4), outline=INK, width=int(lw * 0.7))
    for x, y in ((-0.17, -0.42), (0.05, -0.45), (-0.05, -0.34), (0.18, -0.36), (-0.25, -0.33)):
        E(d, cx + s * x, by + s * y, s * 0.06, s * 0.045, mix(shell, (255, 255, 255), 0.25), 0)
    eyes(d, cx + s * 0.42, by - s * 0.33, s * 0.0, s * 0.03, b, lw)
    smile(d, cx + s * 0.44, by - s * 0.27, s * 0.04, lw * 0.7)


def ch_crocodile(d, cx, by, s, b):
    lw = max(4, s * 0.016)
    g, gl = (80, 170, 90), (170, 220, 140)
    d.polygon([(cx - s * 0.25, by - s * 0.25), (cx - s * 0.62, by - s * 0.08), (cx - s * 0.25, by - s * 0.07)], fill=g, outline=INK, width=int(lw))
    for x in (-0.18, 0.12):
        E(d, cx + s * x, by - s * 0.05, s * 0.06, s * 0.06, g, lw)
    E(d, cx, by - s * 0.2, s * 0.32, s * 0.15, g, lw)
    E(d, cx, by - s * 0.15, s * 0.24, s * 0.07, gl, 0)
    d.rounded_rectangle([cx + s * 0.15, by - s * 0.32, cx + s * 0.62, by - s * 0.18], radius=int(s * 0.06), fill=g, outline=INK, width=int(lw))
    for k in range(5):
        x = cx + s * (0.3 + k * 0.06)
        d.polygon([(x, by - s * 0.185), (x + s * 0.025, by - s * 0.15), (x + s * 0.05, by - s * 0.185)], fill=(255, 255, 255), outline=INK)
    for x in (0.22, 0.34):
        E(d, cx + s * x, by - s * 0.34, s * 0.05, s * 0.05, g, lw)
    eyes(d, cx + s * 0.28, by - s * 0.35, s * 0.06, s * 0.022, b, lw * 0.8)


def human(skin, hair, shirt, style):
    def f(d, cx, by, s, b):
        lw = max(4, s * 0.016)
        pants = (70, 90, 150) if style != "king" else (150, 40, 60)
        for sx in (-1, 1):
            d.rounded_rectangle([cx + sx * s * 0.07 - s * 0.05, by - s * 0.25, cx + sx * s * 0.07 + s * 0.05, by - s * 0.02], radius=int(s * 0.03), fill=skin if style == "farmer" else pants, outline=INK, width=int(lw))
            E(d, cx + sx * s * 0.08, by - s * 0.02, s * 0.07, s * 0.03, (90, 60, 50), lw * 0.7)
        if style == "farmer":   # sarong
            d.rounded_rectangle([cx - s * 0.17, by - s * 0.33, cx + s * 0.17, by - s * 0.12], radius=int(s * 0.04), fill=(60, 120, 200), outline=INK, width=int(lw))
        if style == "king":     # robe
            d.polygon([(cx - s * 0.16, by - s * 0.5), (cx + s * 0.16, by - s * 0.5), (cx + s * 0.26, by - s * 0.04), (cx - s * 0.26, by - s * 0.04)], fill=(150, 40, 60), outline=INK, width=int(lw))
        d.rounded_rectangle([cx - s * 0.16, by - s * 0.52, cx + s * 0.16, by - s * 0.24], radius=int(s * 0.08), fill=shirt, outline=INK, width=int(lw))
        for sx in (-1, 1):
            d.rounded_rectangle([cx + sx * s * 0.2 - s * 0.045, by - s * 0.5, cx + sx * s * 0.2 + s * 0.045, by - s * 0.3], radius=int(s * 0.04), fill=shirt, outline=INK, width=int(lw))
            E(d, cx + sx * s * 0.2, by - s * 0.28, s * 0.04, s * 0.04, skin, lw * 0.8)
        hx, hy, hr = cx, by - s * 0.7, s * 0.2
        if style == "girl":
            for sx in (-1, 1):
                E(d, hx + sx * hr * 1.05, hy + hr * 0.25, hr * 0.28, hr * 0.42, hair, lw)
        E(d, hx, hy, hr, hr, skin, lw)
        if style in ("boy", "girl", "king"):
            d.chord([hx - hr * 1.02, hy - hr * 1.05, hx + hr * 1.02, hy + hr * 0.5], 180, 360, fill=hair, outline=INK, width=int(lw))
        if style == "farmer":   # head cloth
            d.chord([hx - hr * 1.05, hy - hr * 1.1, hx + hr * 1.05, hy + hr * 0.45], 180, 360, fill=(250, 250, 245), outline=INK, width=int(lw))
            d.line([(hx - hr, hy - hr * 0.3), (hx + hr, hy - hr * 0.3)], fill=(220, 80, 70), width=int(lw * 1.5))
            d.arc([hx - hr * 0.35, hy + hr * 0.35, hx + hr * 0.35, hy + hr * 0.75], 200, 340, fill=INK, width=int(lw))  # moustache
        if style == "king":
            pts = [(hx - hr * 0.7, hy - hr * 0.75), (hx - hr * 0.75, hy - hr * 1.45), (hx - hr * 0.35, hy - hr * 1.05), (hx, hy - hr * 1.55),
                   (hx + hr * 0.35, hy - hr * 1.05), (hx + hr * 0.75, hy - hr * 1.45), (hx + hr * 0.7, hy - hr * 0.75)]
            d.polygon(pts, fill=(250, 205, 50), outline=INK, width=int(lw))
            E(d, hx, hy - hr * 1.0, hr * 0.1, hr * 0.1, (230, 60, 80), 0)
        eyes(d, hx, hy + hr * 0.05, hr * 0.38, hr * 0.13, b, lw)
        blush(d, hx, hy + hr * 0.4, hr * 0.6, hr * 0.12, skin)
        smile(d, hx, hy + hr * 0.45, hr * 0.2, lw * 0.8)
    return f


CAST = {"bunny": ch_bunny, "bear": ch_bear, "cat": ch_cat, "monkey": ch_monkey, "lion": ch_lion,
        "elephant": ch_elephant, "owl": ch_owl, "duck": ch_duck, "turtle": ch_turtle, "crocodile": ch_crocodile,
        "boy": human((150, 100, 70), (40, 30, 30), (240, 90, 80), "boy"),
        "girl": human((175, 120, 85), (45, 30, 30), (250, 180, 60), "girl"),
        "king": human((185, 130, 95), (40, 30, 30), (250, 205, 60), "king"),
        "farmer": human((140, 95, 65), (40, 30, 30), (250, 250, 245), "farmer")}
SIDE_VIEW = {"turtle", "crocodile"}
SIZE = {"elephant": 1.15, "crocodile": 1.0, "turtle": 0.8, "duck": 0.7, "owl": 0.85, "king": 1.1, "farmer": 1.1}

_sprites = {}


def sprite(name, s, blink, flip, talk=False):
    global MOUTH_OPEN
    key = (name, s, blink, flip, talk)
    if key not in _sprites:
        im = Image.new("RGBA", (int(s * 1.5), int(s * 1.25)), (0, 0, 0, 0))
        MOUTH_OPEN = talk
        CAST[name](ImageDraw.Draw(im), im.width / 2, im.height - s * 0.06, s, blink)
        MOUTH_OPEN = False
        if flip:
            im = im.transpose(Image.FLIP_LEFT_RIGHT)
        _sprites[key] = im
    return _sprites[key]


# ---------------------------------------------------------------- props (counting)
def prop(name, r, color=None):
    im = Image.new("RGBA", (int(r * 2.6), int(r * 2.6)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c, lw = im.width / 2, max(4, r * 0.08)
    col = COLORS.get(color) if color else None
    if name in ("apple", "mango"):
        f = col or ((235, 60, 60) if name == "apple" else (250, 180, 50))
        E(d, c, c + r * 0.1, r, r * (0.9 if name == "apple" else 0.75), f, lw)
        d.line([(c, c - r * 0.75), (c + r * 0.1, c - r * 1.1)], fill=(110, 70, 40), width=int(lw * 1.3))
        E(d, c + r * 0.35, c - r * 0.95, r * 0.28, r * 0.13, (80, 180, 80), lw * 0.7)
        E(d, c - r * 0.35, c - r * 0.2, r * 0.18, r * 0.12, mix(f, (255, 255, 255), 0.5), 0)
    elif name == "coconut":
        E(d, c, c, r * 0.95, r * 0.9, col or (130, 85, 50), lw)
        for dx in (-0.25, 0, 0.25):
            E(d, c + r * dx, c - r * 0.3, r * 0.08, r * 0.08, INK, 0)
    elif name == "star":
        f = col or (255, 210, 60)
        pts = [(c + math.cos(math.pi / 2 + k * math.pi / 5) * (r if k % 2 == 0 else r * 0.45),
                c - math.sin(math.pi / 2 + k * math.pi / 5) * (r if k % 2 == 0 else r * 0.45)) for k in range(10)]
        d.polygon(pts, fill=f, outline=INK, width=int(lw))
    elif name == "balloon":
        f = col or (60, 140, 235)
        d.line([(c, c + r * 0.9), (c - r * 0.15, c + r * 1.3)], fill=INK, width=int(lw * 0.6))
        E(d, c, c - r * 0.05, r * 0.8, r * 0.95, f, lw)
        E(d, c - r * 0.3, c - r * 0.4, r * 0.15, r * 0.25, mix(f, (255, 255, 255), 0.55), 0)
    elif name == "fish":
        f = col or (250, 140, 50)
        d.polygon([(c - r * 0.6, c), (c - r * 1.1, c - r * 0.5), (c - r * 1.1, c + r * 0.5)], fill=f, outline=INK, width=int(lw))
        E(d, c + r * 0.1, c, r * 0.85, r * 0.55, f, lw)
        E(d, c + r * 0.5, c - r * 0.12, r * 0.1, r * 0.1, INK, 0)
    elif name == "flower":
        f = col or (245, 120, 175)
        for k in range(6):
            a = k * math.pi / 3
            E(d, c + math.cos(a) * r * 0.55, c + math.sin(a) * r * 0.55, r * 0.42, r * 0.42, f, lw)
        E(d, c, c, r * 0.38, r * 0.38, (255, 210, 60), lw)
    elif name == "heart":
        f = col or (240, 80, 110)
        E(d, c - r * 0.42, c - r * 0.25, r * 0.5, r * 0.5, f, 0)
        E(d, c + r * 0.42, c - r * 0.25, r * 0.5, r * 0.5, f, 0)
        d.polygon([(c - r * 0.9, c - r * 0.1), (c + r * 0.9, c - r * 0.1), (c, c + r * 0.9)], fill=f)
    else:  # ball
        f = col or (60, 120, 235)
        E(d, c, c, r * 0.9, r * 0.9, f, lw)
        d.chord([c - r * 0.9, c - r * 0.9, c + r * 0.9, c + r * 0.9], 200, 340, fill=(255, 255, 255))
        d.ellipse([c - r * 0.9, c - r * 0.9, c + r * 0.9, c + r * 0.9], outline=INK, width=int(lw))
    return im


# ---------------------------------------------------------------- scenes: sky (animated) + land (static)
def hills(d, rnd, base, amp, col, n=3):
    pts = [(0, H)]
    ph = rnd.uniform(0, 6)
    for x in range(0, W + 40, 40):
        pts.append((x, base + amp * math.sin(x / W * math.pi * n + ph)))
    pts.append((W, H))
    d.polygon(pts, fill=col, outline=INK, width=5)


def lolli_tree(d, x, y, s, col):
    d.rounded_rectangle([x - s * 0.08, y - s * 0.7, x + s * 0.08, y], radius=int(s * 0.04), fill=(150, 100, 60), outline=INK, width=5)
    for dx, dy, r in ((0, -0.95, 0.38), (-0.25, -0.75, 0.27), (0.25, -0.75, 0.27)):
        E(d, x + s * dx, y + s * dy, s * r, s * r, col, 5)


def palm(d, x, y, s, lean):
    pts = [(x + lean * s * (k / 10) ** 2, y - s * k / 10) for k in range(11)]
    for k in range(10):
        d.line([pts[k], pts[k + 1]], fill=INK, width=int(s * 0.09))
        d.line([pts[k], pts[k + 1]], fill=(170, 120, 70), width=int(s * 0.06))
    tx, ty = pts[-1]
    for a in (-2.6, -2.0, -1.2, -0.5, 0.1, 0.6):
        ex, ey = tx + math.cos(a) * s * 0.45, ty + math.sin(a) * s * 0.3 + s * 0.12
        d.line([(tx, ty), ((tx + ex) / 2, ty - s * 0.08), (ex, ey)], fill=INK, width=int(s * 0.07), joint="curve")
        d.line([(tx, ty), ((tx + ex) / 2, ty - s * 0.08), (ex, ey)], fill=(70, 170, 80), width=int(s * 0.045), joint="curve")
    for dx in (-0.05, 0.05):
        E(d, tx + s * dx, ty + s * 0.05, s * 0.05, s * 0.05, (130, 85, 50), 3)


def hut(d, x, y, s):
    d.rectangle([x - s * 0.45, y - s * 0.5, x + s * 0.45, y], fill=(225, 180, 120), outline=INK, width=5)
    d.polygon([(x - s * 0.62, y - s * 0.45), (x, y - s * 0.95), (x + s * 0.62, y - s * 0.45)], fill=(200, 150, 70), outline=INK, width=5)
    d.rounded_rectangle([x - s * 0.12, y - s * 0.32, x + s * 0.12, y], radius=int(s * 0.05), fill=(140, 90, 55), outline=INK, width=4)
    d.rectangle([x + s * 0.2, y - s * 0.35, x + s * 0.36, y - s * 0.2], fill=(255, 220, 120), outline=INK, width=4)


def cloud(w):
    im = Image.new("RGBA", (int(w * 1.1), int(w * 0.6)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for cx, cy, r in ((0.3, 0.6, 0.2), (0.5, 0.45, 0.27), (0.72, 0.58, 0.2)):
        E(d, w * cx, w * cy, w * r, w * r, (255, 255, 255), 5)
    d.rectangle([w * 0.3, w * 0.55, w * 0.72, w * 0.78], fill=(255, 255, 255))
    d.line([(w * 0.3, w * 0.78), (w * 0.72, w * 0.78)], fill=INK, width=5)
    return im


class Scene:
    def __init__(self, name, seed):
        self.name, rnd = name, random.Random(seed)
        night = name == "night"
        sky = {"meadow": ((110, 195, 250), (200, 235, 255)), "night": ((25, 30, 80), (90, 70, 150)),
               "forest": ((150, 215, 240), (225, 245, 230)), "village": ((250, 200, 140), (255, 235, 190)),
               "river": ((120, 200, 245), (210, 240, 255)), "beach": ((90, 190, 245), (190, 235, 255)),
               "playroom": ((255, 228, 200), (255, 240, 220))}[name]
        self.sky = gradient(W, H, *sky)
        self.land = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(self.land)
        if name == "playroom":
            d.rectangle([0, int(H * 0.66), W, H], fill=(235, 190, 140), outline=INK, width=5)
            for x in range(0, W, 120):
                d.line([(x, int(H * 0.66)), (x - 60, H)], fill=(215, 170, 120), width=4)
            d.rounded_rectangle([80, int(H * 0.28), 420, int(H * 0.47)], radius=20, fill=(255, 255, 255), outline=INK, width=6)
            for k, c in enumerate(((235, 60, 60), (60, 120, 235), (250, 205, 40), (70, 185, 90))):
                E(d, 150 + k * 75, int(H * 0.375), 28, 28, c, 4)
            d.rectangle([640, int(H * 0.3), 980, int(H * 0.32)], fill=(170, 120, 80), outline=INK, width=4)
            for k, c in enumerate(((240, 110, 60), (90, 160, 230), (150, 90, 210))):
                d.rectangle([660 + k * 70, int(H * 0.3) - 110, 715 + k * 70, int(H * 0.3)], fill=c, outline=INK, width=4)
        elif name == "beach":
            d.rectangle([0, int(H * 0.5), W, int(H * 0.66)], fill=(60, 160, 220), outline=INK, width=5)
            for k in range(8):
                y = int(H * 0.53) + k * 30
                x = rnd.randint(0, W)
                d.arc([x - 40, y - 10, x + 40, y + 20], 200, 340, fill=(255, 255, 255), width=4)
            hills(d, rnd, H * 0.66, 18, (250, 220, 150), 2)
            palm(d, W * 0.88, H * 0.7, 520, -90)
        else:
            far = {"night": (60, 70, 130), "village": (130, 170, 120), "forest": (110, 180, 110)}.get(name, (140, 210, 120))
            near = {"night": (40, 90, 110), "village": (120, 195, 90), "forest": (80, 160, 90)}.get(name, (100, 195, 95))
            if name == "village":
                d.polygon([(W * 0.05, H * 0.55), (W * 0.35, H * 0.3), (W * 0.62, H * 0.55)], fill=(150, 160, 200), outline=INK, width=5)
            hills(d, rnd, H * 0.55, 40, far, 2)
            if name == "night":
                hut(d, W * 0.8, H * 0.6, 260)
                d.rectangle([W * 0.8 + 52, H * 0.6 - 91, W * 0.8 + 93, H * 0.6 - 52], fill=(255, 225, 120), outline=INK, width=4)
            hills(d, rnd, H * 0.66, 25, near, 1.5)
            if name == "river":
                pts = [(x, H * 0.6 + 20 * math.sin(x / 140)) for x in range(0, W + 30, 30)]
                pts += [(x, H * 0.69 + 20 * math.sin(x / 140 + 1)) for x in range(W, -30, -30)]
                d.polygon(pts, fill=(80, 170, 230), outline=INK, width=5)
                for k in range(6):
                    x, y = rnd.randint(40, W - 40), rnd.uniform(H * 0.62, H * 0.67)
                    d.arc([x - 30, y - 6, x + 30, y + 10], 200, 340, fill=(220, 245, 255), width=4)
            if name == "village":
                for k in range(5):
                    y = H * 0.68 + k * 26
                    d.line([(0, y), (W, y)], fill=(150, 210, 100), width=6)
                hut(d, W * 0.2, H * 0.64, 280)
                palm(d, W * 0.9, H * 0.68, 560, -100)
                palm(d, W * 0.06, H * 0.69, 420, 70)
            if name in ("meadow", "forest"):
                trees = 2 if name == "meadow" else 4
                for k in range(trees):
                    x = (W * (0.08 + 0.84 * k / max(1, trees - 1)))
                    lolli_tree(d, x, H * 0.67 + rnd.randint(-10, 10), rnd.randint(300, 400), (rnd.randint(60, 100), rnd.randint(170, 200), 90))
            fl = 14 if name != "night" else 0
            for _ in range(fl):
                x, y = rnd.randint(20, W - 20), rnd.uniform(H * 0.7, H * 0.98)
                c = rnd.choice([(245, 120, 175), (255, 210, 60), (255, 255, 255), (150, 90, 210)])
                for k in range(5):
                    a = k * 2 * math.pi / 5
                    E(d, x + math.cos(a) * 11, y + math.sin(a) * 11, 9, 9, c, 0)
                E(d, x, y, 7, 7, (255, 170, 40), 0)
        self.night = night
        self.kind = "fireflies" if night else ("bubbles" if name in ("beach", "playroom") else "butterflies")
        n = {"fireflies": 16, "bubbles": 8, "butterflies": 5}[self.kind]
        self.parts = [(rnd.uniform(0, W), rnd.uniform(H * 0.15, H * 0.7), rnd.uniform(0, 6.3), rnd.uniform(0.6, 1.4),
                       rnd.choice([(245, 120, 175), (255, 200, 60), (150, 110, 230), (90, 180, 240)])) for _ in range(n)]
        self.clouds = [] if name == "playroom" else [
            (cloud(rnd.randint(220, 330)), rnd.uniform(0, W), rnd.uniform(H * 0.12, H * 0.38), rnd.uniform(8, 18))
            for _ in range(0 if night else 3)]
        self.stars = [(rnd.uniform(0, W), rnd.uniform(H * 0.1, H * 0.48), rnd.uniform(6, 14), rnd.uniform(0, 6)) for _ in range(28 if night else 0)]
        self.sun = None if name in ("playroom",) else (W * (0.8 if night else rnd.choice([0.2, 0.8])), H * 0.2)

    def frame(self, t):
        im = self.sky.copy()
        d = ImageDraw.Draw(im)
        if self.sun:
            x, y = self.sun
            if self.night:
                m = Image.new("L", (300, 300), 0)
                md = ImageDraw.Draw(m)
                md.ellipse([40, 40, 260, 260], fill=255)
                md.ellipse([110, 0, 320, 210], fill=0)
                moon = Image.new("RGB", (300, 300), (255, 245, 200))
                edge = m.filter(ImageFilter.MaxFilter(13))
                im.paste(INK, (int(x - 150), int(y - 150)), edge)
                im.paste(moon, (int(x - 150), int(y - 150)), m)
                d.arc([x - 85, y - 15, x - 45, y + 15], 200, 340, fill=INK, width=5)
                smile(d, x - 62, y + 45, 18, 5)
            else:
                for k in range(12):
                    a = k * math.pi / 6 + t * 0.25
                    d.line([(x + math.cos(a) * 120, y + math.sin(a) * 120), (x + math.cos(a) * 165, y + math.sin(a) * 165)], fill=(255, 190, 40), width=14)
                E(d, x, y, 95, 95, (255, 215, 60), 6)
                eyes(d, x, y - 10, 32, 12, int(t * 10) % 37 == 0, 5)
                smile(d, x, y + 30, 22, 5)
        for sx, sy, r, ph in self.stars:
            k = r * (0.7 + 0.3 * math.sin(t * 2.2 + ph))
            pts = [(sx + math.cos(math.pi / 2 + j * math.pi / 4) * (k if j % 2 == 0 else k * 0.35),
                    sy - math.sin(math.pi / 2 + j * math.pi / 4) * (k if j % 2 == 0 else k * 0.35)) for j in range(8)]
            d.polygon(pts, fill=(255, 240, 170))
        for cim, x0, y, sp in self.clouds:
            x = (x0 + t * sp) % (W + cim.width) - cim.width
            im.paste(cim, (int(x), int(y)), cim)
        im.paste(self.land, (0, 0), self.land)
        d = ImageDraw.Draw(im)
        for x0, y0, ph, sp, col in self.parts:
            if self.kind == "fireflies":
                x = x0 + math.sin(t * 0.5 * sp + ph) * 60
                y = y0 + math.sin(t * 0.7 * sp + ph * 2) * 40
                g = 0.5 + 0.5 * math.sin(t * 3 * sp + ph)
                r = 5 + 5 * g
                d.ellipse([x - r * 2.2, y - r * 2.2, x + r * 2.2, y + r * 2.2], fill=mix(self.sky.getpixel((int(x) % W, int(min(H - 1, max(0, y))))), (255, 240, 150), 0.25 * g))
                d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 245, 160))
            elif self.kind == "bubbles":
                y = (y0 - t * 60 * sp) % (H * 0.75)
                x = x0 + math.sin(t * 1.5 + ph) * 30
                r = 14 + 10 * sp
                d.ellipse([x - r, y - r, x + r, y + r], outline=(255, 255, 255), width=4)
                d.ellipse([x - r * 0.5, y - r * 0.6, x - r * 0.1, y - r * 0.2], fill=(255, 255, 255))
            else:
                x = (x0 + t * 45 * sp) % (W + 100) - 50
                y = y0 + math.sin(t * 1.3 * sp + ph) * 70
                f = abs(math.sin(t * 9 * sp + ph))
                ww, hh = 26 * (0.25 + 0.75 * f), 22
                for sx in (-1, 1):
                    d.ellipse([x + sx * ww * 0.15 - ww / 2 + sx * ww / 2, y - hh, x + sx * ww * 0.15 + ww / 2 + sx * ww / 2, y + 4], fill=col, outline=INK, width=3)
                d.line([(x, y - 14), (x, y + 10)], fill=INK, width=4)
        return im


# ---------------------------------------------------------------- text helpers
def wrap(text, f, width):
    words, lines, cur = text.split(), [], ""
    for w_ in words:
        test = (cur + " " + w_).strip()
        if f.getlength(test) <= width or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w_
    if cur:
        lines.append(cur)
    return lines


def outlined(d, xy, text, f, fill, stroke=10, anchor="mm"):
    d.text(xy, text, font=f, fill=fill, anchor=anchor, stroke_width=stroke, stroke_fill=INK)


def caption(im, text, progress):
    d = ImageDraw.Draw(im)
    size = 66
    while True:
        f = font("Fredoka-SemiBold.woff", size)
        lines = wrap(text, f, min(W, 1600) - 220)
        if len(lines) <= 3 or size <= 46:
            break
        size -= 4
    lh = size * 1.28
    ph = lh * len(lines) + 70
    y0 = min(H * 0.9 - ph / 2, H - ph - 40)
    x0, x1 = (70, W - 70) if W < 1600 else (W / 2 - 800, W / 2 + 800)
    d.rounded_rectangle([x0, y0 + 8, x1, y0 + ph + 8], radius=42, fill=mix(INK, (0, 0, 0), 0.3))
    d.rounded_rectangle([x0, y0, x1, y0 + ph], radius=42, fill=(255, 253, 245), outline=INK, width=6)
    total = max(1, len(text))
    done = progress * total
    pos = 0
    for i, ln in enumerate(lines):
        x = W / 2 - f.getlength(ln) / 2
        y = y0 + 35 + i * lh
        for w_ in ln.split(" "):
            col = (235, 95, 60) if pos + len(w_) / 2 <= done else INK
            d.text((x, y), w_, font=f, fill=col)
            x += f.getlength(w_ + " ")
            pos += len(w_) + 1


def label_pill(im, text, col):
    d = ImageDraw.Draw(im)
    f = font("LuckiestGuy-Regular.woff", 54)
    w_ = f.getlength(text) + 80
    d.rounded_rectangle([W / 2 - w_ / 2, 70, W / 2 + w_ / 2, 160], radius=45, fill=col, outline=INK, width=6)
    d.text((W / 2, 120), text, font=f, fill=(255, 255, 255), anchor="mm")


def endcard(t):
    b = brand()
    im = gradient(W, H, (120, 200, 250), (255, 230, 240))
    d = ImageDraw.Draw(im)
    u = min(W, H)
    cy, r = (H * 0.38 if H > W else H * 0.34), u * 0.28
    E(d, W / 2, cy, r, r, (255, 250, 235), 8)
    bun = sprite("bunny", int(u * 0.44), False, False)
    bob = int(math.sin(t * 6) * 12)
    im.paste(bun, (int(W / 2 - bun.width / 2), int(cy + u * 0.22 - bun.height + bob)), bun)
    f = font("LuckiestGuy-Regular.woff", 96 if len(b["name"]) < 18 else 74)
    lines = wrap(b["name"].upper(), f, W - 140)
    y = cy + r + u * 0.1
    for i, ln in enumerate(lines):
        outlined(d, (W / 2, y + i * 100), ln, f, (255, 210, 60), 10)
    f2 = font("Fredoka-SemiBold.woff", 60)
    outlined(d, (W / 2, y + len(lines) * 100 - 10), b.get("tagline", ""), f2, (255, 255, 255), 7)
    return im


# ---------------------------------------------------------------- audio
def tts(text, voice, out_wav, work, pace):
    raw = os.path.join(work, "raw.wav")
    subprocess.run([sys.executable, "-m", "piper", "-m", os.path.join(VOICE_DIR, VOICES[voice]), "-f", raw,
                    "--length-scale", str(pace), "--sentence-silence", "0.3"], input=text.encode(), check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-af", "highpass=f=80,volume=1.5", "-ac", "1",
                    "-ar", str(RATE), "-sample_fmt", "s16", out_wav], check=True)
    with wave.open(out_wav) as wf:
        return wf.getnframes() / wf.getframerate()


def music(total, seed, bpm, out_wav):
    """A soft music-box tune on a pentatonic scale, looped under the voice."""
    rnd = random.Random(seed)
    scale = [0, 2, 4, 7, 9, 12, 14, 16]
    root = 523.25 * 2 ** (rnd.choice([-5, -3, 0, 2]) / 12)
    beat = 60 / bpm
    phrase = [rnd.choice(scale) for _ in range(16)]
    phrase[7], phrase[15] = 0, 0
    n = int(total * RATE)
    out = np.zeros(n)
    tt = np.arange(int(RATE * beat * 2.5)) / RATE
    env = np.exp(-tt * 3.2)
    def note(f, at, vol):
        i = int(at * RATE)
        tone = (np.sin(2 * np.pi * f * tt) + 0.35 * np.sin(4 * np.pi * f * tt) + 0.1 * np.sin(6 * np.pi * f * tt)) * env * vol
        j = min(n, i + len(tone))
        if i < n:
            out[i:j] += tone[: j - i]
    t, k = 0.0, 0
    while t < total:
        st = phrase[k % 16]
        note(root * 2 ** (st / 12), t, 0.5)
        if k % 4 == 0:
            note(root / 2 * 2 ** ([0, 7, 9, 5][(k // 4) % 4] / 12), t, 0.35)
        t += beat
        k += 1
    fade = np.clip((total - np.arange(n) / RATE) / 1.5, 0, 1)
    out = out / (np.abs(out).max() + 1e-9) * 0.16 * fade
    with wave.open(out_wav, "w") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(RATE)
        wf.writeframes((out * 32767).astype("<i2").tobytes())


def pop_sound(n_total, times):
    out = np.zeros(n_total)
    tt = np.arange(int(RATE * 0.12)) / RATE
    tone = np.sin(2 * np.pi * (700 + 2500 * tt) * tt) * np.exp(-tt * 30) * 0.25
    for at in times:
        i = int(at * RATE)
        j = min(n_total, i + len(tone))
        if i < n_total:
            out[i:j] += tone[: j - i]
    return out


# ---------------------------------------------------------------- main
def set_format(fmt):
    global W, H, GROUND
    W, H = (1080, 1920) if fmt == "short" else (1920, 1080)
    GROUND = int(H * 0.735)
    _sprites.clear()


def ease_out(x):
    x = min(1, max(0, x))
    return 1 - (1 - x) ** 3


def ease_back(x):
    x = min(1, max(0, x))
    c = 1.70158
    return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2


def act(do, u, s):
    """Offsets (dx, lift, angle, scale) of a cartoon move, u seconds after it starts."""
    if do == "jump" and u < 0.9:
        return 0, abs(math.sin(math.pi * u / 0.45)) * s * 0.42, 0, 1
    if do == "shake" and u < 1.1:
        return math.sin(u * 42) * s * 0.07, 0, math.sin(u * 30) * 7, 1
    if do == "spin" and u < 0.8:
        return 0, math.sin(math.pi * u / 0.8) * s * 0.35, 360 * ease_out(u / 0.8), 1
    if do == "fall" and u < 0.9:
        f = 1 - (u / 0.4) ** 2 if u < 0.4 else abs(math.sin(math.pi * (u - 0.4) / 0.25)) * 0.12
        return 0, max(0, f) * H * 0.55, 0, 1
    if do == "grow" and u < 0.6:
        return 0, 0, 0, 0.35 + 0.65 * ease_back(u / 0.6)
    return 0, 0, 0, 1


def set_piece(name, w):
    """(back, front, seat height, inner width) images of a boat or bed, w pixels wide."""
    w = int(w); h = int(w * 0.62)
    back, front = (Image.new("RGBA", (w, h), (0, 0, 0, 0)) for _ in range(2))
    b, f = ImageDraw.Draw(back), ImageDraw.Draw(front)
    if name == "boat":
        f.polygon([(8, h * .55), (w - 8, h * .55), (w * .84, h - 8), (w * .16, h - 8)], fill=(225, 80, 70), outline=INK, width=8)
        f.rounded_rectangle([4, h * .5, w - 4, h * .63], radius=16, fill=(255, 210, 90), outline=INK, width=8)
        return back, front, h * .36, .8
    b.rounded_rectangle([6, h * .02, w * .1, h - 6], radius=18, fill=(170, 110, 65), outline=INK, width=8)
    f.rounded_rectangle([w * .04, h * .62, w * .96, h * .9], radius=26, fill=(110, 170, 245), outline=INK, width=8)
    f.rounded_rectangle([w * .07, h * .52, w * .3, h * .68], radius=22, fill=(255, 255, 255), outline=INK, width=8)
    f.rounded_rectangle([w * .9, h * .42, w - 6, h - 6], radius=18, fill=(170, 110, 65), outline=INK, width=8)
    return back, front, h * .36, .7


def icon(im, name, tt):
    r_ = int(min(W, H) * 0.2)
    o = Image.new("RGBA", (r_ * 2, r_ * 2), (0, 0, 0, 0)); d = ImageDraw.Draw(o)
    if name == "toothbrush":
        d.rounded_rectangle([r_ * .1, r_ * .95, r_ * 1.9, r_ * 1.2], radius=20, fill=(70, 190, 230), outline=INK, width=8)
        d.rounded_rectangle([r_ * .15, r_ * .6, r_ * .75, r_ * .98], radius=10, fill=(255, 255, 255), outline=INK, width=8)
    elif name == "book":
        for x0, x1, c in ((.15, 1, (250, 120, 110)), (1, 1.85, (255, 160, 90))):
            d.polygon([(r_ * x0, r_ * .5), (r_ * x1, r_ * .65), (r_ * x1, r_ * 1.55), (r_ * x0, r_ * 1.4)] if x0 < 1 else
                      [(r_ * x0, r_ * .65), (r_ * x1, r_ * .5), (r_ * x1, r_ * 1.4), (r_ * x0, r_ * 1.55)], fill=c, outline=INK, width=8)
    else:
        for i in range(6):
            q = r_ * (.18 + .05 * (i % 3)); x = r_ * (.4 + .24 * i); y = r_ * (1 + .55 * math.sin(tt * 2.5 + i * 1.9))
            d.ellipse([x - q, y - q, x + q, y + q], fill=(200, 235, 255, 210), outline=INK, width=6)
    o = o.rotate(math.sin(tt * 9) * (14 if name == "toothbrush" else 5), resample=Image.BICUBIC)
    im.paste(o, (int(W / 2 - r_), int(H * 0.22 - r_)), o)


def draw_cast(im, names, tt, speaker=None, speaking=False, base=None, mouth=False, enter=(), since=0.0, actions=None, stage=None):
    """Characters stand on the ground, sway, blink; the speaker hops and moves its mouth with the voice;
    names in `enter` walk/hop in from the nearest side during the first 0.6 s after `since`."""
    xs = {1: [0.5], 2: [0.3, 0.7], 3: [0.2, 0.5, 0.8]}.get(len(names), [])
    if base is None:
        base = (600 if len(names) < 3 else 400) if H > W else (500 if len(names) < 3 else 410)
    actions = actions or {}
    seat, tilt = 0, 0
    if stage:
        sw = W * (0.95 if H > W else 0.6) * stage.get("scale", 1.0)
        back, front, seat, inner = set_piece(stage.get("name", "boat"), sw)
        tilt = math.sin(tt * 6) * 9 if stage.get("wobble") else math.sin(tt * 1.6) * (1.2 if stage.get("name") == "boat" else 0)
        n = max(1, len(names))
        xs = [0.5 + ((k + 0.5) / n - 0.5) * inner * sw / W for k in range(n)]
        base = min(base, 520 if n == 1 else (430 if n < 3 else 1350 / n * (W / 1080 if H > W else 1.2)))
        def put(o):
            o = o.rotate(tilt, resample=Image.BICUBIC)
            im.paste(o, (int(W / 2 - o.width / 2), int(GROUND + 40 - o.height)), o)
        put(back)
    for k, (nm, xf) in enumerate(zip(names, xs)):
        if nm not in CAST:
            continue
        s = int(base * SIZE.get(nm, 1.0))
        talk = speaking and speaker == nm
        blink = (tt + k * 1.3) % 3.7 < 0.13
        flip = nm in SIDE_VIEW and xf > 0.5
        sp = sprite(nm, s, blink, flip, talk and mouth)
        x = W * xf
        lift = abs(math.sin(tt * (7.5 if talk else 2.4) + k * 1.7)) * s * (0.05 if talk else 0.012)
        ang = math.sin(tt * 1.7 + k * 2.1) * (4.0 if talk else 2.2)
        if nm in enter and tt - since < 0.6:
            e = ease_out((tt - since) / 0.6)
            side = -1 if xf <= 0.5 else 1
            x += side * (1 - e) * (W * 0.5 + sp.width)
            lift += abs(math.sin((tt - since) * 16)) * s * 0.08 * (1 - e)
        dx = 0
        if nm in actions:
            dx, up, turn, sc = act(actions[nm], tt - since, s)
            lift += up
            if sc != 1:
                sp = sp.resize((max(2, int(sp.width * sc)), max(2, int(sp.height * sc))))
            if turn:
                sp = sp.rotate(turn, resample=Image.BICUBIC)
        x += dx
        lift += seat + (math.sin(math.radians(tilt)) * (W / 2 - x) * -1 if stage else 0)
        if abs(ang) > 0.3:
            sp = sp.rotate(ang, resample=Image.BICUBIC, expand=True, center=(sp.width / 2, sp.height))
        im.paste(sp, (int(x - sp.width / 2), int(GROUND - sp.height + s * 0.06 - lift)), sp)
    if stage:
        put(front)
        if stage.get("name", "boat") == "boat":  # water in front of the hull
            for k, c in enumerate(((95, 185, 240), (60, 150, 225))):
                y0 = GROUND - 45 + k * 55
                pts = [(x, y0 + 14 * math.sin(x / 90 + tt * (3 - k) + k * 2)) for x in range(0, W + 40, 40)]
                ImageDraw.Draw(im).polygon(pts + [(W, H), (0, H)], fill=c)


def thumbnail(story, path):
    """1280x720 thumbnail: first scene + cast + big title (for long videos)."""
    set_format("long")
    first = next((ln for ln in story["lines"] if isinstance(ln, dict) and ln.get("scene")), {})
    cast = next((ln["cast"] for ln in story["lines"] if isinstance(ln, dict) and ln.get("cast")), [])[:3]
    im = Scene(first.get("scene", "meadow"), 7).frame(0.0)
    draw_cast(im, cast, 0.5, base=560)
    d = ImageDraw.Draw(im)
    f = font("LuckiestGuy-Regular.woff", 150)
    lines = wrap(story.get("title", "").upper(), f, W - 160)[:2]
    for i, ln in enumerate(lines):
        outlined(d, (W / 2, 150 + i * 160), ln, f, (255, 215, 60), 16)
    im.resize((1280, 720), Image.LANCZOS).save(path, quality=90)


def main(story_path, out_path, thumb=None, endcard_on=True, fmt=None):
    """endcard_on=False ends with a short tail instead of the end card (used for compilations);
    fmt overrides the story's "format" ("short" / "long")."""
    story = json.load(open(story_path))
    fmt = fmt or story.get("format", "short")
    if thumb:
        thumbnail(story, thumb)
    set_format(fmt)
    kind = story.get("kind", "bedtime")
    voice = story.get("voice", "lessac")
    pace = {"bedtime": 1.12, "learning": 1.0, "folktale": 1.05}.get(kind, 1.05)
    seed = sum(map(ord, story.get("title", story_path)))
    work = tempfile.mkdtemp()

    short = fmt == "short"
    endcard_on = endcard_on and not short
    items, scene, cast, stage = [], "meadow", [], None
    for ln in story["lines"]:
        if isinstance(ln, str):
            ln = {"text": ln}
        scene = ln.get("scene", scene)
        stage = ln.get("set", stage)
        cast = ln.get("cast", cast)[:5 if stage else 3]
        a = ln.get("action") or []
        a = {q["who"]: q["do"] for q in (a if isinstance(a, list) else [a])}
        if not a and not items and cast:
            a = {cast[0]: "jump"}
        items.append({"text": ln["text"], "say": ln.get("say", ln["text"]), "scene": scene, "cast": list(cast),
                      "speaker": ln.get("speaker"), "count": ln.get("count"), "big": ln.get("big"),
                      "set": stage, "action": a, "icon": ln.get("icon")})

    lead = 0.08 if short else 0.3
    t, pcm = lead, bytearray(b"\x00\x00" * int(RATE * lead))
    for i, it in enumerate(items):
        wav = os.path.join(work, f"n{i:03d}.wav")
        it["speech"] = tts(it["say"], voice, wav, work, pace)
        it["gap"] = (0.22 if kind != "bedtime" else 0.32) if short else (0.45 if kind != "bedtime" else 0.6)
        if it["count"]:
            it["gap"] += 0.4
        it["start"] = t
        with wave.open(wav) as wf:
            pcm += wf.readframes(wf.getnframes())
        pcm += b"\x00\x00" * int(RATE * it["gap"])
        t += it["speech"] + it["gap"]
    story_end = t
    tail = END_SECONDS if endcard_on else (0.35 if short else 0.8)
    total = t + tail
    pcm += b"\x00\x00" * int(RATE * tail)
    voice_arr = np.frombuffer(bytes(pcm), dtype="<i2").astype(np.float64) / 32767
    hop = RATE // FPS
    nfr = len(voice_arr) // hop
    env = np.sqrt((voice_arr[: nfr * hop].reshape(nfr, hop) ** 2).mean(axis=1))
    mouth_th = max(0.02, np.percentile(env[env > 0.005], 35) if (env > 0.005).any() else 0.02)
    prev_cast, prev_sc, run_start = [], None, 0.0
    for it in items:
        if it["scene"] != prev_sc:
            run_start = it["start"]
            it["enter"] = set(it["cast"])
        else:
            it["enter"] = set(it["cast"]) - set(prev_cast)
        it["scene_start"] = run_start
        if it is items[0]:
            it["enter"] = set()
        prev_cast, prev_sc = it["cast"], it["scene"]
    scene_end = {}
    for it in items:
        scene_end[it["scene_start"]] = it["start"] + it["speech"] + it["gap"]

    pops = []
    for it in items:
        if it["count"]:
            n = int(it["count"].get("n", 1))
            pops += [it["start"] + it["speech"] * (k + 0.3) / (n + 0.3) for k in range(n)]
    mus = os.path.join(work, "music.wav")
    music(total, seed, {"bedtime": 76, "learning": 104, "folktale": 90}.get(kind, 90), mus)
    with wave.open(mus) as wf:
        m = np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2").astype(np.float64) / 32767
    n = min(len(voice_arr), len(m))
    mixw = voice_arr[:n] + m[:n] + pop_sound(n, pops)
    for it in items:
        if it["action"]:
            i0, bt = int(it["start"] * RATE), np.arange(int(RATE * 0.35)) / RATE
            bo = np.sin(2 * np.pi * (170 * bt + 9 * np.sin(2 * np.pi * 9 * bt) + 260 * bt ** 2)) * np.exp(-bt * 9) * 0.3
            j0 = min(n, i0 + len(bo))
            mixw[i0:j0] += bo[:max(0, j0 - i0)]
    mixw = np.clip(mixw, -0.98, 0.98)
    audio = os.path.join(work, "mix.wav")
    with wave.open(audio, "w") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(RATE)
        wf.writeframes((mixw * 32767).astype("<i2").tobytes())

    scenes = {}
    label, lcol = LABELS.get(kind, LABELS["bedtime"])
    title_font = font("LuckiestGuy-Regular.woff", 104)
    title_lines = wrap(story.get("title", "").upper(), title_font, W - 140)[:3]
    big_font = font("LuckiestGuy-Regular.woff", 260)
    num_font = font("LuckiestGuy-Regular.woff", 170)
    props = {}
    frames = math.ceil(total * FPS)
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                           "-r", str(FPS), "-i", "-", "-i", audio, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", out_path],
                          stdin=subprocess.PIPE)
    prev_scene, fade_from, fade_at = None, None, -9
    last = None
    for fi in range(frames):
        tt = fi / FPS
        if tt >= story_end and endcard_on:
            im = endcard(tt)
            if tt - story_end < 0.35 and last is not None:
                im = Image.blend(last, im, (tt - story_end) / 0.35)
            ff.stdin.write(im.tobytes())
            continue
        idx = max(i for i, it in enumerate(items) if it["start"] <= tt or i == 0)
        it = items[idx]
        if it["scene"] not in scenes:
            scenes[it["scene"]] = Scene(it["scene"], seed + len(scenes))
        im = scenes[it["scene"]].frame(tt)
        fi_env = env[min(fi, len(env) - 1)]
        draw_cast(im, it["cast"], tt, it["speaker"], tt < it["start"] + it["speech"],
                  mouth=fi_env > mouth_th, enter=it["enter"], since=it["start"] if idx else 0.0, actions=it["action"], stage=it["set"])
        if it["icon"]:
            icon(im, it["icon"], tt)
        # slow camera push-in across each scene
        span = max(1.0, scene_end[it["scene_start"]] - it["scene_start"])
        z = 1.0 + 0.07 * min(1, max(0, (tt - it["scene_start"]) / span))
        if short:  # cut closer / wider on every line, with a quick punch-in on the first
            z = (1.0, 1.14)[idx % 2] + 0.05 * min(1, (tt - it["start"]) / max(0.5, it["speech"]))
            if idx == 0:
                z += 0.22 * (1 - ease_out(tt / 0.5))
        cw, ch = W / z, H / z
        px = max(0.0, min(W - cw, (W - cw) / 2 + math.sin(it["scene_start"]) * (W - cw) / 2 * 0.8))
        py = max(0.0, (H - ch) * 0.6)
        im = im.resize((W, H), Image.BILINEAR, box=(px, py, px + cw, py + ch))
        d = ImageDraw.Draw(im)
        if not short:
            label_pill(im, label, lcol)
        if idx == 0 and not short and title_lines and not it["count"]:
            a = ease_back(tt / 0.45)
            tf = font("LuckiestGuy-Regular.woff", max(10, int(104 * a))) if a < 0.999 else title_font
            for i, ln in enumerate(title_lines):
                outlined(d, (W / 2, H * (0.32 if H > W else 0.27) + i * 112 + math.sin(tt * 3 + i) * 6), ln, tf, (255, 215, 60), 11)
        if it["count"]:
            c = it["count"]
            n = max(1, min(10, int(c.get("n", 1))))
            key = (c.get("thing", "apple"), c.get("color"))
            if key not in props:
                props[key] = prop(key[0], 70, key[1])
            pim = props[key]
            rows = [n] if n <= 5 else [math.ceil(n / 2), n // 2]
            shown = 0
            for r, cnt in enumerate(rows):
                for j in range(cnt):
                    k = shown
                    at = it["start"] + it["speech"] * (k + 0.3) / (n + 0.3)
                    if tt >= at:
                        e = min(1, (tt - at) / 0.18)
                        sc = 1.25 - 0.25 * e if e < 1 else 1
                        sz = int(pim.width * sc)
                        q = pim.resize((sz, sz))
                        x = W / 2 + (j - (cnt - 1) / 2) * 190
                        y = H * (0.3 if len(rows) == 1 else 0.26 + r * 0.1)
                        im.paste(q, (int(x - sz / 2), int(y - sz / 2)), q)
                    shown += 1
            visible = sum(1 for k in range(n) if tt >= it["start"] + it["speech"] * (k + 0.3) / (n + 0.3))
            if visible and (kind == "learning" or c.get("numbers")):
                outlined(d, (W / 2, H * 0.155) if H > W else (W * 0.1, H * 0.3), str(visible), num_font, (255, 255, 255), 12)
        if it["big"]:
            bcol = COLORS.get(it["big"].get("color", ""), (255, 215, 60))
            e = ease_back((tt - it["start"]) / 0.4)
            bf = font("LuckiestGuy-Regular.woff", max(10, int(260 * e))) if e < 0.999 else big_font
            outlined(d, (W / 2, H * (0.17 if short else 0.33) + math.sin(tt * 4) * 10), it["big"]["text"].upper(), bf, bcol, 14)
        prog = min(1, max(0, (tt - it["start"]) / max(0.1, it["speech"])))
        caption(im, it["text"], prog)
        if prev_scene is not None and it["scene"] != prev_scene:
            fade_from, fade_at = last, tt
        if fade_from is not None and tt - fade_at < 0.35:
            im = Image.blend(fade_from, im, (tt - fade_at) / 0.35)
        prev_scene = it["scene"]
        last = im
        ff.stdin.write(im.tobytes())
    ff.stdin.close()
    ff.wait()
    size = os.path.getsize(out_path) / 1e6
    print(f"{out_path} {total:.1f}s {size:.1f}MB")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
