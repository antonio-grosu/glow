#!/usr/bin/env bash
# Pack the test footage (not in git) into one archive for a teammate or the server (docs/onboarding.md, step 4).
#
#   scripts/package_footage.sh [archive]        default: ~/glow-footage-<YYYY-MM-DD>.tgz
#
# It holds footage/fans/*.mp4 and footage/official/*.mp4, paths relative to the repo folder, so it is unpacked there:
#   tar xzf glow-footage-<date>.tgz
# footage/metadata.json and footage/ground_truth.json are in git; the reference cache (runs/cache/ref) is rebuilt
# from footage/official/stage_cam.mp4 on the first upload, so neither is packed.
set -euo pipefail
cd "$(dirname "$0")/.."

archive="${1:-$HOME/glow-footage-$(date +%F).tgz}"
reference=$(python3 -c "import json; print(json.load(open('footage/metadata.json'))['reference_audio'])")
cameras=$(python3 -c "import json; print(' '.join(c['file'] for c in json.load(open('footage/metadata.json'))['cameras']))")
for file in $reference $cameras; do
  [ -s "$file" ] || { echo "missing $file: generate the footage first (README.md, step 4)" >&2; exit 1; }
done
ls footage/fans/*.mp4 >/dev/null 2>&1 || { echo "no footage/fans/*.mp4: generate the footage first" >&2; exit 1; }

tar czf "$archive" footage/fans/*.mp4 footage/official/*.mp4
echo "$archive: $(du -h "$archive" | cut -f1)"
tar tzvf "$archive"
