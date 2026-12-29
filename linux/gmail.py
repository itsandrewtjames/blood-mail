"""Translate the desktop client's mail protocol to the existing Gmail provider."""

import json
import subprocess
import time
from email.utils import getaddresses
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit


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


def key(mid):
    return {"accountId": "gmail", "messageId": mid}


def page(rows):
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
                "key": key(row["id"]),
                "fields": fields,
                "reference": {"conversationId": row["thread"] or row["id"]},
            }
        )
        bodies.append(
            {"key": key(row["id"]), "text": row["body"], "html": row.get("html", "")}
        )
    return {
        "changes": changes,
        "bodies": bodies,
        "unresolved": [],
        "nextPage": None,
        "catchUpFrom": None,
    }


class Gmail:
    def __init__(self, provider, address):
        self.command = [str(provider), "--account", address]
        self.address = address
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
        self.snapshot = page(rows)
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
            "matches": [key(m["id"]) for m in result.get("messages", [])],
            "nextPage": result.get("nextPageToken"),
            "semantics": "candidates_require_local_filter",
        }

    def check_revision(self, did, revision):
        # The helper only accepts draftRevision alongside attachment snapshots.
        # For text drafts check the Gmail message ID before replacing or sending.
        if not revision or self.call("draft-get", did)["id"] != revision:
            raise ValueError("Draft changed in Gmail")

    def draft(self, req):
        c = req["content"]
        if req.get("expectedAttachmentIds") or "forwardedMessageId" in c.get(
            "replyToEmail", {}
        ):
            raise ValueError("Unsupported attachment or forward")
        html = c["messageHtml"]
        form = {
            "recipient": c["to"],
            "cc": c["cc"],
            "bcc": c["bcc"],
            "subject": c["subject"],
            "body": "".join(Plain(html).parts),
            "htmlBody": html,
            "fromAddress": c.get("from", ""),
        }
        if "replyToEmail" in c:
            reply = self.call("reply-info", c["replyToEmail"]["messageId"])
            for field in ("threadId", "inReplyTo", "references"):
                form[field] = reply[field]
        if "draftId" in req:
            self.check_revision(req["draftId"], req["expectedRevision"])
            form["draftId"] = req["draftId"]
        receipt = self.call("draft", data=form)
        did, rev = receipt["id"], receipt["draftRevision"]
        form.pop("draftId", None)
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
                self.check_revision(record["id"], form.pop("draftRevision"))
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
        for target in intent["targets"]:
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
        if verb == "GET":
            if path == "/api/user/drafts":
                mid = parse_qs(urlsplit(url).query)["messageId"][0]
                row = self.rows[mid]
                if (
                    not row.get("draftId")
                    or row.get("draftUnsafe")
                    or row.get("draftNeedsFiles")
                ):
                    raise ValueError("Draft contains unsupported content")
                return {
                    "draftId": row["draftId"],
                    "revision": mid,
                    "text": row["body"],
                    "subject": row["subject"],
                    "to": row["recipient"],
                    "cc": row["cc"],
                    "bcc": row.get("bcc", ""),
                }
            if path == "/api/user/email-accounts":
                return {
                    "emailAccounts": [
                        {
                            "id": "gmail",
                            "email": self.address,
                            "isPrimary": True,
                            "account": {"provider": "google"},
                        }
                    ]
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
                return {
                    "addresses": [{"email": self.address, "isDefault": True}],
                    "sentMessageOpenTrackingEnabled": False,
                }
            if path == "/api/user/snoozed-threads":
                return {"threads": []}
            if path == "/api/user/snippets":
                return {"snippets": []}
            if path == "/api/user/signature":
                return {}
            if path == "/api/user/contacts":
                return {"contacts": []}
            if path.endswith("/capabilities"):
                return {"strategy": "account"}
        if path == "/api/user/drafts" and verb == "POST":
            return self.draft(data)
        prefix = "/api/mail/v1/accounts/gmail/"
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
            return {"bootstrapId": "gmail", "enumerationToken": "first"}
        if route == "enumeration":
            return self.recent()
        common = {"protocolVersion": 1, "requestId": data["requestId"]}
        if route == "hydration":
            return common | page(self.messages([k["messageId"] for k in data["keys"]]))
        if route == "search":
            return common | self.search(data)
        raise KeyError(route)
