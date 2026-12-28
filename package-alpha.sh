#!/bin/bash
set -euo pipefail
blood_repo=$(cd "${1:?Supply a Blood checkout}" && pwd -P)
cd "$(dirname "$0")"
mkdir -p .build
out=$(mktemp -d "$PWD/.build/alpha-XXXXXX")
echo "Blood Mail alpha in $out"
./package-source.sh "$out/blood-mail"
(
  cd "$out"
  zip -qr Blood-Mail-Source.zip blood-mail
  unzip -q Blood-Mail-Source.zip -d extracted
  diff -qr blood-mail extracted/blood-mail
)
cd "$out/extracted/blood-mail"
unset BLOOD_DB BLOOD_MAIL_CLIENT
./package-demo.sh "$blood_repo"
./package-mac.sh "$blood_repo"
for dir in .build/{offline-demo,connected-mac}-*; do
  diff -qr "$out/blood-mail" "$dir"/unpacked/*/Source
  cp "$dir"/Blood-Mail-*.zip "$out/"
done
cp .build/offline-demo-*/Blood-Mail.html "$out/"
cd "$out"
shasum -a 256 Blood-Mail-{Demo,Mac,Source}.zip Blood-Mail.html > SHA256SUMS
shasum -a 256 -c SHA256SUMS
