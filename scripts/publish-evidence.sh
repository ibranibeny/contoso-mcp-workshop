#!/usr/bin/env bash
# TEMPORARY (workshop validation): pushes out/ to the branch ci-evidence-<branch> of the upstream repository.
set -euo pipefail
cd "$(dirname "$0")/.."
DEST="$(mktemp -d)"
cp -r out/. "$DEST/"
cd "$DEST"
BRANCH="ci-evidence-${GITHUB_REF_NAME//\//-}"
git init -q
git checkout -q -b "$BRANCH"
git add -A
git -c user.name="github-actions[bot]" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit -qm "CI evidence for ${GITHUB_SHA}"
git push -q -f "https://x-access-token:${GH_TOKEN}@github.com/${GITHUB_REPOSITORY}.git" "$BRANCH"
echo "pushed $BRANCH"
