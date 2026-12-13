#!/bin/bash
# update-github.sh
# Copies the latest AI Impact Observatory (downloaded from Claude) into this
# repository and publishes it to GitHub.
#
# How to use:
#   1. Ask Claude for the latest project zip. It is called
#      AI-Impact-Observatory-latest.zip and should be saved in your Downloads folder.
#   2. In this folder, run:   ./update-github.sh
#      (add -y to skip the confirmation question)
#
# The script uses the newest AI-Impact-Observatory-latest*.zip in Downloads.
# Set DOWNLOADS=/some/folder to look somewhere else.

set -euo pipefail

SITE_URL="https://joselaffitte82.github.io/ai-impact-observatory/"
REPO="$(cd "$(dirname "$0")" && pwd)"
DOWNLOADS="${DOWNLOADS:-$HOME/Downloads}"
YES="no"
[ "${1:-}" = "-y" ] && YES="yes"

say()  { printf '\n\033[1m%s\033[0m\n' "$1"; }
fail() { printf '\n\033[31mStopped: %s\033[0m\n' "$1" >&2; exit 1; }

# ---- 0. Checks -------------------------------------------------------------
git -C "$REPO" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
  || fail "this folder is not a git repository. Put the script in your ai-impact-observatory folder."
git -C "$REPO" remote get-url origin >/dev/null 2>&1 \
  || fail "this repository has no GitHub remote called 'origin'."

# ---- 1. Find the download from Claude --------------------------------------
say "1/3  Looking for the latest download from Claude in $DOWNLOADS"
ZIP="$(ls -t "$DOWNLOADS"/AI-Impact-Observatory-latest*.zip 2>/dev/null | head -n 1 || true)"
[ -n "$ZIP" ] || fail "no AI-Impact-Observatory-latest.zip in $DOWNLOADS.
Ask Claude: \"Send me the latest AI Impact Observatory project zip\", save it, and run this again."
echo "Using: $(basename "$ZIP")"
if [ -n "$(find "$ZIP" -mtime +2 2>/dev/null)" ]; then
  echo "Note: this file is more than 2 days old. Ask Claude for a new one if you want today's data."
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
unzip -q "$ZIP" -d "$TMP" || fail "could not open the zip file. Download it again."

# The project may be at the top of the zip or inside one folder.
if [ -f "$TMP/run.py" ]; then
  SRC="$TMP"
else
  FOUND="$(find "$TMP" -maxdepth 2 -name run.py | head -n 1)"
  [ -n "$FOUND" ] || fail "this zip does not look like the AI Impact Observatory project (no run.py)."
  SRC="$(dirname "$FOUND")"
fi
[ -f "$SRC/dashboard/index.html" ] || fail "the zip has no dashboard/index.html."

# ---- 2. Copy into the repository -------------------------------------------
say "2/3  Copying the new version into $REPO"
git -C "$REPO" pull --ff-only --quiet || fail "could not get the latest version from GitHub. Check your internet connection."
# Leave out files that must not overwrite the repository's own ones.
rm -rf "$SRC/.git" "$SRC/.github" "$SRC/.gitignore" "$SRC/data/raw" "$SRC/logs" "$SRC/update-github.sh"
find "$SRC" -name '__pycache__' -type d -prune -exec rm -rf {} +
cp -R "$SRC"/. "$REPO"/
cp "$REPO/dashboard/index.html" "$REPO/index.html"   # the page GitHub Pages shows

# ---- 3. Publish with git ---------------------------------------------------
say "3/3  Publishing to GitHub"
cd "$REPO"
git add -A
if git diff --cached --quiet; then
  echo "Nothing new: GitHub already has this version."
  exit 0
fi
echo "Files that changed:"
git diff --cached --stat | tail -n 15

if [ "$YES" != "yes" ]; then
  printf '\nPublish these changes to GitHub? [y/N] '
  read -r ANSWER
  case "$ANSWER" in
    y|Y|yes|YES) ;;
    *) git reset --quiet; echo "Cancelled. Nothing was published (the new files stay in this folder until the next run)."; exit 0 ;;
  esac
fi

git commit --quiet -m "Update dashboard $(date +%Y-%m-%d)"
git push --quiet || fail "the push to GitHub failed. Your changes are saved locally; run 'git push' when the problem is fixed."

say "Done. The page updates in 1–2 minutes:"
echo "$SITE_URL"
