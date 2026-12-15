from datetime import date
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import UUID

import httpx
from app.main import app
from fastapi.testclient import TestClient

ISSUER = "https://identity.example/realms/reports"
AUTH_REQUEST = httpx.Request("GET", "http://auth.test/auth/me")
DAY = date(2025, 2, 24)
VERSION = UUID(int=1)
SESSIONS = {"a" * 64: "account-a", "b" * 64: "account-b"}


class ReportAccessTests(TestCase):
    def setUp(self):
        self.bindings = {(ISSUER, "account-a"): (7,), (ISSUER, "account-b"): (19,)}
        self.auth = Mock()
        self.auth.get.side_effect = self.session_info
        self.clickhouse = Mock()
        self.clickhouse.query.return_value = SimpleNamespace(result_rows=[])
        self.enterContext(
            patch.object(
                app,
                "state",
                SimpleNamespace(
                    auth_client=self.auth,
                    crm_dsn="crm-test",
                    issuer=ISSUER,
                    clickhouse=self.clickhouse,
                ),
            )
        )
        connect = self.enterContext(patch("app.access.psycopg.connect"))
        self.crm = connect.return_value.__enter__.return_value
        self.crm.execute.side_effect = self.find_customer
        self.render_pdf = self.enterContext(
            patch("app.main.render_pdf", return_value=b"%PDF-1.4")
        )
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def session_info(self, path, *, headers):
        self.assertEqual(path, "/auth/me")
        session_id = headers["Cookie"].removeprefix("bionicpro_session=")
        subject = SESSIONS.get(session_id)
        if subject is None:
            return httpx.Response(401, request=AUTH_REQUEST)
        return httpx.Response(
            200,
            json={"sub": subject, "preferred_username": "pilot"},
            request=AUTH_REQUEST,
        )

    def find_customer(self, sql, identity):
        self.assertIn("AND active", sql)
        return SimpleNamespace(fetchone=lambda: self.bindings.get(identity))

    def request_report(self, session_id=None, *, extra_params=None, headers=None):
        headers = dict(headers or {})
        if session_id is not None:
            headers["Cookie"] = f"bionicpro_session={session_id}"
        return self.client.get(
            "/reports",
            params={"from": "2025-02-24", "to": "2025-02-25", **(extra_params or {})},
            headers=headers,
        )

    def prepared_day(self, *, with_signals=True):
        rows = [(DAY, "arm", "Triceps", 1, 4957, 400.0, 3.95)] if with_signals else []
        self.clickhouse.query.side_effect = [
            SimpleNamespace(result_rows=[(DAY, VERSION)]),
            SimpleNamespace(result_rows=rows),
        ]

    def assert_report_denied(self, response, status):
        self.assertEqual(response.status_code, status)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.clickhouse.query.assert_not_called()
        self.render_pdf.assert_not_called()

    def test_missing_or_malformed_session_is_unauthorized(self):
        for session_id in (None, "invalid"):
            with self.subTest(session_id=session_id):
                self.assert_report_denied(self.request_report(session_id), 401)
        self.auth.get.assert_not_called()
        self.crm.execute.assert_not_called()

    def test_unknown_session_is_unauthorized(self):
        self.assert_report_denied(self.request_report("e" * 64), 401)
        self.crm.execute.assert_not_called()

    def test_session_without_subject_is_unauthorized(self):
        self.auth.get.side_effect = None
        self.auth.get.return_value = httpx.Response(
            200, json={"preferred_username": "pilot"}, request=AUTH_REQUEST
        )
        self.assert_report_denied(self.request_report("a" * 64), 401)
        self.crm.execute.assert_not_called()

    def test_account_with_binding_in_another_realm_is_forbidden(self):
        self.bindings = {("https://identity.example/realms/other", "account-a"): (7,)}
        self.assert_report_denied(self.request_report("a" * 64), 403)

    def test_auth_failure_does_not_read_customer_data(self):
        self.auth.get.side_effect = httpx.ConnectError("auth unavailable")
        with self.assertLogs("app.main", level="WARNING"):
            self.assert_report_denied(self.request_report("a" * 64), 503)
        self.crm.execute.assert_not_called()

    def test_query_cannot_select_another_customer(self):
        self.assert_report_denied(
            self.request_report("a" * 64, extra_params={"customer_id": "19"}), 400
        )

    def test_each_session_reads_only_its_bound_customer(self):
        for token, subject, customer_id in (
            ("a" * 64, "account-a", 7),
            ("b" * 64, "account-b", 19),
        ):
            with self.subTest(subject=subject):
                self.prepared_day()
                response = self.request_report(token, headers={"X-Customer-ID": "999"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["Content-Type"], "application/pdf")
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertEqual(self.crm.execute.call_args.args[1], (ISSUER, subject))
                (sql,) = self.clickhouse.query.call_args.args
                self.assertIn("WHERE customer_id = {customer_id:UInt32}", sql)
                self.assertEqual(
                    self.clickhouse.query.call_args.kwargs["parameters"]["customer_id"],
                    customer_id,
                )

    def test_revoked_binding_is_checked_again_for_the_same_session(self):
        self.prepared_day()
        self.assertEqual(self.request_report("a" * 64).status_code, 200)

        del self.bindings[ISSUER, "account-a"]
        self.clickhouse.query.reset_mock()
        self.render_pdf.reset_mock()
        self.assert_report_denied(self.request_report("a" * 64), 403)

    def test_published_period_without_signals_returns_no_content(self):
        for path in ("/reports", "/reports?from=2025-02-24&to=2025-02-25"):
            with self.subTest(path=path):
                self.prepared_day(with_signals=False)
                response = self.client.get(
                    path, headers={"Cookie": "bionicpro_session=" + "a" * 64}
                )
                self.assertEqual(response.status_code, 204)
                self.assertEqual(response.content, b"")
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertNotIn("Content-Type", response.headers)
                self.assertNotIn("Content-Disposition", response.headers)
        self.render_pdf.assert_not_called()

    def test_partially_published_period_returns_conflict(self):
        self.clickhouse.query.return_value = SimpleNamespace(
            result_rows=[(DAY, VERSION)]
        )
        response = self.request_report("a" * 64, extra_params={"to": "2025-02-26"})
        self.assertEqual(response.status_code, 409)
        self.clickhouse.query.assert_called_once()
        self.render_pdf.assert_not_called()
