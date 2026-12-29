"""Translate the desktop client's mail protocol to the bundled Gmail provider."""

import json
import re
import secrets
import subprocess
import tempfile
import time
from email.utils import getaddresses
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from local_store import LocalStore


class Plain(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.parts = []
        self.feed(html)
        self.close()

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("p", "div", "li", "tr"):
            self.parts.append("\n")


def addresses(field):
    return [a for _, a in getaddresses([field]) if a]


def key(mid, account):
    return {"accountId": account, "messageId": mid}


def page(rows, account):
    changes, bodies = [], []
    for row in rows:
        labels = row["labelIds"]
        roles = [
            s.lower()
            for s in labels
            if s in {"INBOX", "SENT", "DRAFT", "SPAM", "TRASH"}
        ]
        fields = {
            "roles": roles,
            "labelIds": labels,
            "categoryIds": [],
            "subject": row["subject"],
            "to": addresses(row["recipient"]),
            "cc": addresses(row["cc"]),
            "bcc": addresses(row.get("bcc", "")),
            "replyTo": addresses(row["replyTo"]),
            "read": not row["unread"],
            "starred": row["starred"],
            "receivedAtMs": int(row["date"]) if row["date"].isdigit() else 0,
            "preview": " ".join(row["body"][:300].split()),
            "hasAttachments": row.get("hasAttachments", False),
        }
        fields["from"] = row["sender"]
        changes.append(
            {
                "kind": "message_patch",
                "key": key(row["id"], account),
                "fields": fields,
                "reference": {"conversationId": row["thread"] or row["id"]},
            }
        )
        bodies.append(
            {
                "key": key(row["id"], account),
                "attachments": [
                    {
                        "attachmentId": f["id"],
                        "filename": f["filename"],
                        "mimeType": f["mimeType"],
                        "size": max(0, f["size"]),
                        "contentId": f.get("contentId") or None,
                    }
                    for f in row.get("attachments", [])
                ],
                "text": row["body"],
                "html": row.get("html", ""),
            }
        )
    return {
        "changes": changes,
        "bodies": bodies,
        "unresolved": [],
        "nextPage": None,
        "catchUpFrom": None,
    }


class Gmail:
    def __init__(self, provider, address, db=":memory:", runtime=None):
        self.store = LocalStore(db, address)
        self.runtime = runtime
        self.files = {}
        self.command = [str(provider), "--account", address]
        self.address = address
        self.account = "gmail-local"
        self.rows = {}
        self.saved = {}
        self.operations = {}

    def call(self, *args, data=None):
        raw = subprocess.check_output(
            self.command + list(args),
            input=json.dumps(data).encode() if data is not None else b"",
            timeout=45,
        )
        return json.loads(raw)

    def resource(self, method, **kw):
        return self.call(
            "resource", data=dict(method=method, accountId=self.address, **kw)
        )

    def messages(self, ids):
        rows = [self.call("get", mid) for mid in ids]
        self.rows.update({r["id"]: r for r in rows})
        return rows

    def recent(self):
        # List IDs first. Reuse bodies on a poll only while Gmail's history ID is unchanged.
        history = self.resource("profile").get("historyId")
        if history and history == getattr(self, "history", None):
            return self.snapshot
        messages = {}
        for q, n in [
            ("in:inbox", 50),
            ("in:sent", 6),
            ("is:starred", 4),
            ("in:drafts", 6),
        ]:
            for item in self.call("search-page", data={"query": q, "pageSize": n})[
                "messages"
            ]:
                messages[item["id"]] = item
        self.rows = messages
        rows = list(messages.values())
        self.snapshot = page(rows, self.account)
        self.history = history
        return self.snapshot

    def search(self, req):
        parts = []
        pred = req["predicate"]
        for p in pred.get("predicates", [pred]):
            kind = p["kind"]
            if kind == "mailbox" and p["mailbox"] != "all":
                parts.append("in:" + p["mailbox"])
            if kind == "text":
                parts.append('"' + p["value"].replace('"', " ") + '"')
            if kind in ("read", "starred", "has_attachment"):
                parts.append(
                    ("" if p["value"] else "-")
                    + ("has:attachment" if kind == "has_attachment" else "is:" + kind)
                )
        result = self.resource(
            "list", query=" ".join(parts), pageSize=50, pageToken=req.get("page") or ""
        )
        return {
            "matches": [key(m["id"], self.account) for m in result.get("messages", [])],
            "nextPage": result.get("nextPageToken"),
            "semantics": "candidates_require_local_filter",
        }

    def download(self, mid, aid):
        with tempfile.TemporaryDirectory(dir=self.runtime) as folder:
            path = Path(folder) / "part"
            subprocess.run(
                [*self.command, "download", mid, aid, str(path)], timeout=60, check=True
            )
            return path.read_bytes()

    def stage_file(self, files, added, name, mime, data):
        # Keep filenames compatible with the provider's safe draft replacement checks.
        if (
            not added
            or added in files
            or len(files) >= 10
            or sum(v["size"] for v in files.values()) + len(data) > 15 * 1024 * 1024
            or not re.fullmatch(r"[a-zA-Z0-9_ .-]+", name)
            or len(name) > 120
            or name.strip(" .-") != name
        ):
            raise ValueError("Unsupported attachment size or filename")
        path = Path(tempfile.mkdtemp(dir=self.runtime)) / name
        path.write_bytes(data)
        files[added] = {
            "id": added,
            "filename": name,
            "mimeType": mime,
            "size": len(data),
            "disposition": "attachment",
            "path": str(path),
        }

    def copy_files(self, row):
        files = {}
        for part in row["attachments"]:
            if part.get("contentId") or part["size"] > 15 * 1024 * 1024:
                raise ValueError("Unsupported inline or large attachment")
            data = self.download(row["id"], part["id"])
            if len(data) != part["size"]:
                raise ValueError("Incomplete attachment")
            self.stage_file(
                files, secrets.token_hex(16), part["filename"], part["mimeType"], data
            )
        if not files:
            raise ValueError("No attachments found")
        return files

    def attachments(self, verb, did, remove, query, data):
        form = self.saved[did]
        files = self.files.get(did, {}).copy()
        added = None
        if verb == "POST":
            name = query["filename"][0]
            added = query["id"][0]
            if (
                not isinstance(data, bytes)
                or len(data) != int(query["size"][0])
                or query["disposition"] != ["attachment"]
            ):
                raise ValueError("Unsupported attachment")
            self.stage_file(files, added, name, query["mimeType"][0], data)
        elif verb == "DELETE":
            del files[remove]
        elif verb != "GET":
            raise ValueError("Unsupported attachment request")
        if verb != "GET":
            paths = [item["path"] for item in files.values()]
            update = {**form, "draftId": did, "attachments": paths}
            receipt = self.call("draft", data=update)
            if receipt["id"] != did:
                raise ValueError("Draft ID changed")
            form = {
                **form,
                "attachments": paths,
                "draftOriginalFiles": paths,
                "draftRevision": receipt["draftRevision"],
            }
            self.saved[did] = form
            self.files[did] = files
            self.history = None
        return {
            "messageId": form["draftRevision"],
            "attachmentId": added,
            "attachments": [
                {k: v for k, v in f.items() if k != "path"} for f in files.values()
            ],
        }

    def draft(self, req):
        c = req["content"]
        source = c.get("replyToEmail", {}).get("forwardedMessageId")
        files = {}
        sender = addresses(c.get("from", ""))
        if c.get("from") and len(sender) != 1:
            raise ValueError("Invalid sender")
        html = c["messageHtml"]
        form = {
            "recipient": c["to"],
            "cc": c["cc"],
            "bcc": c["bcc"],
            "subject": c["subject"],
            "body": "".join(Plain(html).parts),
            "htmlBody": html,
            "fromAddress": sender[0] if sender else "",
        }
        if source:
            files = self.copy_files(self.rows[source])
            form["attachments"] = [f["path"] for f in files.values()]
        elif "replyToEmail" in c:
            reply = self.call("reply-info", c["replyToEmail"]["messageId"])
            for field in ("threadId", "inReplyTo", "references"):
                form[field] = reply[field]
        if "draftId" in req:
            files = self.files.get(req["draftId"], {})
            if (
                list(files) != req.get("expectedAttachmentIds", [])
                or not req["expectedRevision"]
            ):
                raise ValueError("Draft attachments changed")
            paths = [f["path"] for f in files.values()]
            form.update(
                attachments=paths,
                draftOriginalFiles=paths,
                draftRevision=req["expectedRevision"],
            )
            form["draftId"] = req["draftId"]
            previous = self.saved.get(req["draftId"], {})
            for field in ("threadId", "inReplyTo", "references"):
                if field in previous:
                    form.setdefault(field, previous[field])
        receipt = self.call("draft", data=form.copy())
        did, rev = receipt["id"], receipt["draftRevision"]
        form.pop("draftId", None)
        self.files[did] = files
        form["draftOriginalFiles"] = form.get("attachments", [])
        form["draftRevision"] = rev
        self.saved[did] = form
        self.history = None
        return {"draftId": did, "revision": rev, "messageId": rev}

    def operation(self, verb, oid, req):
        if oid in self.operations:
            record = self.operations[oid]
            if record["status"] != "accepted":
                return record
            if verb == "DELETE":
                record = {"status": "cancelled"}
            elif verb == "POST" and time.time() * 1000 >= record["due"]:
                # Never retry a delivery with an ambiguous outcome.
                self.operations[oid] = {"status": "uncertain"}
                form = record["form"].copy()
                self.call("draft-send", record["id"], data=form)
                self.saved.pop(record["id"], None)
                self.history = None
                record = {"status": "confirmed"}
            self.operations[oid] = record
            return {"status": record["status"]}
        if verb != "PUT":
            return {"status": "uncertain"}
        intent = req["operation"]["intent"]
        if intent["kind"] == "send":
            did = intent["providerDraftId"]
            form = self.saved.get(did)
            if (
                not form
                or form["subject"] != intent["subject"]
                or form["htmlBody"] != intent["html"]
            ):
                return {"status": "rejected"}
            for field, src in [("recipient", "to"), ("cc", "cc"), ("bcc", "bcc")]:
                if [s.strip() for s in form[field].split(",") if s.strip()] != intent[
                    src
                ]:
                    return {"status": "rejected"}
            self.operations[oid] = {
                "status": "accepted",
                "due": intent["sendAtMs"],
                "id": did,
                "form": form,
            }
            return {"status": "accepted", "receiptId": oid}
        if intent["kind"] != "metadata":
            raise ValueError("Unknown operation")
        change = intent["change"]
        commands = {
            "archive": "archive",
            "unarchive": "unarchive",
            "trash": "trash",
            "restore_from_trash": "restore",
            "set_read": "read" if change.get("read") else "unread",
            "set_starred": "star" if change.get("starred") else "unstar",
            "set_spam": "spam" if change.get("spam") else "unspam",
        }
        self.history = None
        if change["kind"] == "snooze":
            threads = {self.rows[t["messageId"]]["thread"] for t in intent["targets"]}
            self.store.snooze(threads, change["untilMs"] / 1000)
        for target in intent["targets"]:
            if change["kind"] == "snooze":
                continue
            mid = target["messageId"]
            if change["kind"] == "set_membership":
                self.call(
                    "label", mid, "add" if change["present"] else "remove", change["id"]
                )
            elif change["kind"] == "discard_draft":
                self.resource("deleteDraft", id=mid)
            else:
                self.call(commands[change["kind"]], mid)
        self.operations[oid] = {
            "status": "confirmed",
            "targets": [{"outcome": "applied"} for _ in intent["targets"]],
        }
        return self.operations[oid]

    def handle(self, verb, url, data):
        path = urlsplit(url).path
        query = parse_qs(urlsplit(url).query)
        if path == "/api/user/snoozed-threads":
            return self.store.wake(verb, data)
        if path == "/api/user/snippets":
            return self.store.snippets(verb, data)
        if path.startswith("/api/user/drafts/"):
            parts = path.split("/")
            if len(parts) in (6, 7) and parts[5] == "attachments":
                return self.attachments(
                    verb,
                    unquote(parts[4]),
                    unquote(parts[6]) if len(parts) == 7 else "",
                    query,
                    data,
                )
        if (
            verb == "GET"
            and path == f"/api/mail/v1/accounts/{self.account}/attachment-content"
        ):
            return self.download(query["messageId"][0], query["attachmentId"][0])
        if verb == "GET":
            if path == "/api/user/drafts":
                mid = parse_qs(urlsplit(url).query)["messageId"][0]
                row = self.rows[mid]
                if not row.get("draftId") or (
                    row.get("draftUnsafe") and not row.get("draftRichCandidate")
                ):
                    raise ValueError("Draft contains unsupported content")
                did = row["draftId"]
                files = self.copy_files(row) if row.get("draftNeedsFiles") else {}
                paths = [f["path"] for f in files.values()]
                self.files[did] = files
                self.saved[did] = {
                    "recipient": row["recipient"],
                    "cc": row["cc"],
                    "bcc": row.get("bcc", ""),
                    "subject": row["subject"],
                    "body": row["body"],
                    "htmlBody": row.get("html", ""),
                    "fromAddress": row.get("fromAddress", ""),
                    "draftRevision": mid,
                    "attachments": paths,
                    "draftOriginalFiles": paths,
                }
                if row.get("inReplyTo"):
                    self.saved[did].update(
                        threadId=row["thread"],
                        inReplyTo=row["inReplyTo"],
                        references=row["references"],
                    )
                return {
                    "attachments": self.attachments("GET", did, "", {}, None)[
                        "attachments"
                    ],
                    "draftId": row["draftId"],
                    "revision": mid,
                    "html": row.get("html", ""),
                    "from": row.get("fromAddress", ""),
                    "text": row["body"],
                    "subject": row["subject"],
                    "to": row["recipient"],
                    "cc": row["cc"],
                    "bcc": row.get("bcc", ""),
                }
            if path == "/api/mail/settings":
                return {"splits": [], "defaultSplitId": None}
            if path == "/api/labels":
                return {
                    "labels": [
                        {"id": l["id"], "name": l["name"], "type": "user"}
                        for l in self.resource("labels").get("labels", [])
                        if l.get("type") == "user"
                    ]
                }
            if path == "/api/user/send-as":
                senders = self.resource("sendAs").get("sendAs", [])
                return {
                    "addresses": [
                        {
                            "email": a["sendAsEmail"],
                            "name": a.get("displayName"),
                            "signature": a.get("signature"),
                            "isDefault": a.get("isDefault", False),
                        }
                        for a in senders
                        if a.get("isPrimary")
                        or a.get("verificationStatus") == "accepted"
                    ]
                    or [{"email": self.address, "isDefault": True}],
                    "sentMessageOpenTrackingEnabled": False,
                }
            if path == "/api/user/signature":
                return {}
            if path == "/api/user/contacts":
                return {"contacts": []}
            if path.endswith("/capabilities"):
                return {"strategy": "account"}
        if path == "/api/user/drafts" and verb == "POST":
            return self.draft(data)
        prefix = f"/api/mail/v1/accounts/{self.account}/"
        if not path.startswith(prefix):
            raise KeyError(path)
        route = path[len(prefix) :]
        if route.startswith("operations/"):
            return self.operation(verb, route.split("/")[-1], data)
        if verb != "POST":
            raise KeyError(route)
        if route == "scopes":
            return {
                "scopes": [{"id": "primary", "kind": "account", "folderId": None}],
                "nextPage": None,
            }
        if route == "bootstrap":
            return {"bootstrapId": self.account, "enumerationToken": "first"}
        if route == "enumeration":
            return self.recent()
        common = {"protocolVersion": 1, "requestId": data["requestId"]}
        if route == "hydration":
            return common | page(
                self.messages([k["messageId"] for k in data["keys"]]), self.account
            )
        if route == "search":
            return common | self.search(data)
        raise KeyError(route)
