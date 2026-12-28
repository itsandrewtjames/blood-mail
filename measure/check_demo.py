"""Test the extracted offline app with no checkout, server or user session."""

import base64
import hashlib
import html
import plistlib
import json
import re
import subprocess
import sys
from pathlib import Path


def verify(bundle, proof):
    executable = bundle / "Contents/MacOS/BloodMail"
    proof.mkdir()
    home = proof / "empty-home"
    home.mkdir()
    env = {
        "HOME": str(home),
        "TMPDIR": str(home),
        "PATH": "/usr/bin:/bin",
        "BLOOD_MAIL_MODE": "verify",
        "BLOOD_MAIL_URL": "http://localhost:2",
        "BLOOD_MAIL_RUN": str(home / "other-session"),
    }
    composer = "c,click:720:168,type:mira@example.com,click:720:210,type:Project introduction,click:720:247,type:/"
    prices = ("c,click:720:168,type:mira@example.com,click:720:210,type:Print costs,"
              "click:747:656,type:Paper,enter,type:Price,enter,type:Ivory,enter,type:£24,click:809:691,cmd-z")
    mixed_table = ("c,click:720:168,type:mira@example.com,click:720:210,type:Mixed quote,"
                   "click:720:247,type:Here are the print options:,click:1056:691,click:747:656,"
                   "type:Paper,enter,type:Price,enter,type:Cotton,enter,type:£28,enter,type:Let me know which works.")
    second_row = prices + ",cmd-shift-z,type:Stone,enter,type:£32"
    intro = "Hi mira,\n\nThanks for reaching out. I’d love to hear more about the project. Thanks!"
    message = "The crop looks great."
    draft = ("c,click:720:168,type:mira@example.com,click:720:210,type:Atlas cover,"
             f"click:720:247,type:{message}")
    quote = (draft + ",enter,cmd-shift-9,type:Can we print on Friday?,enter,tab,"
             "type:We have a morning slot.,enter,tab,type:Press time is 9 am.,"
             "enter,shift-tab,shift-tab,type:Please confirm.,enter,enter,type:Friday works for me.")
    quote_html = ("<div>The crop looks great.</div><blockquote><div>Can we print on Friday?</div>"
                  "<blockquote><div>We have a morning slot.</div><blockquote><div>Press time is 9 am.</div>"
                  "</blockquote></blockquote><div>Please confirm.</div></blockquote><div>Friday works for me.</div>")
    sent = ",cmd-enter,wait-demo,cmd-k,type:go to sent,enter,enter"
    forwarded_links = "3,shift-v,j,f,click:720:168,type:editor@example.com" + sent
    done = "enter,r,click:720:247,type:" + message + ",cmd-shift-enter"
    advanced = "cmd-shift-f,type:Atlas,click:575:186,type:mira,click:580:285,type:cover proofs,click:313:535"
    refine = advanced + ",cmd-enter,cmd-shift-f"
    manage = "cmd-k,type:manage inbox,enter"
    form = manage + ",n,click:455:142,type:Press,click:310:266,click:437:286,type:@print.example.com"
    created = form + ",cmd-enter,escape,5"
    moved = created + "," + manage + ",click:1072:522,escape"
    edited = moved + "," + manage + ",click:1116:436,click:489:364,click:546:192,cmd-enter,escape"
    bundles = "cmd-k,type:enable split bundles,enter," + manage + ",click:856:352,escape"
    senders = "cmd-k,type:group by sender,enter"
    later = draft + ",cmd-shift-l"
    quick = later + ",down,down,down"
    planned = later + ",enter,down,enter"
    released = quick + ",enter" + ",settle" * 12
    illustration = draft + ",cmd-shift-i"
    pictures = illustration + ",enter,cmd-shift-i,type:alpine,enter"
    picker = draft + ",cmd-shift-u"
    attached = picker + ",enter,cmd-shift-u,enter"
    recovered = attached + ",cmd-s,d,enter"
    edited_saved = recovered + ",click:720:247,type:changed"
    discard_saved = edited_saved + ",click:1100:120"
    forwarded = recovered + sent + ",f"
    preview = recovered + sent + ",cmd-k,type:preview print,enter"
    split_walk = "j,j,j,j,tab,j,j"
    studio = [0, 2, 4, 7, 9, 15]
    bulk_rows = {}
    cases = [
        ("forward-files", forwarded, "writing=true to_bytes=0 .*files=2 "),
        ("forward-sent", forwarded + ",click:720:168,type:editor@example.com,cmd-enter,wait-demo,escape,up,enter,shift-d", "cursor=0 reader=true .*writing=false .*send=confirmed rows=2 "),
        ("reply-all", "enter,a", "writing=true .*body_bytes=0 "),
        ("sent-all", "enter,a,click:720:325,type:" + message + sent + ",shift-d", "reader=true .*writing=false .*rows=1 "),
        ("minimize", draft + ",escape", "writing=false "),
        ("resume-typed", draft + ",escape,c", "writing=true "),
        ("image-picker", illustration, "writing=true .*panel=sample-images"),
        ("image-insert", pictures, "writing=true .*files=2 .*panel=mail"),
        ("image-reopen", pictures + ",cmd-s,d,enter", "writing=true .*files=2 "),
        ("image-remove", pictures + ",click:1170:659,cmd-s,d,enter", "writing=true .*files=1 "),
        ("image-sent", pictures + sent, "reader=true .*writing=false .*send=confirmed"),
        ("file-picker", picker, "writing=true .*panel=sample-files"),
        ("files", attached, "writing=true .*files=2 "),
        ("files-recovered", recovered, "writing=true .*files=2 "),
        ("preview-csv", preview, "panel=table"),
        ("preview-notes", preview + ",j", "panel=text"),
        ("remove-file", attached + ",click:1170:659,cmd-s,d,enter", "writing=true .*files=1 "),
        ("review-saved", discard_saved, "writing=true .*body_bytes=28 .*files=2 .*panel=discard-options"),
        ("escape-discard", discard_saved + ",escape", "writing=true .*body_bytes=28 .*files=2 .*panel=mail"),
        ("recover-saved", discard_saved + ",down,enter,escape,d,enter", "writing=true .*files=2 .*panel=mail"),
        ("discard-options", draft + ",cmd-shift-comma", "panel=discard-options"),
        ("keep-edits", draft + ",cmd-shift-comma,enter", "writing=true .*panel=mail"),
        ("discard-local", draft + ",cmd-shift-less,down,enter", "writing=false "),
        ("undocked", draft + ",cmd-shift-p", "writing=true "),
        ("docked", draft + ",cmd-shift-p,cmd-shift-p", "writing=true "),
        ("delivery", later, "writing=true .*panel=delivery"),
        ("followup", later + ",enter", "writing=true .*panel=followup"),
        ("slow-plan", quick + ",settle" * 12 + ",enter", "writing=false .*panel=scheduled"),
        ("planned", planned, "writing=false .*panel=scheduled"),
        ("cancel-plan", planned + ",click:1145:166,escape,d,enter", "writing=true .*rows=1 .*panel=mail"),
        ("released", released, "writing=false .*panel=scheduled"),
        ("cancel-reminder", released + ",click:1145:166", "writing=false .*panel=scheduled"),
        ("reminded", quick + ",down,enter" + ",settle" * 22 + ",escape,1", "writing=false .*rows=17 .*panel=mail"),
        ("hold", draft + ",cmd-enter", "writing=false"),
        ("cancel", draft + ",cmd-enter,z", "writing=true"),
        ("nested-quote", quote, "writing=true "),
        ("quote-reopen", quote + ",cmd-s,d,enter,click:1170:690", "writing=true "),
        ("draft-list", draft + ",cmd-s,d", "writing=false .*rows=1 "),
        ("reopen", draft + ",cmd-s,d,enter", "writing=true"),
        ("sent", draft + ",cmd-s,d,enter" + sent, "reader=true .*writing=false .*rows=1 "),
        ("sent-reply", "enter,r,click:720:247,type:" + message + sent, "reader=true .*writing=false .*rows=1 "),
        ("snippets", composer, "writing=true .*panel=snippets"),
        ("snippet-insert", composer + ",type:int,enter,type: Thanks!", f"body_hash={hashlib.sha256(intro.encode()).hexdigest()}"),
        ("snippet-escape", composer + ",escape,type:ok", f"body_hash={hashlib.sha256(b'/ok').hexdigest()}"),
        ("split-unread-focus", split_walk, "cursor=2 reader=false split=1 .*rows=11 "),
        ("split-all-return", split_walk + ",shift-tab", "cursor=4 reader=false split=0 .*rows=16 "),
        ("split-unread-return", split_walk + ",shift-tab,tab", "cursor=2 reader=false split=1 .*rows=11 "),
        ("split-preview", "tab,tab,shift-p,down", "cursor=1 reader=false split=2 .*rows=6 "),
        ("pinned-empty", "click:1035:28", "cursor=0 reader=false split=0 "),
        ("pinned-open", "click:1035:28,click:370:165", "cursor=1 reader=true split=0 "),
        ("pinned-return", "click:1035:28,j,enter,escape", "cursor=1 reader=false split=0 "),
        ("pinned-list", "click:1035:28,click:1035:28", "cursor=0 reader=false split=0 "),
        ("split-layout", "4,shift-tab,down,shift-v", "cursor=1 reader=true split=2 .*rows=6 "),
        ("inbox", "up", "cursor=0 reader=false split=0 .*rows=16 "),
        ("split-manager", manage, "panel=splits"),
        ("startup-tab", manage + ",click:855:350", "split=0 .*panel=splits"),
        ("startup-reset", manage + ",click:855:350,click:1168:180", "split=0 .*panel=splits"),
        ("split-form", form, "panel=splits"),
        ("split-created", created, "split=4 .*rows=2 .*panel=mail"),
        ("split-moved", moved, "split=3 .*rows=2 .*panel=mail"),
        ("split-cycle", moved + ",3,tab", "split=3 .*rows=2 .*panel=mail"),
        ("split-edited", edited, "split=3 .*panel=mail"),
        ("split-deleted", moved + "," + manage + ",click:1180:436,click:405:164,escape", "split=0 .*rows=16 .*panel=mail"),
        ("split-hidden", manage + ",click:970:352,escape", "split=0 .*rows=10 .*panel=mail"),
        ("split-presets", manage + ",click:1020:95", "panel=splits"),
        ("split-starred", manage + ",click:1020:95,click:1170:182,escape,5", "split=4 .*rows=2 .*panel=mail"),
        ("bundle", bundles, "reader=false .*rows=12 .*panel=mail"),
        ("bundle-open", bundles + ",enter", "reader=false .*rows=16 .*panel=mail"),
        ("sender-group", senders, "reader=false .*rows=15 .*panel=mail"),
        ("sender-open", senders + ",down" * 10 + ",enter", "reader=false .*rows=16 .*panel=mail"),
        ("keyboard", "down,down", "cursor=2 reader=false split=0 .*rows=16 "),
        ("enter", "down,down,enter", "cursor=2 reader=true split=0 .*rows=16 "),
        ("unread", "tab", "cursor=0 reader=false split=1 .*rows=11 "),
        ("composer", "down,down,enter,escape,c", "reader=false .*writing=true .*body_bytes=0 "),
        ("labels", "down,l", "cursor=1 reader=false .*panel=labels"),
        ("label-apply", "down,l,enter", "cursor=1 reader=false .*rows=16 .*panel=mail"),
        ("label-filter", "down,l,enter,cmd-k,type:go to label atlas,enter", "reader=false .*rows=3 .*panel=mail"),
        ("label-remove", "down,l,enter,cmd-k,type:go to label atlas,enter,down,l,r", "reader=false .*rows=2 .*panel=mail"),
        ("label-edit", "l,e", "reader=false .*panel=label-form"),
        ("move-picker", "down,v", "cursor=1 reader=false .*rows=16 .*panel=filing"),
        ("move-cancel", "down,v,escape", "cursor=1 reader=false .*rows=16 .*panel=mail"),
        ("move-reader", "enter,v,type:arc", "reader=true .*panel=filing"),
        ("move-archive", "down,v,type:arc,enter", "reader=false .*rows=15 .*panel=mail"),
        ("move-undo", "down,v,type:arc,enter,z", "reader=false .*rows=16 .*panel=mail"),
        ("done-review", done, "writing=true .*panel=send-review"),
        ("done-cancel", done + ",cmd-enter,z", "writing=true .*send=cancelled .*rows=16 "),
        ("done-inbox", done + ",cmd-enter,wait-demo", "writing=false .*send=confirmed .*rows=15 "),
        ("history", "3,enter", "reader=true .*folded=1 "),
        ("expand", "3,enter,click:793:34", "reader=true .*folded=0 "),
        ("collapse", "3,enter,click:793:34,click:793:34", "reader=true .*folded=2 "),
        ("inline-map", "3,shift-v,j,click:761:324", "panel=link"),
        ("inline-brief", "3,shift-v,j,click:874:324", "panel=link"),
        ("inline-gap", "3,shift-v,j,click:822:324", "reader=true .*panel=mail"),
        ("inline-back", "3,shift-v,j,click:761:324,escape", "reader=true .*panel=mail"),
        ("inline-quote", "3,shift-v,j,drag:665:324:1010,enter,type:Thanks.", "reader=true .*writing=true "),
        ("inline-sent", forwarded_links, "send=confirmed .*panel=mail"),
        ("inline-forward-map", forwarded_links + ",click:761:436", "send=confirmed .*panel=link"),
        ("inline-forward-brief", forwarded_links + ",click:874:436", "send=confirmed .*panel=link"),
        ("wrapped-selection", "3,shift-v,j,drag:1180:290:665:269", "reader=true .*writing=false "),
        ("wrapped-quote", "3,shift-v,j,drag:1180:290:665:269,enter,type:Thanks.", "reader=true .*writing=true "),
        ("passage", "3,enter,j,drag:800:121:432", "reader=true .*writing=false "),
        ("quoted", "3,enter,j,drag:800:121:432,enter,type:Ten works.", "reader=true .*writing=true "),
        ("table-undo", prices, "writing=true .*body_bytes=22 "),
        ("table-create", second_row, "writing=true .*body_bytes=33 "),
        ("table-preview", second_row + ",click:1175:691", "writing=true .*body_bytes=33 "),
        ("table-reopen", second_row + ",cmd-s,d,enter", "writing=true .*body_bytes=33 "),
        ("mixed-table-edit", mixed_table, "writing=true .*body_bytes=76 "),
        ("mixed-table-preview", mixed_table + ",click:1175:691", "writing=true .*body_bytes=76 "),
        ("mixed-table-reopen", mixed_table + ",cmd-s,d,enter", "reader=true .*writing=true .*body_bytes=76 .*blocks=6 "),
        ("mixed-table-reader", mixed_table + ",cmd-enter,wait-demo,escape,cmd-k,type:sent,enter,enter", "reader=true .*writing=false .*send=confirmed .*blocks=6 "),
        ("table-full", "j,j,j,j,j,enter", "cursor=5 reader=true .*blocks=15 "),
        ("table-pane", "j,j,j,j,j,shift-v", "cursor=5 reader=true .*blocks=15 "),
        ("studio", "3,shift-v", "reader=true split=2 .*rows=6 "),
        ("review", "3,shift-v,j", "cursor=1 reader=true split=2 .*blocks=[6-9] "),
        ("full-next", "3,enter,j", "cursor=1 reader=true split=2 .*rows=6 "),
        ("full-archive", "3,enter,e", "cursor=0 reader=true split=2 .*rows=5 .*queued=1 "),
        ("navigate", "3,shift-v,j,j,k", "cursor=1 reader=true split=2 "),
        ("reply", "3,shift-v,r,click:720:247,type:Looks good", "writing=true .*body_bytes=10 "),
        ("advanced", advanced, "search_bytes=0 .*panel=advanced-search"),
        ("advanced-result", advanced + ",cmd-enter", "search_bytes=50 .*rows=1 .*panel=mail"),
        ("advanced-reopen", refine + ",click:602:534", "rows=1 .*panel=advanced-search"),
        ("advanced-refine", refine + ",tab,tab,tab,cmd-a,type:launch photos,click:320:534,cmd-enter", "rows=1 .*panel=mail"),
        ("advanced-enter", "cmd-shift-f,type:Atlas,tab,type:mira,tab,tab,type:cover proofs,enter", "rows=1 .*panel=mail"),
        ("advanced-cancel", "click:350:28,type:Atlas,enter,cmd-shift-f,type:xyz,escape", "search_bytes=5 .*rows=2 .*panel=mail"),
        ("advanced-date", advanced + ",click:555:435,type:2026-10-01,click:555:485,type:2026-09-01,enter", "search_bytes=0 .*panel=advanced-search"),
        ("advanced-clear", advanced + ",click:430:609,cmd-enter", "search_bytes=0 .*rows=16 .*panel=mail"),
        ("search-commit-next", "click:350:28,type:Atlas,enter,j", "cursor=1 reader=false .*search_bytes=5 .*rows=2 "),
        ("search-cancel-next", "click:350:28,type:Atlas,escape,j,j", "cursor=2 reader=false .*search_bytes=0 .*rows=16 "),
        ("search", "click:350:28,type:Atlas", "search_bytes=5 .*rows=2 "),
        ("archive", "e", "rows=15 .*queued=1 "),
        ("reset", "up", "rows=16 .*queued=0 "),
        ("undo", "e,z", "rows=16 .*queued=0 "),
        ("light", "cmd-shift-l", "reader=false split=0 "),
    ]
    for mode, keys, selected in [
        ("range", "3,j,shift-down,shift-down,shift-down,shift-up", [2, 4, 7]),
        ("separate", "3,x,j,j,x", [0, 4]),
        ("all", "3,cmd-a", studio),
    ]:
        for step, action, split, checked, removed in [
            ("select", "", 2, len(selected), []),
            ("archive", ",e", 2, 0, selected),
            ("inbox", ",e,1", 0, 0, selected),
            ("undo", ",e,z", 2, 0, []),
            ("restore", ",e,z,1", 0, 0, []),
        ]:
            name = f"bulk-{mode}-{step}"
            scope = studio if split else range(16)
            bulk_rows[name] = [index for index in scope if index not in removed]
            pattern = f"reader=false split={split} .*selected_count={checked} .*queued={int(bool(removed))} "
            cases.append((name, keys + action, pattern))
    baseline = None
    review = None
    for name, keys, pattern in cases:
        image = proof / f"{name}.png"
        result = subprocess.run(
            [executable, "--headless-render", image, "--frames", "2"],
            cwd=home, env={**env, "BLOOD_MAIL_KEYS": keys}, capture_output=True,
            timeout=20, text=True, check=True,
        )
        log = result.stderr
        if name == "minimize" and "Composer detached=false minimized=true" not in log:
            raise ValueError("Draft was not minimized")
        if name in ("table-undo", "table-create", "table-preview", "table-reopen"):
            extra = "" if name == "table-undo" else "<tr><td>Stone</td><td>£32</td></tr>"
            markup = ("<table><thead><tr><th>Paper</th><th>Price</th></tr></thead>"
                      f"<tbody><tr><td>Ivory</td><td>£24</td></tr>{extra}</tbody></table>")
            preview = "true" if name == "table-preview" else "false"
            if f"preview={preview} markup={digest_text(markup)}" not in log:
                raise ValueError(f"Unexpected price table in {name}")
        if name in ("mixed-table-edit", "mixed-table-preview", "mixed-table-reopen"):
            markup = ("<div>Here are the print options:</div>"
                      "<table><thead><tr><th>Paper</th><th>Price</th></tr></thead>"
                      "<tbody><tr><td>Cotton</td><td>£28</td></tr></tbody></table>"
                      "<div>Let me know which works.</div>")
            preview = "true" if name == "mixed-table-preview" else "false"
            if f"preview={preview} markup={digest_text(markup)}" not in log:
                raise ValueError(f"Unexpected mixed table in {name}")
        if name == "resume-typed" and f"body_hash={digest_text(message)}" not in log:
            raise ValueError("Resuming lost the draft")
        if name in ("image-insert", "image-reopen", "image-remove"):
            ids = [0, 1] if name != "image-remove" else [1]
            html = message + "".join(f'<br><img src="cid:print-{i}@bloodmail.local">' for i in ids)
            if f"Body images={len(ids)}" not in log or f"Inline markup digest={digest_text(html)}" not in log:
                raise ValueError(f"Missing picture or wrong order in {name}")
        if name == "image-sent" and ("Reader images=2" not in log or "bcc=0 attachments=2" not in log):
            raise ValueError("Sent message lost its pictures")
        if name in ("nested-quote", "quote-reopen"):
            preview = "true" if name == "quote-reopen" else "false"
            if f"preview={preview} markup={digest_text(quote_html)}" not in log:
                raise ValueError(f"Quote structure changed in {name}")
        if name in ("startup-tab", "startup-reset"):
            expected = 2 if name == "startup-tab" else 0
            if f"Default tab={expected}" not in log.splitlines():
                raise ValueError(f"Wrong default tab for {name}")
        (proof / f"{name}.log").write_text(log)
        if not re.search("^Replay .*" + pattern, log, re.M) or "offline=true cached=true" not in log:
            raise ValueError(f"Unexpected {name} state in {proof}")
        if name in ("keep-edits", "remove-file", "recover-saved", "files-recovered", "undocked", "docked") and f"body_hash={digest_text(message)}" not in log:
            raise ValueError(f"Lost body in {name}")
        if name in ("undocked", "docked") and f"Composer detached={str(name == 'undocked').lower()}" not in log:
            raise ValueError(f"Wrong window state in {name}")
        if name in ("preview-csv", "preview-notes"):
            expected = {
                "preview-csv": "Section,Owner,Stage,Pages\r\nCover,Mira,Proofing,4\r\nField guide,Theo,Approved,32\r\nMaps,Ravi,In review,8\r\nPhoto essay,Zara,Layout,16\r\n",
                "preview-notes": "Studio review\n\nConfirm the harbor crop with Mira.\nCheck the station map with Theo.\nSend approved proofs to the printer.",
            }[name]
            if f"Sample file digest={digest_text(expected)}" not in log:
                raise ValueError(f"Attachment changed in {name}")
        if not image.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError(f"Invalid image for {name}")
        rows = re.search(r"^Rows (.+)$", log, re.M)
        if not rows:
            raise ValueError("Missing conversation list")
        if name in ("advanced-result", "advanced-enter") and digest_text("Atlas cover proofs") not in rows[1]:
            raise ValueError("Advanced search matched the wrong Atlas thread")
        if name == "advanced-refine" and json.loads(rows[1]) != [f"{digest_text('Re: Atlas launch photos')}/3/true"]:
            raise ValueError("Editing the restored subject failed to replace the original search")
        if name == "inbox":
            baseline = rows[1]
        if name in bulk_rows:
            original = json.loads(baseline)
            if json.loads(rows[1]) != [original[i] for i in bulk_rows[name]]:
                raise ValueError(f"Incorrect conversations or order after {name}")
        if name in ("split-created", "split-moved", "split-cycle", "split-edited",
                    "split-deleted", "split-hidden", "split-starred"):
            original = json.loads(baseline)
            indices = [5, 11]
            if name == "split-hidden":
                indices = [i for i in range(16) if i not in (0, 2, 4, 7, 9, 15)]
            elif name == "split-deleted":
                indices = range(16)
            elif name == "split-starred":
                indices = [1, 9]
            elif name == "split-edited":
                indices = [1, 5, 9, 11]
            if json.loads(rows[1]) != [original[i] for i in indices]:
                raise ValueError(f"Wrong conversations in {name}")
        if name in ("bundle", "bundle-open", "sender-group", "sender-open"):
            original = json.loads(baseline)
            grouped = [0, 2, 4, 7, 15] if name.startswith("bundle") else [10, 14]
            if name.endswith("-open"):
                visible = json.loads(rows[1])
                if sorted(visible) != sorted(original) or visible[grouped[0]:grouped[0]+len(grouped)] != [original[i] for i in grouped]:
                    raise ValueError(f"Incorrect expanded membership in {name}")
            elif f"folded=[{grouped[0]}] expanded=[]" not in log:
                raise ValueError(f"Missing collapsed group in {name}")
        if name in ("inbox", "label-apply", "label-filter", "label-remove"):
            tagged = {"inbox": 7, "label-apply": 8, "label-filter": 3, "label-remove": 2}[name]
            if f"Badges drafts=0 labels={tagged}\n" not in log:
                raise ValueError(f"Wrong number of labels in {name}")
        if name in ("label-filter", "label-remove"):
            original = json.loads(baseline)
            expected = [original[i] for i in ([0, 1, 9] if name == "label-filter" else [0, 9])]
            if json.loads(rows[1]) != expected:
                raise ValueError(f"Wrong conversations in {name}")
        if name == "move-archive" and json.loads(rows[1]) != json.loads(baseline)[:1] + json.loads(baseline)[2:]:
            raise ValueError("Move archived the wrong conversation")
        if name in ("reset", "undo", "light", "move-undo", "move-cancel") and rows[1] != baseline:
            raise ValueError(f"Mailbox did not match initial state after {name}")
        if name in ("review", "full-next", "full-archive"):
            content = re.findall(r"^(?:FocusedMessage|ReaderText) ([0-9a-f]{64})$", log, re.M)
            if len(content) != 2 or (review is not None and content != review):
                raise ValueError(f"Review message or body mismatch in {name}")
            review = content
        if name == "done-cancel":
            if "Sample sent=0 drafts=0 status=cancelled" not in log or f"body_hash={digest_text(message)}" not in log:
                raise ValueError("Undo did not restore the reply")
        if name == "done-inbox":
            if "Sample sent=1 drafts=0 status=confirmed" not in log or json.loads(rows[1]) != json.loads(baseline)[1:]:
                raise ValueError("Sent reply remained in Inbox")
        if name in ("planned", "slow-plan") and ("Sample schedule=PENDING reminder=true" not in log or "Sample sent=0 drafts=0 " not in log):
            raise ValueError("Expected a pending delivery with a reminder")
        if name == "cancel-plan" and ("Sample sent=0 drafts=1 " not in log or "Sample schedule=" in log or f"body_hash={digest_text(message)}" not in log):
            raise ValueError("Cancellation did not return the original draft")
        if name in ("released", "cancel-reminder", "reminded"):
            if "Sample sent=1 drafts=0 " not in log or f"body={digest_text(message)} to={digest_text('mira@example.com')}" not in log:
                raise ValueError(f"Missing scheduled copy in {name}")
            if name == "released" and "Sample schedule=SENT reminder=true" not in log:
                raise ValueError("Missing pending reminder after delivery")
            if name != "released" and "Sample schedule=" in log:
                raise ValueError(f"Reminder remained active in {name}")
            if name == "reminded" and not json.loads(rows[1])[0].startswith(digest_text("Atlas cover") + "/"):
                raise ValueError("Wrong reminder conversation")
        if name in ("hold", "cancel"):
            status = "accepted" if name == "hold" else "cancelled"
            if f"Sample sent=0 drafts=0 status={status}" not in log:
                raise ValueError(f"Unexpected demo send status in {name}")
        if name in ("draft-list", "reopen") and "Sample sent=0 drafts=1 " not in log:
            raise ValueError("Sample draft missing")
        if name in ("cancel", "reopen") and "body_hash=" + digest_text(message) not in log:
            raise ValueError("Editor lost the original draft")
        if name in ("forward-sent", "sent-all"):
            expected_cc = int(name == "sent-all")
            if f"Headers sent=true to=1 cc={expected_cc} bcc=0" not in log:
                raise ValueError(f"Wrong recipients in the opened message for {name}")
        if name == "forward-sent":
            if "Sample sent=2 drafts=0 status=confirmed" not in log or log.count("bcc=0 attachments=2") != 2:
                raise ValueError("Forward lost attachments or exposed blind recipients")
            if f"to={digest_text('editor@example.com')}" not in log:
                raise ValueError("Forward went to the wrong recipient")
        if name in ("sent", "sent-reply", "sent-all"):
            reply = name != "sent"
            cc = "luca@studio.example.com" if name == "sent-all" else ""
            if f"Sample envelope cc={digest_text(cc)} bcc=0 attachments=0" not in log:
                raise ValueError(f"Unexpected carbon copy in {name}")
            to = "mira@studio.example.com" if reply else "mira@example.com"
            if "Sample sent=1 drafts=0 status=confirmed" not in log or "folder=2" not in log:
                raise ValueError("Sample delivery did not settle in Sent")
            if f"body={digest_text(message)} to={digest_text(to)}" not in log:
                raise ValueError("Sample message or recipient mismatch")
            if reply and (f"Local sent thread={digest_text('Atlas launch photos')}" not in log or "/4/true" not in rows[1]):
                raise ValueError("Reply lost its conversation")
            if not reply and f"ReaderText {digest_text(message)}" not in log:
                raise ValueError("Sent reader did not show the saved body")
        if name in ("inline-map", "inline-forward-map", "inline-brief", "inline-forward-brief"):
            path = "map?floor=2&room=7" if name.endswith("-map") else "brief"
            if "Destination " + digest_text("https://example.org/studio/" + path) not in log:
                raise ValueError(f"{name} opened the wrong destination")
        if name == "inline-quote":
            markup = "<blockquote><div>Check the station map and print brief before Friday.</div></blockquote><div>Thanks.</div>"
            if "markup=" + digest_text(markup) not in log:
                raise ValueError("Quote should contain just the visible text")
        if name == "wrapped-quote":
            text = "Please bring the latest proofs and your notes on the cover to the upstairs studio. We can compare the print colors in daylight."
            markup = f"<blockquote><div>{text}</div></blockquote><div>Thanks.</div>"
            if f"markup={digest_text(markup)}" not in log:
                raise ValueError("The wrapped selection lost text across emphasis changes")
        if name == "quoted":
            markup = "<blockquote><div>Can we start at 10? I have three layouts to walk through.</div></blockquote><div>Ten works.</div>"
            if f"markup={hashlib.sha256(markup.encode()).hexdigest()}" not in log:
                raise ValueError("The reply quote did not preserve the reverse selection")
        if name == "reply":
            digest = hashlib.sha256(b"Looks good").hexdigest()
            if f"body_hash={digest}" not in log:
                raise ValueError("Reply text does not match")
        if name == "split-preview" and "Preview expanded=true height=64" not in log:
            raise ValueError("Missing expanded preview in Studio")
        if name == "pinned-list" and "Layout paired=false" not in log:
            raise ValueError("List layout did not return")
        if name in ("studio", "navigate", "table-pane", "split-layout", "pinned-empty", "pinned-open", "pinned-return") and "Layout paired=true" not in log:
            raise ValueError("Missing reading pane")
        if name == "light" and "light=true" not in log:
            raise ValueError("Theme did not change")
    if (home / "other-session").exists() or list(home.rglob("*.bmc")):
        raise ValueError("The demo touched a session on disk")
    gallery(bundle, proof, [case[0] for case in cases])
    print(f"Verified {len(cases)} offscreen workflows in {proof}")


