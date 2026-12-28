#!/bin/bash
# Compile only from the source included in the selected archive.
set -euo pipefail
cd "$(dirname "$0")"
blood_repo=${1:?Supply a Blood git checkout containing the package.lock revision}
revision=$(awk -F'"' '/commit: "/ {print $2}' package.lock | sort -u)
[[ "$revision" =~ ^[0-9a-f]{40}$ ]]
git -C "$blood_repo" cat-file -e "$revision^{commit}"
[[ $(uname -sm) == "Darwin arm64" ]]
mkdir -p .build
case ${2:-connected} in
  demo)
    name="Blood Mail Demo"
    entry=bloodmail.demo.main
    prefix=offline-demo
    archive=Blood-Mail-Demo.zip
    ;;
  connected)
    name="Blood Mail"
    entry=bloodmail.main
    prefix=connected-mac
    archive=Blood-Mail-Mac.zip
    ;;
  *) echo "Expected demo or connected" >&2; exit 2 ;;
esac
out=$(mktemp -d "$PWD/.build/$prefix-XXXXXX")
echo "$name in $out"
root="$out/$name"
app="$root/$name.app"
src="$root/Source"
mkdir -p "$app/Contents/MacOS" "$root/Notices" "$out/build"
./package-source.sh "$src"
cp README.md reader.png LICENSE "$root/"
for file in LICENSE THIRD-PARTY-NOTICES.md UNICODE-LICENSE.txt; do
  git -C "$blood_repo" show "$revision:$file" > "$root/Notices/Blood-$file"
done
echo "Blood dependencies from https://github.com/anomalyco/blood at $revision" > "$root/Notices/revision.txt"
cp "$src"/*.blood "$src/package.lock" "$out/build/"
(
  unset BLOOD_DB
  cd "$out/build"
  blood test
  blood check
  blood lint
  blood build "$entry" -o "$app/Contents/MacOS/BloodMail"
  cmp package.lock "$src/package.lock"
)
cp Info.plist "$app/Contents/Info.plist"
if [[ "$entry" == bloodmail.demo.main ]]; then
  plutil -replace CFBundleIdentifier -string dev.bloodmail.offline-demo "$app/Contents/Info.plist"
  plutil -replace CFBundleName -string 'Blood Mail Demo' "$app/Contents/Info.plist"
fi
codesign --force --sign - "$app"
codesign --verify --strict "$app"
if [[ "$entry" == bloodmail.main ]]; then
  cat > "$root/Read me.txt" <<'CONNECTED'
Blood Mail for Apple Silicon Mac · alpha developer build

This is the connected developer app. Use a disposable test account. This
build is ad hoc signed and has no Developer ID signature or notarization.
Real account login and Keychain recovery remain unverified.

Open Blood Mail.app and enter your Inbox Zero server address and callback
port. Select Continue, verify the server, then choose Google or Microsoft.
The server must support Blood Mail sign-in. Ask your administrator for the
address and port. For sample mail without a server, use Blood Mail Demo.

Quit before replacing the app. Keep a copy of the previous app bundle.
Replacing or removing the bundle leaves profile files in place. Revert only
to a build that understands the same cache and draft formats.

Source is included under the repository license. To rebuild from Source
with Blood 0.0.23 run ./build.sh. The dependency versions are in package.lock.
CONNECTED
else
cat > "$root/Read me.txt" <<'GUIDE'
Blood Mail Demo for Apple Silicon Mac (alpha)

Open Blood Mail Demo.app for an offline sample inbox. The app is locally signed
for development. It has no Developer ID signature or Apple notarization.

Everything in the inbox is synthetic. Changes, drafts and queued actions stay
in memory and disappear on quit. Do not use this demo for real mail. Provider
sign-in, external delivery, sync, system file operations and printing are unavailable.
Send adds a message to the local Sent folder after five seconds. Nothing leaves
the demo. Press Z during the countdown to keep editing.

Try these shortcuts
  C                Compose a message to a sample address like mira@example.com
  /                Find a saved snippet while composing
  Command-S        Save a draft, then D and Enter to reopen it
  Command-Shift-U  Attach a sample spreadsheet or text file
  Command-Shift-P  Pop out or dock the draft
  Command-Shift-,  Review local edits before discarding
  Command-Shift-L  Choose delivery time and an optional follow-up
  Command-Shift-I  Insert a sample print into the message
  Command-Return   Add a message to demo Sent after the undo window
  Tab, Shift-Tab   Cycle through inbox splits
  Shift-P          Expand or shorten the preview in the list
  3, then Shift-V  Read the Studio split alongside the message list
  J and K          Browse conversations
  Up and Down      Move between messages in a conversation
  Enter            Expand a message or reply to it
  Command-Shift-9  Quote a paragraph. Tab and Shift-Tab adjust depth.
  Drag then Enter  Quote the selected passage and type below it
  R, A or F        Reply, reply all or forward with attachments
  Shift-D          Show the recipients of a message
  Command-K        Search commands
  Command-Shift-F  Open advanced search
  E, then Z        Archive a conversation and undo
  Command-Shift-L  Switch light and dark themes

The source uses Blood 0.0.23. To rebuild the executable, in Source run
  blood build bloodmail.demo.main -o BloodMailDemo

The benchmarked client uses bloodmail.main. This demo
uses bloodmail.demo.main and the same desktop event loop with sample services.
GUIDE
fi
(
  cd "$out"
  /usr/bin/zip -qr "$archive" "$name"
  mkdir unpacked
  /usr/bin/unzip -q "$archive" -d unpacked
)
extracted="$out/unpacked/$name/$name.app"
codesign --verify --strict "$extracted"
cmp "$app/Contents/MacOS/BloodMail" "$extracted/Contents/MacOS/BloodMail"
if [[ "$entry" == bloodmail.main ]]; then
  python3 -B measure/desktop_origin.py "$extracted/Contents/MacOS/BloodMail" "$out/proof"
else
  python3 -B measure/check_demo.py "$extracted" "$out/proof"
fi
(cd "$out" && shasum -a 256 "$archive" > "$archive.sha256")
