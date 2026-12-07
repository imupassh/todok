"""Notification retention must prune only records older than 90 days."""

import unittest
from datetime import datetime, timedelta, timezone

from app.tasks.notification_retention import purge_expired_notifications


class _Result:
    rowcount = 3

    def scalar_one(self):
        return True


class _FakeDb:
    def __init__(self):
        self.statements = []
        self.commits = 0

    def execute(self, statement):
        self.statements.append(statement)
        return _Result()

    def commit(self):
        self.commits += 1


class NotificationRetentionTests(unittest.TestCase):
    def test_deletes_only_before_ninety_day_cutoff(self):
        db = _FakeDb()
        before = datetime.now(timezone.utc)
        deleted = purge_expired_notifications(db)
        after = datetime.now(timezone.utc)

        self.assertEqual(deleted, 3)
        self.assertEqual(db.commits, 1)
        self.assertEqual(len(db.statements), 2)
        bound_values = db.statements[1].compile().params
        cutoff = next(value for value in bound_values.values() if isinstance(value, datetime))
        self.assertGreaterEqual(cutoff, before - timedelta(days=90))
        self.assertLessEqual(cutoff, after - timedelta(days=90))


if __name__ == "__main__":
    unittest.main()
