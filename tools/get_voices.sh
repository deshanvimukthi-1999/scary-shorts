#!/usr/bin/env bash
# Download the narration voices and install piper-tts. Safe to re-run.
set -euo pipefail
VOICE_DIR="${VOICE_DIR:-/tmp/voices}"
mkdir -p "$VOICE_DIR"
python3 -c "import piper" 2>/dev/null || pip install --break-system-packages -q piper-tts
python3 -c "import PIL, numpy" 2>/dev/null || pip install --break-system-packages -q pillow numpy
for v in en-us-ryan-high en-gb-alan-low en-us-lessac-medium en-us-amy-low en-gb-southern_english_female-low; do
  if [ ! -f "$VOICE_DIR/$v.onnx" ]; then
    curl -sSL --retry 3 -o "$VOICE_DIR/$v.tar.gz" \
      "https://github.com/rhasspy/piper/releases/download/v0.0.2/voice-$v.tar.gz"
    tar xzf "$VOICE_DIR/$v.tar.gz" -C "$VOICE_DIR"
    rm -f "$VOICE_DIR/$v.tar.gz"
  fi
done
ls "$VOICE_DIR"
