#!/usr/bin/env python3
"""Render a narrated, faceless horror video from a story JSON.

Usage:
  python3 tools/make_video.py story.json out.mp4 [youtube|facebook]
  youtube  -> last line becomes "Subscribe..." and a 3 s Subscribe end card is added
  facebook -> last line becomes "Follow the page..." and a Follow end card is added

Story JSON:
{
  "title": "The Light Next Door",
  "format": "short",                 # "short" = 1080x1920 (Shorts), "long" = 1920x1080
  "voice": "ryan",                   # "ryan" (US, deep) or "alan" (UK); "sinhala" = espeak-ng Sinhala
  "lang": "en",                      # "si" = Sinhala captions (Noto Sans Sinhala) and Sinhala CTA
  "scenes": ["window", "hallway"],   # optional fallback: 2 scenes split at the midpoint
  # Better: give lines a "scene" to switch pictures as the story moves (new scene starts at that line).
  # Scenes: fog forest hallway window road red static (moods) and
  #         bus figures house phone mirror door (illustrated, with silhouettes) and
  #         photo:<tag> = a realistic photo from photos/index.json (road house bus lane forest
  #         hospital shrine window figures mirror room stairs). Prefer photos; vary them.
  # a line may also set "voice" (e.g. a second speaker)
  "lines": [
    "Every night at 3:07 AM,",                                   # plain line
    {"text": "He was staring at my house.", "red": true},        # red = chilling beat, longer pause
    {"text": "It was 3:07.", "say": "It was three oh seven."},    # "say" = what the voice reads
    {"text": "Then I saw him.", "scene": "figures"}                # switch picture here
  ]
}
Shorts: 18-30 lines, 60-120 s total. Long: 50-90 lines, ~4-7 min.
Needs: ffmpeg (with libass), Pillow, piper-tts (espeak-ng for "sinhala"), and a voice model in $VOICE_DIR
(default /tmp/voices). tools/get_voices.sh downloads them.
"""
import json, math, os, random, subprocess, sys, tempfile, wave
from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONTS = os.path.join(ROOT, "fonts")
VOICE_DIR = os.environ.get("VOICE_DIR", "/tmp/voices")
VOICES = {"ryan": "en-us-ryan-high.onnx", "alan": "en-gb-alan-low.onnx", "sinhala": "espeak:si"}
SCENES = ["fog", "forest", "hallway", "window", "road", "red", "static"]
FPS = 30
RATE = 44100


def run(cmd, **kw):
    subprocess.run(cmd, check=True, **kw)


