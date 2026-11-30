#!/bin/sh
# Copy fld-uat to a scratch folder, apply the patched mergewatch.py, run FLD's mergewatch tests and the backoff test.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
SRC="/Users/changlee/projects/FastLane Drive/fld-uat"
SCRATCH=$(mktemp -d /tmp/mw265.XXXXXX)
rsync -a --exclude .git "$SRC/" "$SCRATCH/"
( cd "$SCRATCH" && git apply "$HERE/fld-mergewatch-backoff.patch" --directory=uat -p2 )
cp "$HERE/test_mergewatch_backoff.py" "$SCRATCH/tests/"
cd "$SCRATCH"
FLD_UAT_STATE_DIR="$SCRATCH/state" uv run --no-project --with pytest python -m pytest -q tests/test_mergewatch.py tests/test_mergewatch_backoff.py
echo "scratch: $SCRATCH (move to ~/attic when done)"
