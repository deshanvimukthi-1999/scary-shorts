#!/usr/bin/env python3
"""Render a faceless scary Short (1080x1920, 30fps) from a story JSON.

Usage: python3 tools/make_short.py story.json out.mp4

story.json:
{
  "lines": ["Every night at 3:07 AM,", "the light next door\nturns on.", ...],
  "red": [5, 8]            # optional: indexes of lines drawn in red
}
Keep each line short (2 lines of ~24 chars max). Aim for 8-12 lines,
total 25-45 seconds. The last line should be a "Follow for..." call to action.
"""
import json, os, random, subprocess, sys, tempfile
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W, H = 1080, 1920
FONT = "/usr/share/fonts/truetype/google-fonts/ofl/gelasio/Gelasio[wght].ttf"


def background(seed):
    random.seed(seed)
    base = Image.new("L", (W, H), 0)
    px = base.load()
    for y in range(0, H, 2):
        for x in range(0, W, 2):
            v = random.randint(0, 22)
            px[x, y] = px[x + 1, y] = px[x, y + 1] = px[x + 1, y + 1] = v
    base = base.filter(ImageFilter.GaussianBlur(1))
    vig = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(vig)
    for i in range(50):
        d.ellipse([-300 + i * 12, -200 + i * 16, W + 300 - i * 12, H + 200 - i * 16], fill=int(i * 3.2))
    vig = vig.filter(ImageFilter.GaussianBlur(80))
    g = Image.blend(base, vig, 0.5)
    return Image.merge("RGB", [g.point(lambda v: v * 0.35), g.point(lambda v: v * 0.38), g.point(lambda v: v * 0.5)])


def duration(text):
    words = len(text.split())
    return round(min(4.2, max(2.4, 1.2 + words * 0.32)), 2)


def run(cmd):
    subprocess.run(cmd, check=True)


def main(story_path, out_path):
    story = json.load(open(story_path))
    lines, red = story["lines"], set(story.get("red", []))
    font = ImageFont.truetype(FONT, 78)
    bg = background(len("".join(lines)))
    work = tempfile.mkdtemp()
    listing, total = [], 0.0
    for i, t in enumerate(lines):
        im = bg.copy()
        d = ImageDraw.Draw(im)
        col = (225, 40, 40) if i in red else (235, 230, 225)
        d.multiline_text((W / 2 + 4, H / 2 + 4), t, font=font, fill=(0, 0, 0), anchor="mm", align="center", spacing=24)
        d.multiline_text((W / 2, H / 2), t, font=font, fill=col, anchor="mm", align="center", spacing=24)
        png = os.path.join(work, f"s{i:02d}.png")
        im.save(png)
        dur = duration(t)
        total += dur
        tmp, final = os.path.join(work, f"tmp{i:02d}.mp4"), os.path.join(work, f"s{i:02d}.mp4")
        run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", "30", "-i", png, "-vf",
             f"format=yuv420p,loop=-1:1,trim=duration={dur},fade=t=in:st=0:d=0.4,fade=t=out:st={dur-0.4}:d=0.4",
             "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", "30", tmp])
        os.rename(tmp, final)
        listing.append(f"file '{final}'")
    lst = os.path.join(work, "list.txt")
    open(lst, "w").write("\n".join(listing) + "\n")
    silent = os.path.join(work, "v.mp4")
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", silent])
    T = round(total + 1, 2)
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", silent,
         "-f", "lavfi", "-i", f"sine=f=55:d={T}", "-f", "lavfi", "-i", f"sine=f=58.3:d={T}",
         "-f", "lavfi", "-i", f"anoisesrc=c=brown:a=0.08:d={T}",
         "-filter_complex", f"[1][2][3]amix=3:normalize=0,lowpass=f=400,volume=0.9,tremolo=f=0.3:d=0.5,"
                            f"afade=t=in:d=1.5,afade=t=out:st={max(0, total-2.5)}:d=2.5[a]",
         "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest", out_path])
    print(f"{out_path} {total:.1f}s")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
