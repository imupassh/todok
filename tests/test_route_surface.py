"""OpenAPI smoke coverage for the Must app API paths owned by both developers."""

import unittest

import main


class RouteSurfaceTests(unittest.TestCase):
    def test_must_routes_are_registered(self):
        paths = main.app.openapi()["paths"]
        required = {
            "/api/v1/auth/kakao": {"post"},
            "/api/v1/auth/refresh": {"post"},
            "/api/v1/auth/logout": {"post"},
            "/api/v1/auth/kakao/unlink": {"post"},
            "/api/v1/policies/{type}": {"get"},
            "/api/v1/users/me/consents": {"post"},
            "/api/v1/nicknames/availability": {"get"},
            "/api/v1/users/me/profile": {"patch"},
            "/api/v1/users/me": {"get", "delete"},
            "/api/v1/users/me/notification-settings": {"get", "patch"},
            "/api/v1/users/me/push-token": {"put", "delete"},
            "/api/v1/meta/filters": {"get"},
            "/api/v1/passages": {"get"},
            "/api/v1/readings/upload-url": {"post"},
            "/api/v1/readings": {"post"},
            "/api/v1/readings/feed": {"get"},
            "/api/v1/passages/{id}/readings": {"get"},
            "/api/v1/readings/{id}/stream-url": {"get"},
            "/api/v1/readings/{id}/reactions": {"put", "delete"},
            "/api/v1/users/me/readings": {"get"},
            "/api/v1/users/me/readings/{id}": {"get", "delete"},
            "/api/v1/users/me/readings/{id}/withdraw": {"post"},
            "/api/v1/letter-requests/examples": {"get"},
            "/api/v1/letter-requests/check": {"post"},
            "/api/v1/letter-requests": {"get", "post"},
            "/api/v1/letter-requests/{request_id}": {"get"},
            "/api/v1/users/me/letter-requests": {"get"},
            "/api/v1/letters/upload-url": {"post"},
            "/api/v1/letters": {"post"},
            "/api/v1/mailbox": {"get"},
            "/api/v1/letters/{letter_id}/open": {"post"},
            "/api/v1/letters/{letter_id}/stream-url": {"get"},
            "/api/v1/letters/{letter_id}/reactions": {"put", "delete"},
            "/api/v1/reaction-types": {"get"},
            "/api/v1/report-reasons": {"get"},
            "/api/v1/reports": {"post"},
            "/api/v1/users/me/sent-letters": {"get"},
            "/api/v1/users/me/sent-letters/{letter_id}": {"delete"},
            "/api/v1/users/me/bookmarks": {"get"},
            "/api/v1/letters/{letter_id}/bookmark": {"put", "delete"},
            "/api/v1/users/me/notifications": {"get"},
            "/api/v1/users/me/notifications/{notification_id}/read": {"post"},
            "/api/v1/users/me/letter-requests/{request_id}/completion-ack": {"post"},
        }
        for path, methods in required.items():
            with self.subTest(path=path):
                self.assertIn(path, paths)
                self.assertTrue(methods.issubset(paths[path]))

    def test_admin_passages_can_capture_app_required_source(self):
        schemas = main.app.openapi()["components"]["schemas"]
        self.assertIn("source", schemas["PassageUpsert"]["properties"])


if __name__ == "__main__":
    unittest.main()
