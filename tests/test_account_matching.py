import unittest

from src.utils import (
    build_retrieval_query,
    load_exact_service_bulletins,
    load_account_profiles,
    normalize_incoming_email_payload,
    validate_email,
    _normalize_sender_value,
)


class AccountMatchingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.accounts = load_account_profiles()

    def test_normalize_sender_value_extracts_email_from_display_name(self):
        self.assertEqual(
            _normalize_sender_value("Yeon-Jeong Dullin <yeon.dullin@hotmail.com>"),
            "yeon.dullin@hotmail.com",
        )

    def test_validate_email_matches_account_by_raw_email(self):
        result = validate_email(
            {
                "sender": "yeon.dullin@hotmail.com",
                "subject": "Test",
                "body": "This is a valid English email body for testing.",
            },
            self.accounts,
        )

        self.assertTrue(result["valid"])
        self.assertIsNotNone(result["account"])
        self.assertEqual(result["account"]["id"], "ACCOUNT 001")

    def test_validate_email_matches_account_by_display_name_header(self):
        result = validate_email(
            {
                "sender": "Yeon-Jeong Dullin <yeon.dullin@hotmail.com>",
                "subject": "Test",
                "body": "This is a valid English email body for testing.",
            },
            self.accounts,
        )

        self.assertTrue(result["valid"])
        self.assertIsNotNone(result["account"])
        self.assertEqual(result["account"]["id"], "ACCOUNT 001")

    def test_validate_email_matches_account_by_plain_display_name(self):
        result = validate_email(
            {
                "sender": "Yeon-Jeong Dullin",
                "subject": "Test",
                "body": "This is a valid English email body for testing.",
            },
            self.accounts,
        )

        self.assertTrue(result["valid"])
        self.assertIsNotNone(result["account"])
        self.assertEqual(result["account"]["id"], "ACCOUNT 001")

    def test_normalize_incoming_email_payload_supports_gmail_fields(self):
        payload = normalize_incoming_email_payload(
            {
                "From": "Yeon-Jeong Dullin <yeon.dullin@hotmail.com>",
                "Subject": "Fault code E204 on my AutoVolt A5",
                "snippet": "Hi, my AutoVolt A5 has been showing fault code E204.",
                "message": {"id": "19e44a0133f26aab", "threadId": "19e44a0133f26aab"},
            }
        )

        self.assertEqual(payload["sender"], "Yeon-Jeong Dullin <yeon.dullin@hotmail.com>")
        self.assertEqual(payload["subject"], "Fault code E204 on my AutoVolt A5")
        self.assertEqual(payload["body"], "Hi, my AutoVolt A5 has been showing fault code E204.")
        self.assertEqual(payload["message_id"], "19e44a0133f26aab")
        self.assertEqual(payload["thread_id"], "19e44a0133f26aab")

    def test_build_retrieval_query_includes_fault_code_and_account_context(self):
        account = self.accounts["yeon.dullin@hotmail.com"]
        query = build_retrieval_query(
            {
                "sender": "yeon.dullin@hotmail.com",
                "subject": "Fault code E204 on my AutoVolt A5",
                "body": "My AutoVolt A5 has been showing fault code E204 on the dashboard.",
            },
            account,
            "service",
        )

        self.assertIn("Fault code E204 on my AutoVolt A5", query)
        self.assertIn("My AutoVolt A5 has been showing fault code E204 on the dashboard.", query)
        self.assertIn("Fault code E204", query)
        self.assertIn("ACCOUNT 001", query)
        self.assertIn("Vehicle: AutoVolt A5", query)

    def test_load_exact_service_bulletins_returns_e204_match(self):
        matches = load_exact_service_bulletins(["E204"])

        self.assertTrue(matches)
        self.assertEqual(matches[0]["source"], "service_bulletins.txt")
        self.assertEqual(matches[0]["similarity_score"], 1.0)
        self.assertIn("Fault Code E204", matches[0]["text"])


if __name__ == "__main__":
    unittest.main()