# ---------------------------------------------------------------- backgrounds
def fog_layer(w, h, rnd, scale=24, blur=40):
    small = Image.new("L", (max(2, w // scale), max(2, h // scale)))
    small.putdata([rnd.randint(0, 255) for _ in range(small.width * small.height)])
    return small.resize((w, h), Image.BICUBIC).filter(ImageFilter.GaussianBlur(blur))


def gradient(w, h, top, bottom):
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    for y in range(h):
        t = y / (h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return im


def tint(layer, color, strength):
    col = Image.new("RGB", layer.size, color)
    return Image.composite(col, Image.new("RGB", layer.size, (0, 0, 0)), layer.point(lambda v: int(v * strength)))


def add(a, b):
    from PIL import ImageChops
    return ImageChops.add(a, b)


def glow(im, cx, cy, r, color, alpha):
    g = Image.new("L", im.size, 0)
    ImageDraw.Draw(g).ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
    g = g.filter(ImageFilter.GaussianBlur(r * 0.6))
    return add(im, tint(g, color, alpha))


def trees(d, w, h, rnd, n, base_y, color, min_w, max_w):
    for _ in range(n):
        x = rnd.randint(-50, w + 50)
        tw = rnd.randint(min_w, max_w)
        top = rnd.randint(-100, int(h * 0.25))
        d.polygon([(x - tw, base_y), (x + tw, base_y), (x + tw * 0.4, top), (x - tw * 0.4, top)], fill=color)
        for _ in range(rnd.randint(2, 6)):
            by = rnd.randint(top + 50, int(base_y * 0.7))
            dx = rnd.choice([-1, 1]) * rnd.randint(60, 220)
            d.line([(x, by), (x + dx, by - rnd.randint(30, 160))], fill=color, width=max(3, tw // 5))


PHOTOS = os.path.join(ROOT, "photos")
try:
    PHOTO_TAGS = json.load(open(os.path.join(PHOTOS, "index.json")))
except Exception:
    PHOTO_TAGS = {}


def photo_bg(tag, seed, w, h):
    """A library photo (see photos/index.json), cover-cropped to w x h and graded to match."""
    files = PHOTO_TAGS.get(tag) or [f for fs in PHOTO_TAGS.values() for f in fs]
    src = Image.open(os.path.join(PHOTOS, files[seed % len(files)])).convert("RGB")
    sw, sh = src.size
    scale = max(w / sw, h / sh)
    big = src.resize((math.ceil(sw * scale), math.ceil(sh * scale)), Image.LANCZOS)
    x0, y0 = (big.width - w) // 2, (big.height - h) // 2
    im = big.crop((x0, y0, x0 + w, y0 + h))
    # small sources get upscaled a lot: soften the pixels, then restore some edge
    if scale > 2:
        im = im.filter(ImageFilter.GaussianBlur(scale * 0.35)).filter(
            ImageFilter.UnsharpMask(radius=int(scale * 1.5), percent=60, threshold=2))
    from PIL import ImageEnhance
    im = ImageEnhance.Color(im).enhance(0.85)
    im = ImageEnhance.Contrast(im).enhance(1.08)
    return im


CTA = {
    "youtube": {"say": "Subscribe for a new scary story every night.", "button": "SUBSCRIBE",
                "color": (204, 0, 0), "sub": "A new scary story every night"},
    "facebook": {"say": "Follow the page for a new scary story every night.", "button": "FOLLOW",
                 "color": (24, 119, 242), "sub": "A new scary story every night"},
}
CTA_SI = {
    "youtube": {"text": "හැම රෑම අලුත් බියකරු කතාවක් සඳහා Subscribe කරන්න.",
                "say": "හැම රෑම අලුත් බියකරු කතාවක් සඳහා සබ්ස්ක්‍රයිබ් කරන්න."},
    "facebook": {"text": "හැම රෑම අලුත් බියකරු කතාවක් සඳහා පිටුව Follow කරන්න.",
                 "say": "හැම රෑම අලුත් බියකරු කතාවක් සඳහා පිටුව ෆොලෝ කරන්න."},
}
END_SECONDS = 3.2


def endcard(platform, w, h):
    from PIL import ImageFont
    c = CTA[platform]
    im = gradient(w, h, (16, 16, 22), (3, 3, 5))
    im = glow(im, w // 2, int(h * 0.38), int(min(w, h) * 0.45), (80, 10, 14), 0.35)
    d = ImageDraw.Draw(im)
    u = min(w, h)
    cx, cy = w / 2, h * (0.36 if h > w else 0.33)
    r = u * (0.26 if h > w else 0.2)
    try:
        logo = Image.open(os.path.join(ROOT, "brand", "logo.png")).convert("RGB").resize((int(r * 2), int(r * 2)), Image.LANCZOS)
        mask = Image.new("L", logo.size, 0)
        ImageDraw.Draw(mask).ellipse([0, 0, logo.width - 1, logo.height - 1], fill=255)
        im.paste(logo, (int(cx - r), int(cy - r)), mask)
        d.ellipse([cx - r - 6, cy - r - 6, cx + r + 6, cy + r + 6], outline=(200, 200, 205), width=6)
    except Exception:
        pass
    big = ImageFont.truetype(os.path.join(FONTS, "Anton-Regular.ttf"), int(u * 0.085))
    btn = ImageFont.truetype(os.path.join(FONTS, "Anton-Regular.ttf"), int(u * 0.075))
    small = ImageFont.truetype(os.path.join(FONTS, "CrimsonText-SemiBold.ttf"), int(u * 0.045))
    y = cy + r + u * 0.09
    d.text((cx, y), "3:07 AM STORIES", font=big, fill=(236, 232, 226), anchor="mm")
    bw, bh = u * 0.62, u * 0.15
    by = y + u * 0.15
    d.rounded_rectangle([cx - bw / 2, by - bh / 2, cx + bw / 2, by + bh / 2], radius=int(bh * 0.22), fill=c["color"])
    d.text((cx, by), c["button"], font=btn, fill=(255, 255, 255), anchor="mm")
    d.text((cx, by + bh / 2 + u * 0.07), c["sub"], font=small, fill=(190, 186, 180), anchor="mm")
    return im


def draw_bg(style, seed, w, h):
    if style.startswith("endcard:"):
        return endcard(style[8:], w, h)
    if style.startswith("photo:"):
        return photo_bg(style[6:], seed, w, h)
    rnd = random.Random(seed)
    fog = fog_layer(w, h, rnd)
    if style == "fog":
        im = gradient(w, h, (8, 10, 20), (2, 3, 6))
        im = glow(im, int(w * rnd.uniform(0.3, 0.7)), int(h * 0.18), int(w * 0.07), (180, 190, 210), 0.5)
        im = add(im, tint(fog, (60, 70, 95), 0.55))
    elif style == "forest":
        im = gradient(w, h, (10, 18, 20), (2, 4, 4))
        im = glow(im, int(w * 0.5), int(h * 0.35), int(w * 0.3), (40, 60, 60), 0.6)
        im = add(im, tint(fog, (40, 55, 55), 0.5))
        d = ImageDraw.Draw(im)
        trees(d, w, h, rnd, 10, h, (6, 9, 9), 15, 35)
        im = add(im, tint(fog_layer(w, h, rnd, 30, 50), (30, 40, 40), 0.35))
        d = ImageDraw.Draw(im)
        trees(d, w, h, rnd, 6, h, (0, 0, 0), 35, 80)
    elif style == "hallway":
        im = Image.new("RGB", (w, h), (4, 4, 5))
        d = ImageDraw.Draw(im)
        vx, vy = w / 2 + rnd.randint(-40, 40), h * 0.48
        bw, bh = w * 0.14, h * 0.16
        rect = [vx - bw, vy - bh * 0.6, vx + bw, vy + bh]
        d.polygon([(0, 0), (rect[0], rect[1]), (rect[0], rect[3]), (0, h)], fill=(14, 13, 12))
        d.polygon([(w, 0), (rect[2], rect[1]), (rect[2], rect[3]), (w, h)], fill=(10, 9, 9))
        d.polygon([(0, 0), (w, 0), (rect[2], rect[1]), (rect[0], rect[1])], fill=(7, 7, 7))
        d.polygon([(0, h), (w, h), (rect[2], rect[3]), (rect[0], rect[3])], fill=(18, 15, 13))
        d.rectangle(rect, fill=(2, 2, 2))
        dw, dh = bw * 0.55, bh * 1.2
        door = [vx - dw / 2, rect[3] - dh, vx + dw / 2, rect[3]]
        d.rectangle(door, fill=(12, 10, 9))
        d.line([(door[0], door[3] - 2), (door[2], door[3] - 2)], fill=(170, 140, 90), width=4)
        im = glow(im, int(vx), int(door[3]), int(dw * 0.6), (140, 110, 70), 0.35)
        im = glow(im, int(vx), int(h * 0.08), int(w * 0.12), (90, 80, 60), 0.3)
        im = add(im, tint(fog, (25, 22, 20), 0.35))
    elif style == "window":
        im = Image.new("RGB", (w, h), (5, 5, 7))
        d = ImageDraw.Draw(im)
        ww, wh = w * 0.62, h * 0.42
        x0, y0 = (w - ww) / 2, h * 0.2
        outside = gradient(int(ww), int(wh), (28, 34, 52), (10, 12, 20))
        rain = ImageDraw.Draw(outside)
        for _ in range(260):
            x, y = rnd.randint(0, int(ww)), rnd.randint(0, int(wh))
            rain.line([(x, y), (x - 6, y + 40)], fill=(70, 80, 100), width=1)
        if rnd.random() < 0.6:  # faint figure outside
            fx, fy = rnd.randint(int(ww * 0.25), int(ww * 0.75)), int(wh * 0.55)
            rain.ellipse([fx - 22, fy - 70, fx + 22, fy - 20], fill=(4, 4, 6))
            rain.polygon([(fx - 45, fy + 160), (fx + 45, fy + 160), (fx + 25, fy - 22), (fx - 25, fy - 22)], fill=(4, 4, 6))
        im.paste(outside.filter(ImageFilter.GaussianBlur(1.5)), (int(x0), int(y0)))
        fw = 18
        d.rectangle([x0, y0, x0 + ww, y0 + wh], outline=(14, 12, 11), width=fw)
        d.line([(x0 + ww / 2, y0), (x0 + ww / 2, y0 + wh)], fill=(14, 12, 11), width=fw)
        d.line([(x0, y0 + wh / 2), (x0 + ww, y0 + wh / 2)], fill=(14, 12, 11), width=fw)
        im = add(im, tint(fog, (20, 22, 30), 0.3))
    elif style == "road":
        im = gradient(w, h, (6, 8, 14), (3, 3, 4))
        d = ImageDraw.Draw(im)
        vx, vy = w / 2, h * 0.46
        d.polygon([(vx - 8, vy), (vx + 8, vy), (w * 0.95, h), (w * 0.05, h)], fill=(13, 13, 14))
        y, seg = vy + 10, 12
        while y < h:
            t = (y - vy) / (h - vy)
            d.polygon([(vx - 2 - 10 * t, y), (vx + 2 + 10 * t, y), (vx + 2 + 10 * t, y + seg), (vx - 2 - 10 * t, y + seg)], fill=(90, 85, 60))
            y += seg * 2.4
            seg *= 1.35
        trees(d, w, h, rnd, 5, vy + 40, (2, 2, 3), 10, 25)
        lx = w * rnd.choice([0.22, 0.78])
        d.line([(lx, h * 0.62), (lx, h * 0.3)], fill=(3, 3, 3), width=8)
        im = glow(im, int(lx), int(h * 0.3), int(w * 0.12), (170, 140, 80), 0.45)
        im = add(im, tint(fog, (35, 35, 45), 0.4))
    elif style == "red":
        im = gradient(w, h, (30, 2, 4), (5, 0, 1))
        im = add(im, tint(fog, (90, 10, 14), 0.5))
        im = glow(im, w // 2, h // 2, int(w * 0.25), (60, 0, 5), 0.5)
    elif style in ILLUSTRATED:
        im = ILLUSTRATED[style](w, h, rnd, fog)
    else:  # static / VHS
        im = Image.new("RGB", (w, h), (6, 6, 6))
        n = Image.new("L", (w // 3, h // 3))
        n.putdata([rnd.randint(0, 40) for _ in range(n.width * n.height)])
        im = add(im, tint(n.resize((w, h)), (120, 120, 130), 0.5))
        d = ImageDraw.Draw(im)
        for y in range(0, h, 6):
            d.line([(0, y), (w, y)], fill=(0, 0, 0), width=2)
    return im


# ---------------------------------------------------------------- illustrated scenes
def person(d, x, y, s, color, hat=False):
    """Silhouette of a standing/sitting person; (x, y) = feet centre, s = height in px."""
    hr = s * 0.09
    d.ellipse([x - hr, y - s, x + hr, y - s + hr * 2.2], fill=color)
    d.polygon([(x - s * 0.17, y), (x + s * 0.17, y), (x + s * 0.15, y - s * 0.55),
               (x + s * 0.12, y - s * 0.8), (x - s * 0.12, y - s * 0.8), (x - s * 0.15, y - s * 0.55)], fill=color)
    if hat:
        d.rectangle([x - hr * 1.6, y - s - hr * 0.1, x + hr * 1.6, y - s + hr * 0.25], fill=color)


def rain(d, w, h, rnd, n, color, box=None):
    x0, y0, x1, y1 = box or (0, 0, w, h)
    for _ in range(n):
        x, y = rnd.randint(int(x0), int(x1)), rnd.randint(int(y0), int(y1))
        d.line([(x, y), (x - 5, y + rnd.randint(25, 55))], fill=color, width=1)


def sc_bus(w, h, rnd, fog):
    im = gradient(w, h, (16, 18, 20), (6, 6, 7))
    d = ImageDraw.Draw(im)
    vx, vy = w / 2, h * 0.42
    # side windows (rainy night outside)
    for side in (-1, 1):
        for k in range(3):
            t0, t1 = 0.15 + k * 0.28, 0.15 + k * 0.28 + 0.22
            xa = vx + side * (w * 0.08 + (w * 0.55) * t0)
            xb = vx + side * (w * 0.08 + (w * 0.55) * t1)
            ya0, yb0 = vy - h * 0.06 - h * 0.18 * t0, vy - h * 0.06 - h * 0.18 * t1
            ya1, yb1 = vy + h * 0.02 + h * 0.05 * t0, vy + h * 0.02 + h * 0.05 * t1
            d.polygon([(xa, ya0), (xb, yb0), (xb, yb1), (xa, ya1)], fill=(14, 20, 34))
            rain(d, w, h, rnd, 40, (50, 62, 88), (min(xa, xb), min(ya0, yb0), max(xa, xb), max(ya1, yb1)))
    # aisle floor and ceiling light strip
    d.polygon([(vx - 40, vy + 40), (vx + 40, vy + 40), (w * 0.72, h), (w * 0.28, h)], fill=(22, 20, 18))
    d.polygon([(vx - 30, vy - h * 0.12), (vx + 30, vy - h * 0.12), (w * 0.6, 0), (w * 0.4, 0)], fill=(60, 62, 50))
    im = glow(im, int(vx), int(h * 0.05), int(w * 0.25), (120, 130, 90), 0.35)
    d = ImageDraw.Draw(im)
    # seats (backs) receding, with passengers
    for k in range(6, -1, -1):
        t = k / 6
        sc = 1 - t * 0.8
        yb = vy + 60 + (h - vy - 60) * (1 - t) ** 1.6 * 0.95
        for side in (-1, 1):
            xc = vx + side * (70 + 330 * sc)
            sw, sh = 210 * sc, 300 * sc
            d.rounded_rectangle([xc - sw / 2, yb - sh, xc + sw / 2, yb], radius=int(20 * sc) + 1, fill=(32, 14, 14))
            if rnd.random() < 0.55:
                person(d, xc, yb - sh * 0.55, sh * 1.25, (4, 4, 5))
    # one figure standing far down the aisle
    person(d, vx, vy + 70, 230, (2, 2, 3))
    im = add(im, tint(fog, (25, 28, 30), 0.25))
    return im


def sc_figures(w, h, rnd, fog):
    im = gradient(w, h, (12, 14, 22), (3, 3, 5))
    im = glow(im, w // 2, int(h * 0.3), int(w * 0.35), (60, 70, 95), 0.5)
    im = add(im, tint(fog, (45, 50, 65), 0.5))
    d = ImageDraw.Draw(im)
    base = h * 0.72
    for k in range(9):
        x = w * (0.08 + 0.84 * k / 8) + rnd.randint(-30, 30)
        s = rnd.randint(380, 520)
        person(d, x, base + rnd.randint(-20, 20), s, (6, 6, 9), hat=rnd.random() < 0.3)
    d.rectangle([0, base + 10, w, h], fill=(3, 3, 4))
    for k in range(9):  # faint eyes on a couple of them
        if rnd.random() < 0.25:
            x = w * (0.08 + 0.84 * k / 8)
            d.ellipse([x - 14, base - 445, x - 6, base - 437], fill=(200, 200, 210))
            d.ellipse([x + 6, base - 445, x + 14, base - 437], fill=(200, 200, 210))
    im = add(im, tint(fog_layer(w, h, rnd, 30, 50), (30, 34, 44), 0.3))
    return im


def sc_house(w, h, rnd, fog):
    im = gradient(w, h, (10, 14, 26), (3, 4, 8))
    im = glow(im, int(w * 0.8), int(h * 0.12), int(w * 0.06), (210, 215, 230), 0.6)
    d = ImageDraw.Draw(im)
    gx = h * 0.68
    hx0, hx1 = w * 0.18, w * 0.82
    d.polygon([(hx0 - 40, gx - h * 0.25), (w / 2, gx - h * 0.42), (hx1 + 40, gx - h * 0.25)], fill=(8, 8, 11))
    d.rectangle([hx0, gx - h * 0.25, hx1, gx], fill=(11, 11, 14))
    lit = rnd.randint(0, 3)
    for k in range(4):
        wx = hx0 + (hx1 - hx0) * (0.12 + 0.22 * k)
        box = [wx, gx - h * 0.2, wx + w * 0.11, gx - h * 0.12]
        d.rectangle(box, fill=(200, 160, 90) if k == lit else (6, 7, 10))
        if k == lit:
            person(d, wx + w * 0.055, box[3], h * 0.075, (20, 12, 6))
    im = glow(im, int(hx0 + (hx1 - hx0) * (0.12 + 0.22 * lit) + w * 0.055), int(gx - h * 0.16), int(w * 0.12), (200, 150, 80), 0.3)
    d = ImageDraw.Draw(im)
    d.rectangle([0, gx, w, h], fill=(4, 5, 6))
    trees(d, w, h, rnd, 4, gx + 20, (2, 2, 3), 10, 25)
    im = add(im, tint(fog, (25, 30, 45), 0.35))
    return im


def sc_phone(w, h, rnd, fog):
    im = gradient(w, h, (6, 6, 9), (2, 2, 3))
    pw, ph = w * 0.5, h * 0.5
    x0, y0 = (w - pw) / 2, h * 0.22
    im = glow(im, int(w / 2), int(y0 + ph / 2), int(pw * 0.9), (60, 90, 140), 0.45)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([x0, y0, x0 + pw, y0 + ph], radius=60, fill=(12, 12, 14), outline=(40, 40, 46), width=6)
    sx0, sy0, sx1, sy1 = x0 + 24, y0 + 60, x0 + pw - 24, y0 + ph - 60
    d.rounded_rectangle([sx0, sy0, sx1, sy1], radius=30, fill=(18, 24, 36))
    for k in range(4):  # message bubbles
        by = sy0 + 60 + k * 150
        right = k % 2 == 1
        bw = (sx1 - sx0) * rnd.uniform(0.45, 0.7)
        bx = sx1 - 30 - bw if right else sx0 + 30
        d.rounded_rectangle([bx, by, bx + bw, by + 100], radius=36, fill=(70, 110, 180) if right else (48, 52, 60))
    d.rounded_rectangle([sx0 + 30, sy1 - 150, sx0 + 30 + (sx1 - sx0) * 0.55, sy1 - 50], radius=36, fill=(120, 20, 24))
    im = add(im, tint(fog, (20, 22, 30), 0.25))
    return im


def sc_mirror(w, h, rnd, fog):
    im = gradient(w, h, (14, 12, 12), (4, 3, 3))
    d = ImageDraw.Draw(im)
    mx0, my0, mx1, my1 = w * 0.2, h * 0.16, w * 0.8, h * 0.62
    d.rounded_rectangle([mx0 - 26, my0 - 26, mx1 + 26, my1 + 26], radius=40, fill=(40, 30, 20))
    inner = gradient(int(mx1 - mx0), int(my1 - my0), (30, 34, 40), (10, 11, 14))
    di = ImageDraw.Draw(inner)
    iw, ih = inner.size
    person(di, iw * 0.42, ih * 1.05, ih * 0.95, (6, 6, 8))       # you
    person(di, iw * 0.72, ih * 1.05, ih * 1.02, (2, 2, 3))      # someone behind you
    di.ellipse([iw * 0.7 - 12, ih * 0.11, iw * 0.7 - 2, ih * 0.11 + 10], fill=(210, 210, 220))
    di.ellipse([iw * 0.74 + 2, ih * 0.11, iw * 0.74 + 12, ih * 0.11 + 10], fill=(210, 210, 220))
    im.paste(inner.filter(ImageFilter.GaussianBlur(1.2)), (int(mx0), int(my0)))
    d = ImageDraw.Draw(im)
    d.rectangle([w * 0.1, my1 + 70, w * 0.9, my1 + 140], fill=(30, 28, 26))
    im = glow(im, int(w * 0.5), int(my0 - 60), int(w * 0.2), (130, 110, 80), 0.3)
    im = add(im, tint(fog, (25, 22, 20), 0.25))
    return im


def sc_door(w, h, rnd, fog):
    im = gradient(w, h, (8, 8, 10), (2, 2, 3))
    d = ImageDraw.Draw(im)
    dx0, dx1, dy0, dy1 = w * 0.28, w * 0.72, h * 0.22, h * 0.78
    d.rectangle([dx0 - 30, dy0 - 30, dx1 + 30, dy1], fill=(20, 16, 12))
    d.rectangle([dx0, dy0, dx1, dy1], fill=(14, 11, 9))
    gap = (dx1 - dx0) * 0.14  # door open a crack
    d.polygon([(dx1 - gap, dy0), (dx1, dy0), (dx1, dy1), (dx1 - gap, dy1)], fill=(1, 1, 1))
    d.ellipse([dx1 - gap + 10, dy0 + (dy1 - dy0) * 0.35, dx1 - gap + 26, dy0 + (dy1 - dy0) * 0.35 + 16], fill=(220, 220, 225))
    d.ellipse([dx0 + 30, (dy0 + dy1) / 2, dx0 + 60, (dy0 + dy1) / 2 + 30], fill=(120, 100, 60))
    d.rectangle([0, dy1, w, h], fill=(10, 8, 7))
    im = glow(im, int(w / 2), int(dy1 + 10), int(w * 0.3), (70, 60, 50), 0.25)
    im = add(im, tint(fog, (20, 18, 16), 0.3))
    return im


ILLUSTRATED = {"bus": sc_bus, "figures": sc_figures, "house": sc_house, "phone": sc_phone,
               "mirror": sc_mirror, "door": sc_door}
SCENES = SCENES + list(ILLUSTRATED) + ["photo:" + t for t in PHOTO_TAGS]


def bg_segment(style, seed, W, H, frames, out, variant):
    big = draw_bg(style, seed, int(W * 1.25), int(H * 1.25))
    png = out + ".png"
    big.save(png)
    zin = variant % 2 == 0
    z = f"1+0.10*on/{frames}" if zin else f"1.10-0.10*on/{frames}"
    px = ["iw/2-(iw/zoom/2)", f"(iw-iw/zoom)*on/{frames}", f"(iw-iw/zoom)*(1-on/{frames})"][variant % 3]
    vf = (f"zoompan=z='{z}':x='{px}':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},"
          "format=yuv420p")
    tmp = out + ".tmp.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", png, "-vf", vf, "-frames:v", str(frames),
         "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", str(FPS), tmp])
    os.rename(tmp, out)


# ---------------------------------------------------------------- narration
def tts(text, voice, out_wav, work):
    raw = os.path.join(work, "raw.wav")
    if VOICES[voice].startswith("espeak:"):
        subprocess.run(["espeak-ng", "-v", VOICES[voice][7:] + "+m3", "-s", "138", "-p", "38", "-g", "4",
                        "-w", raw, text], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return _post(raw, out_wav)
    model = os.path.join(VOICE_DIR, VOICES[voice])
    subprocess.run([sys.executable, "-m", "piper", "-m", model, "-f", raw, "--length-scale", "1.12",
                    "--sentence-silence", "0.25"], input=text.encode(), check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return _post(raw, out_wav)


def _post(raw, out_wav):
    sr = int(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=sample_rate",
                                      "-of", "csv=p=0", raw]).strip())
    # lower the pitch a little, keep the speed, add a faint echo
    af = (f"asetrate={int(sr * 0.9)},aresample={RATE},atempo={1 / 0.9:.4f},"
          "aecho=0.8:0.5:70:0.18,highpass=f=70,volume=1.6")
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-af", af, "-ac", "1", "-ar", str(RATE),
         "-sample_fmt", "s16", out_wav])
    with wave.open(out_wav) as wf:
        return wf.getnframes() / wf.getframerate()


# ---------------------------------------------------------------- captions
def ass_time(t):
    t = max(0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def esc(s):
    return s.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def build_ass(events, fmt, W, H, path, lang="en"):
    if fmt == "short" and lang == "si":
        styles = [
            f"Style: Main,Noto Sans Sinhala,92,&H00F0F0F0,&H00F0F0F0,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,7,3,5,80,80,0,1",
            f"Style: Red,Noto Sans Sinhala,100,&H002828E6,&H002828E6,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,7,3,5,80,80,0,1",
        ]
    elif fmt == "short":
        styles = [
            f"Style: Main,Anton,124,&H00F0F0F0,&H00F0F0F0,&H00000000,&H80000000,0,0,0,0,100,100,1,0,1,8,3,5,70,70,0,1",
            f"Style: Red,Anton,134,&H002828E6,&H002828E6,&H00000000,&H80000000,0,0,0,0,100,100,1,0,1,8,3,5,70,70,0,1",
        ]
    else:
        styles = [
            f"Style: Main,Crimson Text,64,&H00E6EBF0,&H00E6EBF0,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,3,2,2,160,160,90,1",
            f"Style: Red,Crimson Text,68,&H003030E0,&H003030E0,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,3,2,2,160,160,90,1",
            f"Style: Title,Crimson Text,110,&H00E6EBF0,&H00E6EBF0,&H00000000,&H90000000,-1,0,0,0,100,100,2,0,1,4,3,5,160,160,0,1",
        ]
    head = ("[Script Info]\nScriptType: v4.00+\nWrapStyle: 0\n"
            f"PlayResX: {W}\nPlayResY: {H}\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n" + "\n".join(styles) +
            "\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    lines = []
    for st, en, style, text, effect in events:
        lines.append(f"Dialogue: 0,{ass_time(st)},{ass_time(en)},{style},,0,0,0,,{effect}{esc(text)}")
    open(path, "w").write(head + "\n".join(lines) + "\n")


def caption_events(items, fmt, title):
    ev = []
    for it in items:
        style = "Red" if it["red"] else "Main"
        st, dur = it["start"], it["speech"]
        if fmt == "short":
            words = it["text"].replace("\n", " ").split()
            chunks, cur = [], []
            for wd in words:
                cur.append(wd)
                if len(cur) == 3 or wd.endswith((".", ",", "?", "!", "...")):
                    chunks.append(cur)
                    cur = []
            if cur:
                chunks.append(cur)
            total_chars = sum(len(" ".join(c)) for c in chunks) or 1
            t = st
            for i, c in enumerate(chunks):
                txt = " ".join(c).upper() if c[0].isascii() else " ".join(c)
                d = dur * len(" ".join(c)) / total_chars
                end = t + d if i < len(chunks) - 1 else st + dur + it["gap"] * 0.8
                ev.append((t, end, style, txt, r"{\fad(60,80)\fscx85\fscy85\t(0,120,\fscx100\fscy100)}"))
                t += d
        else:
            ev.append((st, st + dur + it["gap"] * 0.7, style, it["text"], r"{\fad(250,250)}"))
    if fmt == "long" and title:
        ev.insert(0, (0.3, 4.2, "Title", title, r"{\fad(600,600)}"))
    return ev


# ---------------------------------------------------------------- main
def main(story_path, out_path, platform=None):
    """platform: None, "youtube" (Subscribe ending) or "facebook" (Follow ending)."""
    story = json.load(open(story_path))
    fmt = story.get("format", "short")
    W, H = (1080, 1920) if fmt == "short" else (1920, 1080)
    voice = story.get("voice", "ryan")
    red_idx = set(story.get("red", []))
    items = []
    for i, ln in enumerate(story["lines"]):
        if isinstance(ln, str):
            ln = {"text": ln}
        items.append({"text": ln["text"], "say": ln.get("say", ln["text"].replace("\n", " ")),
                      "red": bool(ln.get("red")) or i in red_idx, "scene": ln.get("scene"),
                      "voice": ln.get("voice")})
    lang = story.get("lang", "en")
    if platform:
        say = text = CTA[platform]["say"]
        if lang == "si":
            text, say = CTA_SI[platform]["text"], CTA_SI[platform]["say"]
        last = items[-1]["text"].strip().lower()
        if last.startswith(("follow", "subscribe")) or "follow" in last or "subscribe" in last:
            items[-1].update({"text": text, "say": say, "red": False})
        else:
            items.append({"text": text, "say": say, "red": False, "scene": None})

    work = tempfile.mkdtemp()
    # narration
    t = 4.5 if fmt == "long" else 0.25
    pcm = bytearray()
    pcm += b"\x00\x00" * int(RATE * t)
    for i, it in enumerate(items):
        wav = os.path.join(work, f"n{i:03d}.wav")
        it["speech"] = tts(it["say"], it.get("voice") or voice, wav, work)
        it["gap"] = 0.9 if it["red"] else 0.35
        it["start"] = t
        with wave.open(wav) as wf:
            pcm += wf.readframes(wf.getnframes())
        pcm += b"\x00\x00" * int(RATE * it["gap"])
        t += it["speech"] + it["gap"]
    story_end = t
    tail = END_SECONDS if platform else 1.2
    total = t + tail
    pcm += b"\x00\x00" * int(RATE * tail)
    narr = os.path.join(work, "narration.wav")
    with wave.open(narr, "w") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(RATE); wf.writeframes(bytes(pcm))

    # backgrounds: Shorts change scene at the midpoint, long-form about every 40 s
    scenes = [s for s in story.get("scenes", []) if s in SCENES]
    seed = sum(map(ord, story.get("title", story_path)))
    rnd = random.Random(seed)
    if not scenes:
        scenes = rnd.sample(SCENES[:5], 2)
    total_frames = math.ceil(total * FPS)
    plan = []  # (scene, start_seconds)
    if any(it["scene"] in SCENES for it in items):
        cur = None
        for it in items:
            sc = it["scene"] if it["scene"] in SCENES else cur
            if sc and sc != cur:
                plan.append((sc, 0.0 if not plan else it["start"]))
                cur = sc
    else:
        n_seg = 2 if fmt == "short" else max(2, math.ceil(total / 40))
        plan = [(scenes[s % len(scenes)], story_end * s / n_seg) for s in range(n_seg)]
    if platform:
        plan.append(("endcard:" + platform, story_end))
    listing, made = [], 0
    for s, (sc, st) in enumerate(plan):
        end = plan[s + 1][1] if s + 1 < len(plan) else total
        frames = total_frames - made if s == len(plan) - 1 else max(1, round(end * FPS) - made)
        out = os.path.join(work, f"bg{s:02d}.mp4")
        bg_segment(sc, seed + s, W, H, frames, out, s + seed)
        listing.append(f"file '{out}'")
        made += frames
    lst = os.path.join(work, "bg.txt")
    open(lst, "w").write("\n".join(listing) + "\n")
    bg = os.path.join(work, "bg.mp4")
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", bg])

    ass = os.path.join(work, "caps.ass")
    build_ass(caption_events(items, fmt, story.get("title")), fmt, W, H, ass, lang)

    # final pass: captions + film grain + vignette, narration over an ambient drone
    T = f"{total:.2f}"
    # Sinhala needs HarfBuzz shaping (vowel signs), which only the "ass" filter exposes
    subs, shaping = ("ass", ":shaping=complex") if lang != "en" else ("subtitles", "")
    vf = f"noise=alls=7:allf=t,vignette=PI/4.5,eq=brightness=0.025:gamma=1.08,{subs}={ass}:fontsdir={FONTS}{shaping},format=yuv420p"
    afc = (f"[2][3][4]amix=3:normalize=0,lowpass=f=380,tremolo=f=0.25:d=0.5,volume=0.55,"
           f"afade=t=in:d=2,afade=t=out:st={max(0, total - 3):.2f}:d=3[bed];"
           f"[1]volume=1.0[v];[v][bed]amix=2:normalize=0:duration=first,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=44100[a]")
    rate = ["-maxrate", "4M", "-bufsize", "8M"] if fmt == "short" else ["-maxrate", "1.2M", "-bufsize", "2.4M"]
    tmp = out_path + ".tmp.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", bg, "-i", narr,
         "-f", "lavfi", "-i", f"sine=f=55:d={T}", "-f", "lavfi", "-i", f"sine=f=58.3:d={T}",
         "-f", "lavfi", "-i", f"anoisesrc=c=brown:a=0.08:d={T}",
         "-filter_complex", afc, "-map", "0:v", "-map", "[a]", "-vf", vf,
         "-c:v", "libx264", "-crf", "21", "-preset", "veryfast", *rate, "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-t", T, tmp])
    os.rename(tmp, out_path)
    size = os.path.getsize(out_path) / 1e6
    print(f"{out_path} {total:.1f}s {size:.1f}MB")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
