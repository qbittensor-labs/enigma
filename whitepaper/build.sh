#!/usr/bin/env bash
# Build the Enigma white papers / briefs from LaTeX to PDF.
#
# The generated *.pdf are gitignored; regenerate them with this script.
# Requires `tectonic` (self-contained LaTeX, no system TeX needed):
#   https://tectonic-typesetting.github.io/en-US/install.html
#   macOS:  brew install tectonic
#
# Usage:
#   ./build.sh              # build every *.tex in this directory
#   ./build.sh breaking_btc.tex breaking_pqc.tex   # build specific files
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v tectonic >/dev/null 2>&1; then
  echo "error: 'tectonic' not found. Install it: https://tectonic-typesetting.github.io/en-US/install.html" >&2
  exit 1
fi

files=("$@")
if [ ${#files[@]} -eq 0 ]; then
  files=(*.tex)
fi

for f in "${files[@]}"; do
  echo ">> building ${f%.tex}.pdf"
  tectonic "$f"
done
echo "done."
