"""Regression checks for the developer 1/2 worker handoff boundaries."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from app.services import job_worker, notifications


class _NoTokenQuery:
    def filter(self, *_args, **_kwargs):
        return self

    def all(self):
        return []


class _FakeSession:
    def __init__(self, settings):
        self.settings = settings
        self.query_count = 0
        self.added = []

    def get(self, _model, _user_id):
        return self.settings

    def query(self, _model):
        self.query_count += 1
        return _NoTokenQuery()

    def add(self, item):
        self.added.append(item)

    def flush(self):
        for item in self.added:
            if getattr(item, "public_id", None) is None:
                item.public_id = uuid4()


class SharedWorkerIntegrationTests(unittest.TestCase):
    def test_fcm_category_uses_matching_preference(self):
        cases = (
            ("LETTER_REACTED", True, False, True, 0),
            ("REQUEST_PUBLISHED", False, True, True, 0),
            ("MAILBOX_FULL_WARNING", False, True, True, 0),
            ("SANCTION", True, True, False, 0),
            ("LETTER_REACTED", True, True, True, 1),
        )
        for push_type, letter, reaction, notice, expected_queries in cases:
            with self.subTest(push_type=push_type, letter=letter, reaction=reaction, notice=notice):
                db = _FakeSession(SimpleNamespace(
                    letter_enabled=letter,
                    reaction_enabled=reaction,
                    notice_enabled=notice,
                ))
                job_worker._deliver_push(db, {"userId": 7, "type": push_type})
                self.assertEqual(db.query_count, expected_queries)

    def test_s3_worker_accepts_both_shared_payload_spellings(self):
        for field in ("audio_key", "key"):
            with self.subTest(field=field):
                key = "todok/letters/7/01234567-89ab-cdef-0123-456789abcdef"
                job = SimpleNamespace(job_type="S3_DELETE", payload={field: key})
                with patch.object(job_worker.storage, "delete_audio") as delete_audio:
                    job_worker._process(None, job)
                delete_audio.assert_called_once_with(key)

    def test_events_are_persisted_and_enqueued_in_same_transaction(self):
        db = _FakeSession(None)
        with patch.object(notifications, "enqueue_fcm") as enqueue_fcm:
            item = notifications.enqueue_push(
                db, 7, "REPLY_ARRIVED", {"letterId": "public-letter-id"}
            )

        self.assertEqual(len(db.added), 1)
        self.assertIs(item, db.added[0])
        self.assertEqual(item.target_id, "public-letter-id")
        enqueue_fcm.assert_called_once()
        payload = enqueue_fcm.call_args.args[1]
        self.assertEqual(payload["userId"], 7)
        self.assertEqual(payload["type"], "REPLY_ARRIVED")
        self.assertEqual(payload["targetId"], "public-letter-id")
        self.assertIn("notificationId", payload)

    def test_mailbox_full_warning_is_push_only(self):
        db = _FakeSession(None)
        with patch.object(notifications, "enqueue_fcm") as enqueue_fcm:
            item = notifications.enqueue_push(db, 7, "MAILBOX_FULL_WARNING", {"unread": 5})

        self.assertIsNone(item)
        self.assertEqual(db.added, [])
        enqueue_fcm.assert_called_once()


if __name__ == "__main__":
    unittest.main()
