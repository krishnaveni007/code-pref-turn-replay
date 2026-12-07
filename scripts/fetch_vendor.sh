#!/bin/bash
# Fetch the third-party method repos at the pinned commits into vendor/ (gitignored). Idempotent.
#   scripts/fetch_vendor.sh
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p vendor
fetch() {  # name url sha
  if [ ! -d "vendor/$1/.git" ]; then git clone -q "$2" "vendor/$1"; fi
  git -C "vendor/$1" fetch -q origin "$3" 2>/dev/null || git -C "vendor/$1" fetch -q --tags origin
  git -C "vendor/$1" -c advice.detachedHead=false checkout -q "$3"
  [ "$(git -C "vendor/$1" rev-parse HEAD)" = "$3" ] || { echo "vendor/$1 is not at $3" >&2; exit 1; }
  echo "vendor/$1 @ ${3:0:12}"
}
fetch tellonce      https://github.com/YujunZhou/tellonce.git       f932631692ce779d6fd9c30417a996388f02f3bf  # v1.8.0
fetch TellOnce_exp  https://github.com/YujunZhou/TellOnce_exp.git   abc78f724b721da87dd1a33800b5659473fdcf14
fetch LiveAsset     https://github.com/landian60/LiveAsset.git      8bb3ef1e09b9fe6f42efbe049a5ff70198125ce9  # 0.1.0
