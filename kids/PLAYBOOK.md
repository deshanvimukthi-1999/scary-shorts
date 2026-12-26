# Daily Short playbook (2026-12-26, replaces the old 35-55 s recipe)

Why: 12 Shorts got 29 views in total and none from the Shorts feed. Likely cause: a character standing still
with a caption for the first seconds. Kids Shorts that beat their channel's average are mostly 17-45 s, one simple visible idea.
Approved by the user 2026-12-26: upload automatically, no per-video approval needed.

1. Setup: read kids/LOG.md, the top 40 lines of kids/NOTES.md, brand/kids.json and the docstring of
   tools/make_kids_video.py. Run `bash tools/get_voices.sh`. If a Short row (not LONG/COLLECTION/MONTHLY) dated
   today is already "posted", stop.
2. If a LOG row says "ready for <today>" (or an earlier date), use that story and video: go to 6. Post only one per run.
   Rows "posted" or "sent to user" are done; never upload them again.
3. Otherwise write ONE original story, kids/<date>-<slug>.json, 6-9 lines, 17-28 s:
   - One idea a 3-year-old sees with the sound off: how many fit, which one fits, big/small, who is hiding, what comes next,
     steps to bedtime, guess the sound, colour mix-up. Mostly learning and bedtime; a Sri Lankan folk tale about 1 day in 5,
     cut to one funny moment.
   - Line 1: at most 7 words, starts with a sound or problem ("Uh oh!", "Boing!", "Oh no!"), and something visibly
     goes wrong in the first second ("action": fall, shake or spin). No greeting, no title, no "one day".
   - Every line at most 8 words. "action" on nearly every line. Change cast, "set", "big", "count", "icon" or scene every line.
   - Build up (1, 2, 3... or small, medium, big), a small "will it work?" moment, then a happy finish that can loop.
   - Cast: Pip the bunny, Ellie the elephant, Coco the cat, Tilly the turtle, Benny the bear, Ollie the owl, duck, lion...
   - Kid-safe: nothing scary, violent, mean, dangerous to copy, or about real people or brands or other shows' characters.
     No "like and subscribe". Never repeat a premise from LOG.md.
4. Render `mkdir -p videos && python3 tools/make_kids_video.py kids/<file>.json videos/<file>.mp4`. Tile 8 frames, look once:
   text readable, nobody covered, first second moving. One fix round at most.
5. Title: at most 60 characters, a question or a promise, one emoji at most, then " #shorts". Honest.
6. Add or update the LOG row, commit, push to main, note the commit sha.
7. Upload with Zapier "upload_video" (youtube_upload_video): video
   https://raw.githubusercontent.com/deshanvimukthi-1999/scary-shorts/<sha>/videos/<file>.mp4 ; description = 1-2 sentences,
   then "Original animated story, narrated with a synthetic voice." and "#kidsstories #toddlerlearning #shorts"; 8-12 tags;
   category_id "27" learning, "1" otherwise; public; made_for_kids true (always: the videos are for children, so comments are
   off by YouTube's rules; never change this to get comments); notify_subscribers false; languages "en".
   On failure wait 2 minutes and retry once; if it still fails leave the row "ready for <tomorrow>" so the next run posts it.
   If it failed on two different days, send the user the file with manual upload steps.
8. Success: add to the kind's playlist (brand/kids.json), set the row to "posted <url>", commit, push.
9. Learn: read views of the videos and, from youtubeanalytics v2 reports (ids channel==MINE, last 14 days, dimension
   insightTrafficSourceType), whether SHORTS appears. Add 1-2 lines at the top of NOTES.md. Compare the new format (from
   2026-12-26 "Boat") with the old one. After 8 new-format Shorts with still no SHORTS traffic, tell the user plainly.
