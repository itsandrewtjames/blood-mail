import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gmail import Gmail
from launcher import parse_link
from local_store import LocalStore


class DesktopTests(unittest.TestCase):
    def test_link(self):
        self.assertEqual(
            parse_link(
                "mailto:a+b@example.org?subject=a%20b&body=x%0D%0Ay&attach=/ignore"
            ),
            {"to": "a+b@example.org", "subject": "a b", "body": "x\ny"},
        )

    def test_header_injection(self):
        with self.assertRaises(ValueError):
            parse_link("mailto:test@example.org?subject=Hi%0Abcc:other@example.org")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.gmail = Gmail("unused", "test@example.org", runtime=temp.name)
        self.addCleanup(self.gmail.store.db.close)
        self.gmail.call = Mock(return_value={"id": "a", "draftRevision": "v1"})
        self.content = {
            "to": "recipient@example.org",
            "cc": "",
            "bcc": "",
            "subject": "Test",
            "messageHtml": "Hi",
        }
        self.gmail.draft({"content": self.content})
        self.gmail.call.reset_mock()
        self.gmail.call.return_value = {"id": "v1"}
        self.intent = {
            "kind": "send",
            "providerDraftId": "a",
            "subject": "Test",
            "html": "Hi",
            "to": [self.content["to"]],
            "cc": [],
            "bcc": [],
            "sendAtMs": 0,
        }

    def queue(self):
        return self.gmail.operation(
            "PUT", "op", {"operation": {"intent": self.intent}}
        )["status"]

    def test_cancel(self):
        self.assertEqual(self.queue(), "accepted")
        self.gmail.operation("DELETE", "op", {})
        self.assertEqual(self.gmail.operation("POST", "op", {})["status"], "cancelled")
        self.gmail.call.assert_not_called()

    def test_send_once(self):
        self.assertEqual(self.queue(), "accepted")
        self.gmail.call.assert_not_called()
        for _ in range(2):
            self.assertEqual(
                self.gmail.operation("POST", "op", {})["status"], "confirmed"
            )
        self.assertEqual(
            [c.args[0] for c in self.gmail.call.call_args_list],
            ["draft-send"],
        )
        self.assertEqual(
            self.gmail.call.call_args.kwargs["data"]["draftRevision"], "v1"
        )

    def test_update_passes_revision(self):
        self.gmail.call.return_value = {"id": "a", "draftRevision": "v2"}
        self.gmail.draft(
            {"content": self.content, "draftId": "a", "expectedRevision": "v1"}
        )
        self.assertEqual(
            self.gmail.call.call_args.kwargs["data"]["draftRevision"], "v1"
        )

    def test_attachment(self):
        endpoint = "/api/user/drafts/a/attachments"
        self.gmail.call.return_value = {"id": "a", "draftRevision": "v2"}
        args = "?id=file&mimeType=text/plain&size=2&disposition=attachment&filename="
        with self.assertRaises(ValueError):
            self.gmail.handle("POST", endpoint + args + "..%2Ffile", b"hi")
        receipt = self.gmail.handle("POST", endpoint + args + "hello.txt", b"hi")
        self.assertEqual(receipt["messageId"], "v2")
        self.assertNotIn("path", receipt["attachments"][0])
        paths = self.gmail.call.call_args.kwargs["data"]["attachments"]
        self.assertEqual(Path(paths[0]).read_bytes(), b"hi")
        removed = self.gmail.handle("DELETE", endpoint + "/file", {})
        self.assertEqual(removed["attachments"], [])
        self.assertEqual(
            self.gmail.call.call_args.kwargs["data"]["draftOriginalFiles"], paths
        )

    def test_persistent_snooze_and_snippets(self):
        db = Path(self.gmail.runtime) / "test.sqlite"
        with patch("local_store.time.time", return_value=100):
            store = LocalStore(db, "one")
            store.snooze(["t"], 200)
            item = {"shortcut": "abc", "content": "Hello"}
            store.snippets("POST", item)
            store.db.close()
            other = LocalStore(db, "two")
            self.assertFalse(other.reminders())
            self.assertEqual(other.snippets("GET", {})["snippets"], [])
            other.db.close()
            same = LocalStore(db, "one")
            self.assertEqual(same.reminders(), {"t": 200})
            self.assertEqual(same.snippets("GET", {})["snippets"], [item])
        with patch("local_store.time.time", return_value=201):
            self.assertFalse(same.reminders())
        same.db.close()

    def test_reject_extra_recipient(self):
        self.intent["bcc"] = ["unknown@example.org"]
        self.assertEqual(self.queue(), "rejected")
        self.gmail.call.assert_not_called()
