#!/bin/bash
# Explicit inputs keep developer profiles and build products out of source archives.
set -euo pipefail
cd "$(dirname "$0")"
src=${1:?Supply a new source directory}
mkdir "$src"
mkdir "$src/measure"
cp *.blood package.lock Info.plist .gitignore README.md LICENSE reader.png "$src/"
cp build.sh package-{source,alpha,demo,mac}.sh "$src/"
cp measure/{check_demo,desktop_origin,offline_fixture,headless}.py "$src/measure/"
cp measure/{bundle_size,retention,retention_report,reader_memory_report}.py "$src/measure/"
cp measure/{repeat_memory,retention_diagnostic,thread_rows,focus_frames}.py "$src/measure/"
