#!/usr/bin/env python3
"""Join several kids stories into one long 16:9 video (a weekly "collection").

Usage:
  python3 tools/make_kids_compilation.py out.mp4 thumb.jpg "Bedtime Stories for Kids" kids/a.json kids/b.json ...

Each story is re-rendered in landscape (1920x1080) with the same animation as make_kids_video.py,
a 3 s title card opens the video, and only the last story keeps the channel end card.
Inputs may also be already-rendered 16:9 .mp4 files (e.g. past long videos/collections), joined as they are
(fast, no re-render); COMP_SUBTITLE sets the card's second line (default "N stories").
Use 3-8 stories (about 3-10 minutes). Rendering takes ~2.5 min per story.
For a very long video (e.g. a 30-minute bedtime collection) set COMP_HEIGHT=720 and COMP_CRF=30 in the
environment so the file stays under ~95 MB (GitHub's limit is 100 MB per file).
"""
import os, subprocess, sys, tempfile, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_kids_video as k
from PIL import ImageDraw


def run(cmd):
    subprocess.run(cmd, check=True)


def title_card(title, stories, path_png):
    k.set_format("long")
    scene = "night"
    if stories[0].endswith(".json"):
        first = json.load(open(stories[0]))
        scene = next((ln.get("scene") for ln in first["lines"] if isinstance(ln, dict) and ln.get("scene")), "meadow")
    im = k.Scene(scene, 11).frame(0.0)
    k.draw_cast(im, ["owl", "bunny", "elephant"], 0.3)
    d = ImageDraw.Draw(im)
    f = k.font("LuckiestGuy-Regular.woff", 120)
    lines = k.wrap(title.upper(), f, k.W - 200)[:2]
    for i, ln in enumerate(lines):
        k.outlined(d, (k.W / 2, 200 + i * 130), ln, f, (255, 215, 60), 14)
    sub = os.environ.get("COMP_SUBTITLE") or f"{len(stories)} stories"
    k.outlined(d, (k.W / 2, 200 + len(lines) * 130 + 10), sub, k.font("Fredoka-SemiBold.woff", 70), (255, 255, 255), 8)
    im.save(path_png)


def main(out, thumb, title, stories):
    work = tempfile.mkdtemp()
    card = os.path.join(work, "card.png")
    title_card(title, stories, card)
    intro = os.path.join(work, "p00.mp4")
    run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", card, "-f", "lavfi", "-i", f"anullsrc=r={k.RATE}:cl=mono",
         "-t", "3", "-vf", "zoompan=z='1+0.0008*on':d=90:s=1920x1080:fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "20", "-c:a", "aac", "-b:a", "160k", "-shortest", intro])
    parts = [intro]
    for i, sp in enumerate(stories):
        if sp.endswith(".mp4"):   # an already-rendered 16:9 long video: use as is
            parts.append(sp)
            continue
        o = os.path.join(work, f"p{i + 1:02d}.mp4")
        k.main(sp, o, endcard_on=(i == len(stories) - 1), fmt="long")
        parts.append(o)
    if thumb:
        js = next((x for x in stories if x.endswith(".json")), None)
        t = json.load(open(js)) if js else {"lines": [{"text": "", "scene": "night", "cast": ["owl", "bunny", "elephant"]}]}
        t["title"] = title
        k.thumbnail(t, thumb)
    args = []
    for p in parts:
        args += ["-i", p]
    n = len(parts)
    fc = "".join(f"[{i}:v][{i}:a]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][a]"
    h = int(os.environ.get("COMP_HEIGHT", "1080"))
    if h != 1080:
        fc = fc.replace("[v][a]", "[vc][a]") + f";[vc]scale=-2:{h}[v]"
    run(["ffmpeg", "-y", "-loglevel", "error", *args, "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-c:v", "libx264",
         "-preset", "veryfast", "-crf", os.environ.get("COMP_CRF", "21"), "-tune", "animation", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", os.environ.get("COMP_ABR", "128k"), "-movflags", "+faststart", out])
    dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out]))
    print(f"{out} {dur / 60:.1f} min {os.path.getsize(out) / 1e6:.1f}MB")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:])
