#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
app="$PWD/.build/Blood Mail.app/Contents"
mkdir -p "$app/MacOS"
cd "${BLOOD_MAIL_CLIENT:-$PWD}"
blood test
blood check
blood lint
blood build bloodmail.main -o "$app/MacOS/BloodMail"
cp Info.plist "$app/"
codesign --force --sign - "${app%/Contents}"
