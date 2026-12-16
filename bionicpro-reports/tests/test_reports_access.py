from datetime import date
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from app.main import app
from botocore.exceptions import ClientError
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
        self.redis = MagicMock()
        self.catalog_cache = {}
        self.redis.get.side_effect = self.catalog_cache.get
        self.redis.set.side_effect = self.cache_catalog
        transaction = self.redis.pipeline.return_value.__enter__.return_value
        self.publication_state = transaction.get.return_value.scard.return_value.execute
        self.publication_state.return_value = (None, 0)
        self.s3 = Mock()
        self.objects = {}
        self.s3.head_object.side_effect = self.find_object
        self.s3.put_object.side_effect = self.save_object
        self.s3.generate_presigned_url.return_value = "http://minio:9000/private.pdf"
        self.enterContext(
            patch.object(
                app,
                "state",
                SimpleNamespace(
                    auth_client=self.auth,
                    crm_dsn="crm-test",
                    issuer=ISSUER,
                    clickhouse=self.clickhouse,
                    redis=self.redis,
                    s3=self.s3,
                    bucket="reports-test",
                    cdn_url="http://cdn.test",
                    cdn_secret=b"test-cdn-secret",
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

    def cache_catalog(self, key, payload, *, ex):
        self.catalog_cache[key] = payload

    def find_object(self, *, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise ClientError(
                {"ResponseMetadata": {"HTTPStatusCode": 404}}, "HeadObject"
            )

    def save_object(self, *, Bucket, Key, Body, **kwargs):
        self.objects[Bucket, Key] = Body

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
        self.catalog_cache.clear()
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
                self.assertEqual(response.headers["Content-Type"], "application/json")
                self.assertEqual(
                    response.json()["download_url"],
                    f"http://cdn.test/{self.s3.put_object.call_args.kwargs['Key']}",
                )
                self.assertTrue(
                    urlsplit(response.json()["download_url"]).path.startswith(
                        f"/v1/{customer_id}/"
                    )
                )
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertEqual(self.crm.execute.call_args.args[1], (ISSUER, subject))
                (sql,) = self.clickhouse.query.call_args.args
                self.assertIn("FROM prosthesis_report_cdc_daily", sql)
                self.assertIn("WHERE customer_id = {customer_id:UInt32}", sql)
                self.assertIn("AND matched = 1", sql)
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

    def test_existing_object_does_not_read_clickhouse_or_render_again(self):
        self.prepared_day()
        first = self.request_report("a" * 64)
        self.assertEqual(first.status_code, 200)
        self.clickhouse.query.reset_mock()
        self.render_pdf.reset_mock()

        second = self.client.get(
            "/reports", headers={"Cookie": "bionicpro_session=" + "a" * 64}
        )
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json(), second.json())
        self.clickhouse.query.assert_not_called()
        self.render_pdf.assert_not_called()
        self.s3.put_object.assert_called_once()

    def test_republication_switches_to_new_object(self):
        self.prepared_day()
        first = self.request_report("a" * 64)
        self.assertEqual(first.status_code, 200)
        self.publication_state.return_value = ("next-revision", 0)
        version = UUID(int=2)
        self.clickhouse.query.side_effect = [
            SimpleNamespace(result_rows=[(DAY, version)]),
            SimpleNamespace(
                result_rows=[(DAY, "arm", "Triceps", 2, 4957, 400.0, 3.95)]
            ),
        ]

        second = self.request_report("a" * 64)
        self.assertEqual(second.status_code, 200)
        self.assertNotEqual(first.json(), second.json())
        self.assertEqual(
            self.clickhouse.query.call_args.kwargs["parameters"]["versions"],
            [(DAY, version)],
        )
        self.assertEqual(len(self.objects), 2)

    def test_pending_publication_bypasses_the_cached_catalog(self):
        self.prepared_day()
        first = self.request_report("a" * 64)
        self.assertEqual(first.status_code, 200)
        self.publication_state.return_value = (None, 1)
        self.redis.get.reset_mock()
        self.redis.set.reset_mock()
        self.clickhouse.query.side_effect = None
        self.clickhouse.query.return_value = SimpleNamespace(result_rows=[])

        second = self.request_report("a" * 64)
        self.assertEqual(second.status_code, 409)
        self.redis.get.assert_not_called()
        self.redis.set.assert_not_called()

    def test_storage_access_failure_does_not_generate_report(self):
        self.prepared_day()
        self.s3.head_object.side_effect = ClientError(
            {"ResponseMetadata": {"HTTPStatusCode": 403}}, "HeadObject"
        )
        with self.assertLogs("app.main", level="WARNING"):
            response = self.request_report("a" * 64)
        self.assertEqual(response.status_code, 503)
        self.clickhouse.query.assert_called_once()
        self.render_pdf.assert_not_called()
        self.s3.put_object.assert_not_called()

    def test_download_gate_checks_proxy_secret_session_and_owner(self):
        self.prepared_day()
        report = self.request_report("a" * 64)
        path = urlsplit(report.json()["download_url"]).path
        for token, secret, status in (
            ("a" * 64, "test-cdn-secret", 204),
            ("b" * 64, "test-cdn-secret", 403),
            ("a" * 64, "", 403),
            ("e" * 64, "test-cdn-secret", 401),
        ):
            with self.subTest(status=status):
                response = self.client.get(
                    "/internal/report-download",
                    headers={
                        "Cookie": f"bionicpro_session={token}",
                        "X-Report-Path": path,
                        "X-Reports-CDN-Secret": secret,
                    },
                )
                self.assertEqual(response.status_code, status)
                self.assertEqual("X-Report-Origin" in response.headers, status == 204)
        self.s3.generate_presigned_url.assert_called_once()
