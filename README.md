# Blood Mail for Omarchy

This fork adds an experimental Wayland build of [Blood Mail](https://github.com/elie222/blood-mail). The Linux client uses the BloodCal EGL renderer, GTK file dialogs, Secret Service and desktop notifications. The original macOS instructions follow below.

## Linux build

Use Blood 0.0.23, a C23 compiler with `#embed`, Python 3.12+, curl, secret-tool, pkgconf, GTK 3, libsecret, D-Bus, Wayland, libxkbcommon, libxcb, Mesa EGL/GLES, FreeType, HarfBuzz, fontconfig and ttf-jetbrains-mono-nerd. Run these commands from the repository root with the Blood compiler and its runtime on your path.

```sh
./build-linux
mkdir -p ~/.local/lib/blood-mail ~/.local/bin ~/.local/share/applications
cp -a dist/linux/. ~/.local/lib/blood-mail/
ln -s ../lib/blood-mail/launcher.py ~/.local/bin/bloodmail
install -m644 linux/blood-mail.desktop ~/.local/share/applications/
update-desktop-database ~/.local/share/applications
```

The desktop file expects `~/.local/bin` on the desktop session PATH. It reuses the bloodmail icon if installed. Run `bloodmail` to check the inbox before choosing `xdg-mime default blood-mail.desktop x-scheme-handler/mailto`. Use `bloodmail --compose` for a blank message. Only one pending link can wait for the current draft to close.

## Direct Gmail on Linux

The Linux launcher uses the Gmail provider built from `linux/provider`. It needs neither Inbox Zero nor another BloodMail installation. It reuses existing Gmail authorization in Secret Service and the bloodmail-gmail data directory. The provider and text codecs are adapted from the MIT-licensed BloodMail checkout at revision `2776e4266a94939d0d5e6c43312fcadb642c518d`. See [the provider license](linux/provider/LICENSE).

For a new setup, supply your own Google OAuth desktop client file outside this checkout. Run login again to add another account, then restart the app.

```sh
~/.local/lib/blood-mail/bloodmail-gmail setup /path/to/client.json
~/.local/lib/blood-mail/bloodmail-gmail login
```

A temporary loopback service translates the native UI's existing HTTP protocol to the bundled provider. It binds to 127.0.0.1, uses a random per-session cookie and exits with the app. The provider contacts Google directly. Each signed-in account has separate drafts, search results and operations. Switch with Ctrl+1 through Ctrl+9. Ctrl+0 opens the combined inbox.

- The inbox loads a recent subset of mail. Use search for older messages. Mailbox actions, text composition, replies, simple drafts, verified senders and Gmail signatures are supported.
- Snoozes hide threads locally and expire on refresh. Gmail labels stay unchanged. Snippets and snooze times persist in a private, unencrypted SQLite file under the XDG data directory at `blood-mail/local.sqlite`.
- Ordinary attachments can be downloaded, attached, removed and forwarded. The composer supports up to ten files totaling 15 MiB. Use simple filenames with ASCII letters, numbers, underscores, spaces, dots and hyphens. Inline images and complex MIME drafts are limited. Temporary files live in the private session directory.
- Keep Blood Mail open through the undo period until Gmail confirms delivery. If the result is uncertain, check Sent before retrying. Pending operations are session-only. Draft revision checks happen before the provider write and are not atomic.
- Scheduled delivery, open tracking, shared comments, automatic translation and Inbox Zero automation are unavailable. Some upstream controls are still visible.

The remaining sections describe the original macOS client and its separate backend requirements.

## Upstream macOS alpha

**Open-source native macOS email client for [Inbox Zero](https://github.com/elie222/inbox-zero), written entirely in [Blood](https://blood-lang.org/).**

Blood Mail connects to an [Inbox Zero](https://getinboxzero.com) backend ([source](https://github.com/elie222/inbox-zero)) to give you a fast, keyboard-first desktop mail client with no embedded browser, Electron, or JavaScript runtime. The entire executable — UI, keyboard commands, HTTP, synchronization, encrypted local storage, and compose — is written in Blood using AppKit, CoreText, and Metal.

> **Alpha for Apple Silicon Macs.** Start with the offline demo. Google and Microsoft have been tested with local emulators. Hosted [Inbox Zero](https://getinboxzero.com) uses `inboxzero://` for its Electron app and does not enable Blood Mail’s loopback callback; see [Self-hosted HTTPS sign-in](#self-hosted-https-sign-in) below if you want to wire it up against a self-hosted Inbox Zero deployment.

![Blood Mail split reader with sample mail](reader.png)

## What works today

| Build | Scope |
| --- | --- |
| Blood Mail Demo | Synthetic mail, keyboard navigation, splits, search, compose, local delivery, schedules and attachments. Quitting resets the mailbox. |
| Blood Mail | Connected developer build tested with local Google and Microsoft emulators. No minimum compatible hosted server release has been established. |

The current target is macOS on Apple Silicon. The alpha has a 10 MiB attachment limit and supports one local draft at a time. It does not include a mobile app.

## Try the offline demo

In a new message, choose two, three or four columns beside **Insert table** (or click **Table** after typing an intro paragraph). Press Return to advance through the cells and into a closing paragraph below. **Add row** inserts a line before any footer. Command-Z undoes changes and Command-Shift-Z restores them. Save with Command-S and reopen from Drafts.

From a fresh demo inbox, press J five times to select Paper samples. Press Shift-V for the reading pane or Enter for the full message. The reader displays rectangular tables as grids alongside any intro or closing paragraphs when space permits. Narrow panes, merged cells and complex layouts fall back to text.

On an Apple Silicon Mac, extract `Blood-Mail-Demo.zip` and open `Blood Mail Demo.app`. Press 3 for Studio, Shift-V for the reading pane, J to see the formatted agenda, K to return to the photo thread, and R to reply. While composing, press Command-S to save, then D and Enter to reopen the draft. Press Command-Return to send inside the demo and Z within five seconds to undo. Open Sent to see the result in the original thread. Quit to reset the mailbox. The developer build is ad hoc signed and has no Apple notarization.

Try bulk triage from the fresh inbox. Press 3 for Studio and J to move down. Hold Shift, press Down three times and Up once. Three conversations should be selected. Press E to archive them and Z to undo. Try X, J, J, X to pick two separate threads, or Command-A to select all six in Studio. Press Escape to clear a selection.

Open the first thread and press A. Check that Mira is in To and Luca is in Cc. After sending, open the reply in Sent and press Shift-D to see both recipients. For a file example, start a new draft and use Command-Shift-U twice, choosing one sample file each time. After the message reaches Sent, press F on it to forward both attachments to another sample address.

From the inbox, press Down, L and Enter to add Atlas to the second conversation. Click Atlas in the sidebar to see all three matching conversations. Press Down, L and R to remove the label again. L then E lets you rename or recolor a label. L then N creates one. Changes stay in the demo until you quit.

Try making a split in the demo. Press Command-K, choose Manage inbox splits, press N, name the split Press and add From with `@print.example.com`. Save with Command-Return, press Escape, then press 5 to see both print conversations. Move Press up one position and switch from Studio with Tab. Editing Press to match either the domain or Starred shows four conversations. Browse presets offers Starred and Unread. The sample store keeps split edits, sender grouping and bundle settings until you quit.

To try scheduled mail, compose a message and press Command-Shift-L. Choose a normal time and optional reminder or use one of the five-second demo choices. The countdown starts when you confirm. Press T from the inbox to review Scheduled. Cancel send restores the message in Drafts. Cancel reminder leaves the sent copy intact. An unanswered follow-up returns to the demo inbox. All timers stop and the local messages disappear when you quit.

The [demo entry point](demo.blood) runs the same Blood desktop loop with 18 synthetic messages. Its virtual filesystem, credential store and HTTP stub keep the sample session separate from your mail. Drafts, local Sent messages and queued changes last only for the current process. The demo can’t deliver mail to an external address. The connected app requires a connection to send. Provider sign-in, sync and delivery are tested separately with local emulators. Performance comparisons use the connected client's executable.

## Build from source

Use an Apple Silicon Mac with Xcode command line tools, Python 3, [Blood 0.0.23](https://github.com/anomalyco/blood/releases/tag/v0.0.23) and a checkout of [Blood](https://github.com/anomalyco/blood) containing the commit in package.lock. From this directory, run the script for your preferred build.

```sh
blood pkg fetch
./package-demo.sh /path/to/blood
./package-mac.sh /path/to/blood
```

Each script compiles, tests and packages the selected app and runs offscreen checks on the extracted archive. Find the screenshots in the printed directory under `proof/`. The connected client depends on a compatible [Inbox Zero](https://github.com/elie222/inbox-zero) backend. This repository contains only the client. The server and Google and Microsoft emulator tests are maintained in [Inbox Zero](https://github.com/elie222/inbox-zero).

## Package a complete alpha

Run `./package-alpha.sh /path/to/blood` to produce a source ZIP, offline demo ZIP, connected Mac ZIP, self-contained screenshot gallery and SHA-256 checksums. The script builds both apps from the extracted source archive, runs their offscreen checks and compares the source shipped inside each app archive with the standalone source. It writes to a new directory under `.build`. Run `shasum -a 256 -c SHA256SUMS` in that directory to verify the four files. The apps use ad hoc signatures and are for local testing.

## Mac app size

The connected Blood Mail alpha 4 development build measured **7.78 MB** against **377.82 MB** for [Inbox Zero 0.1.35 for Apple Silicon](https://github.com/elie222/inbox-zero/releases/download/desktop-v0.1.35/Inbox-Zero-0.1.35-mac-arm64.zip). Features and signing differ. The comparison counts uncompressed file bytes inside each app, excluding symlinks, using decimal MB. It excludes mailbox data, operating system libraries and ZIP metadata. It measures neither runtime memory nor launch speed.

Run this with the connected build and the Electron release archive. The script verifies ZIP integrity and checks the main executables for arm64. It reports archive hashes, versions, file counts and byte totals. It does not launch either client or verify signing identities.

```sh
python3 -B measure/bundle_size.py /path/to/Blood-Mail-Mac.zip /path/to/Inbox-Zero-0.1.35-mac-arm64.zip
```

| Archive | SHA-256 |
| --- | --- |
| Blood Mail alpha 4 | `575adfe7006c77ed6f07b278e1687d1c0504b796e0b53d96eb5d5f4c01b7a90b` |
| Inbox Zero 0.1.35 | `c09f616fd3adb0a11724b1f0b8c4cd4a93478caeb0a467d639e9131e4a271c9d` |

## Measure memory locally

Run from the standalone checkout on an Apple Silicon Mac with Blood and Python 3.10 or newer. This uses synthetic mail, a temporary encrypted cache and offscreen rendering. No Inbox Zero server or personal mailbox is needed. Allow about eight minutes.

```sh
./build.sh
blood build bloodmail.bench.main -o .build/interactive-seed
python3 -B measure/retention.py .build/interactive-seed 300 --breakdown
```

Copy the run directory printed at startup into the following command. For a packaged build, add `--app "/path/to/Blood Mail.app/Contents/MacOS/BloodMail"` to both Python commands. Keep the same executable and fixture for both steps.

```sh
python3 -B measure/retention_report.py RUN_DIRECTORY .build/interactive-seed
```

Open `report/index.html` inside the run directory. The report includes a timeline, counters and screenshots. The test idles for five minutes with 10,000 messages, warms up three times, then repeats navigation, reading, search, a split switch and draft discard 30 times. The idle targets are 200 MiB and 1% of one core. After cycle 30 the physical footprint may grow at most 10 MiB from warmup, with no extra threads, non-workqueue threads or file descriptors. A completed run that fails the limits still produces data for the report.

Graphics samples are collected separately while input is paused. The report compares total and unmapped graphics from the same macOS observation. It also reports how often memory crossed the growth limit during the run. Neither an intermediate spike nor later cooldown changes the cycle 30 result.

For a repeatability check, run the same measurement three times in sequence. Supply the three distinct output directories and a new report directory. The comparison rejects duplicate traces, changed executables, different fixtures and unequal final images. It includes failed samples.

```sh
python3 -B measure/repeat_memory.py ".build/Blood Mail.app/Contents/MacOS/BloodMail" .build/interactive-seed .build/memory-comparison RUN_1 RUN_2 RUN_3
```

To check the search focus change against alpha 9, use two connected executables on the same Mac. The report compares Metal submissions and checks final PNG bytes and replay state across nine workflows. Frame counts do not measure screen latency.

```sh
python3 -B measure/focus_frames.py .build/interactive-seed /path/to/alpha9/BloodMail /path/to/current/BloodMail .build/focus-comparison
```

## Self-hosted HTTPS sign-in

Upstream/hosted [Inbox Zero](https://github.com/elie222/inbox-zero) only enables the `inboxzero://` desktop callback used by Electron and does not include Blood Mail-specific auth changes. To connect Blood Mail to your own self-hosted Inbox Zero instance, add a `client=blood-mail` loopback return mode (`http://127.0.0.1:<PORT>/auth-callback`) to `/api/mobile-auth/browser-start` (plus the `HEAD` capability check returning `204` and `X-Blood-Mail-Callback`), set `BLOOD_MAIL_AUTH_PORT`, and point Blood Mail at your server origin and port.

From the extracted Blood Mail folder, check a server before signing in. Replace the example origin and port with the deployment’s settings. This requires the connected app from alpha 6 or later.

```sh
BLOOD_MAIL_URL=https://mail.example.org BLOOD_MAIL_AUTH_PORT=34210 \
  "./Blood Mail.app/Contents/MacOS/BloodMail" --check-server
```

The command sends one unauthenticated HTTPS HEAD request using the same compatibility check as sign-in. It does not read a mail profile, request credentials, bind a port or open a browser. For a native offscreen screenshot append `--headless-render check.png`. The image includes the server address. Private IP addresses and redirects are unsupported.

| Exit | Meaning |
| --- | --- |
| 0 | Server advertises the configured callback. OAuth and mailbox access still need testing. |
| 7 | Invalid arguments, origin or port |
| 10 | Server reports sign-in disabled |
| 11 | Server callback differs from the expected loopback address or port |
| 12 | Incompatible HTTP response or missing callback header |
| 13 | Connection failed, request timed out, server failed or rate limit reached |

Open `Blood Mail.app` from Finder on an Apple Silicon Mac. On first launch, enter your Inbox Zero server’s HTTPS origin and callback port. Select **Continue** or press Return to save them. Check the displayed origin before selecting Google or Microsoft. Use **Edit server settings** to correct the address or port before signing in.

The alpha needs a compatible deployment. Use a disposable test mailbox. Real login and persistent Keychain access are still unverified. The app is ad hoc signed and macOS may block downloaded builds.

Finder launches use `~/Library/Application Support/Blood Mail`. The `server.json` file stores the server address and callback port. The app uses Keychain for the session and cache secret. Changing servers selects a separate credential entry. Sign out before changing servers if you want to remove the previous session. Keep the profile private.

The optional `--https --keychain` launch path supports a dedicated Inbox Zero deployment configured for a loopback desktop callback. Its HTTP exchange is tested with a stub. The real server, system browser and persistent Keychain combination still needs verification on a dedicated Mac with test accounts.

Set `BLOOD_MAIL_AUTH_PORT` on the server and client to the same decimal port between 1024 and 65535, for example `34210`. The server must include the Blood Mail callback changes. Leave `DESKTOP_AUTH_ORIGIN` unchanged for Electron. Blood Mail does not register the `inboxzero://` scheme.

Press G or M to start a compatibility check. Blood Mail makes an unauthenticated `HEAD /api/mobile-auth/browser-start?client=blood-mail` request before opening the browser. Escape cancels. The server must return status 204 and an `X-Blood-Mail-Callback` header matching the fixed loopback address and configured port. Reverse proxies must pass HEAD requests and preserve this response header. The client never follows a callback address supplied by a server.

| Sign-in screen | What to check |
| --- | --- |
| Could not reach Inbox Zero | Verify the HTTPS origin, network and TLS certificate. Try again. |
| Server needs an update | Deploy the compatible browser-start route. Check the proxy if the server already supports Blood Mail. |
| Sign-in disabled | Set `BLOOD_MAIL_AUTH_PORT` on the server and restart it. |
| Callback mismatch | Confirm every server replica and the Mac use the same port. |
| Cannot listen on the port | Quit any other instance using it and retry. |

A successful check confirms callback configuration only. OAuth, session exchange, Keychain access and mailbox permissions still need to succeed.

The browser-start request selects `client=blood-mail`. The server stores this return mode with the pending login. Success and cancellation both return to `http://127.0.0.1:PORT/auth-callback`. The host and path are fixed. The port comes from server configuration. Keep it consistent across replicas and while a sign-in is pending. When the port is unset, Blood Mail sign-in is disabled and existing desktop and mobile flows remain available.

Set `BLOOD_MAIL_URL` to the canonical HTTPS origin of the deployment. Use a lowercase DNS name, optionally with a nondefault port. Omit paths and trailing slashes. The HTTPS transport uses Blood’s default trust roots and rejects private addresses. Set `BLOOD_MAIL_RUN` to a persistent, private, writable directory dedicated to that profile. Verify the origin shown above the sign-in buttons. Sign-in requires a Secure, HttpOnly `__Secure-better-auth.session_token` cookie from the exchange endpoint. The protected profile ignores the emulator’s Graph host. Large attachments that depend on a direct Microsoft upload session remain unavailable in this mode.

After deploying the matching backend and setting its callback port, open Terminal in the extracted folder containing `Blood Mail.app`. Replace the example origin with your deployment. Choose an unused profile folder on a private volume and keep using it for that account.

```sh
export BLOOD_MAIL_URL=https://mail.example.org
export BLOOD_MAIL_AUTH_PORT=34210
export BLOOD_MAIL_RUN="$PWD/alpha-profile"
mkdir -p -m 700 "$BLOOD_MAIL_RUN" &&
  "./Blood Mail.app/Contents/MacOS/BloodMail" --https --keychain
```

Check the displayed server before pressing G for Google or M for Microsoft. Complete authorization in the system browser. Use a disposable account you control. Archive, delete and send can affect real mail. Quit and reopen with the same profile to check persistence. Keep the profile separate from source control and never share it with a bug report.

## License

See [LICENSE](LICENSE) for the GNU Affero General Public License v3.
