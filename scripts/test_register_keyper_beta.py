import io
import unittest
import urllib.error
from unittest import mock

import register_keyper_beta as beta
from register_keyper_beta import beta_payload


class FakeResponse(io.BytesIO):
    def __init__(self, body: bytes, status: int = 200):
        super().__init__(body)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def event():
    return {
        "repository": {"full_name": "AppitStudio/extra-dock-updates"},
        "release": {
            "tag_name": "beta",
            "prerelease": True,
            "name": "B4.4.0",
            "published_at": "2026-09-27T10:41:08Z",
            "assets": [{"name": "extraDock.dmg"}],
        },
    }


class BetaRegistrationTest(unittest.TestCase):
    def test_published_beta_registers_without_mutable_download_url(self):
        self.assertEqual(
            beta_payload(event()),
            {
                "version": "4.4.0",
                "released_at": "2026-09-27T10:41:08Z",
                "is_prerelease": True,
            },
        )

    def test_rejects_wrong_release_or_missing_asset(self):
        for change in (
            {"prerelease": False},
            {"tag_name": "prod"},
            {"name": "B4.4.0;echo unsafe"},
            {"name": "B5.0.0"},
            {"assets": []},
        ):
            with self.subTest(change=change):
                payload = event()
                payload["release"].update(change)
                with self.assertRaises(ValueError):
                    beta_payload(payload)


class BetaRegistrationRetryTest(unittest.TestCase):
    """Keyper outages are retried with backoff instead of failing the beta."""

    @staticmethod
    def http_error(code):
        return urllib.error.HTTPError("https://keyper.example/api/releases", code, "Error", {},
                                      io.BytesIO(b"Bad Gateway"))

    def test_outage_then_recovery_registers(self):
        responses = [self.http_error(502), urllib.error.URLError("timed out"),
                     FakeResponse(b"{}", status=201)]
        with mock.patch.object(beta.urllib.request, "urlopen", side_effect=responses) as urlopen, \
                mock.patch.object(beta.time, "sleep") as sleep, \
                mock.patch("sys.stderr", new_callable=io.StringIO):
            status = beta.register("https://keyper.example/api/releases", "t", {"version": "1"})
        self.assertEqual(status, 201)
        self.assertEqual(urlopen.call_count, 3)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [10, 20])

    def test_persistent_outage_fails_after_all_attempts(self):
        errors = [self.http_error(503) for _ in range(beta.MAX_ATTEMPTS)]
        with mock.patch.object(beta.urllib.request, "urlopen", side_effect=errors) as urlopen, \
                mock.patch.object(beta.time, "sleep"), \
                mock.patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaisesRegex(RuntimeError, "HTTP 503"):
                beta.register("https://keyper.example/api/releases", "t", {"version": "1"})
        self.assertEqual(urlopen.call_count, beta.MAX_ATTEMPTS)

    def test_client_error_is_not_retried(self):
        with mock.patch.object(beta.urllib.request, "urlopen",
                               side_effect=self.http_error(422)) as urlopen, \
                mock.patch.object(beta.time, "sleep") as sleep:
            with self.assertRaisesRegex(RuntimeError, "HTTP 422"):
                beta.register("https://keyper.example/api/releases", "t", {"version": "1"})
        self.assertEqual(urlopen.call_count, 1)
        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
