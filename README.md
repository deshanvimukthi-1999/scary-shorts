# Scary Shorts

Daily faceless horror Shorts.

- `photos/`: realistic AI-generated horror photos supplied by the channel owner, tagged in `photos/index.json`; used via `"scene": "photo:<tag>"`. Add more by dropping files in and listing them under a tag.

## Kids series (from 2026-12-11)
- `tools/make_kids_video.py` renders bright cartoon Shorts (1080x1920) or long videos (1920x1080, `"format": "long"`) from `kids/*.json`; see its docstring. All art is drawn in code; voices from piper (`tools/get_voices.sh`), music generated.
- `brand/kids.json` holds the channel name and tagline shown on the end card.
- `kids/LOG.md` is the kids upload log; `kids/NOTES.md` the growth notes. The horror files (`stories/`, `tools/make_video.py`) are kept but no longer posted.