def gallery(bundle, proof, names):
    build = plistlib.loads((bundle / "Contents/Info.plist").read_bytes())["CFBundleVersion"]
    binary = hashlib.sha256((bundle / "Contents/MacOS/BloodMail").read_bytes()).hexdigest()
    if len(names) != len(set(names)):
        raise ValueError("Repeated workflow name")
    tour = {
        "inbox": "Inbox · J and K move through the list",
        "studio": "Studio · Press 3 to switch splits",
        "table-create": "Create and edit a price table",
        "table-pane": "Compare paper prices in the reading pane",
        "navigate": "Reading pane · Shift-V changes layout",
        "bulk-range-select": "Hold Shift and move down to select conversations",
        "split-manager": "Manage inbox splits from Command-K",
        "advanced-result": "Find a conversation by sender and subject",
        "reply-all": "Reply to everyone with A",
        "image-insert": "Insert an inline image",
        "draft-list": "Return to a saved draft",
        "planned": "Schedule a message and a follow-up",
        "sent": "Review a locally delivered message",
        "light": "Switch themes",
    }
    with (proof.parent / "Blood-Mail.html").open("w", encoding="utf-8") as page:
        page.write(f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Blood Mail · Alpha {build}</title><style>
body{{font:17px/1.5 system-ui;background:#131417;color:#f1f1f4;margin:auto;padding:4vw;max-width:1240px}}
h1{{font-size:clamp(40px,6vw,86px);letter-spacing:-.05em;line-height:1;margin:16px 0}}
b,a{{color:#ff8793}}small{{overflow-wrap:anywhere;color:#adafb7}}
figure{{margin:16px 0}}figcaption{{padding:8px 0}}img{{width:100%;display:block;border-radius:10px}}
section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,475px),1fr));gap:20px}}
section figure:target{{grid-column:1/-1}}summary{{cursor:pointer;font-size:24px;margin:32px 0}}
</style><b>ALPHA {build} · APPLE SILICON</b><h1>Blood Mail</h1>
<p>{len(names)} verified workflows in the native offline demo. All mail is synthetic. Click a screenshot to expand it.</p>
<small>Demo executable SHA-256 · {binary}</small>""")
        for group, labels in enumerate((tour, {n: n.replace("-", " ").capitalize() for n in names if n not in tour})):
            if group:
                page.write("<details><summary>More verified workflows</summary>")
            page.write("<section>")
            for name, caption in labels.items():
                data = base64.b64encode((proof / f"{name}.png").read_bytes()).decode()
                label = html.escape(caption)
                page.write(f'<figure id="{name}"><figcaption>{label}</figcaption><a href="#{name}"><img loading="lazy" alt="{label}" src="data:image/png;base64,{data}"></a></figure>')
            page.write("</section>")
        page.write("</details>")


def digest_text(value):
    return hashlib.sha256(value.encode()).hexdigest()


if __name__ == "__main__":
    verify(*(Path(arg).resolve() for arg in sys.argv[1:]))
