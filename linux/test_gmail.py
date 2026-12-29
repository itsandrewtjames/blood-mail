import unittest
from unittest.mock import Mock

from gmail import Gmail
from launcher import parse_link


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
        self.gmail = Gmail("unused", "test@example.org")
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
            ["draft-get", "draft-send"],
        )
        self.assertNotIn("draftRevision", self.gmail.call.call_args.kwargs["data"])

    def test_changed_draft(self):
        self.gmail.call.return_value = {"id": "v2"}
        with self.assertRaises(ValueError):
            self.gmail.draft(
                {"content": self.content, "draftId": "a", "expectedRevision": "v1"}
            )
        self.gmail.call.assert_called_once_with("draft-get", "a")

    def test_reject_extra_recipient(self):
        self.intent["bcc"] = ["unknown@example.org"]
        self.assertEqual(self.queue(), "rejected")
        self.gmail.call.assert_not_called()
