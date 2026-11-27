import errno
import io
import socket
import ssl
import unittest
from urllib.error import HTTPError, URLError

from agent.diagnostics import describe_model_error


SECRET = "test-secret-must-never-appear"
PRIVATE_URL = "https://user:" + SECRET + "@example.invalid/v1?token=" + SECRET


class ModelDiagnosticsTest(unittest.TestCase):
    def describe(self, exc):
        result = describe_model_error(exc)
        self.assertTrue(result.startswith("Model request failed: "))
        self.assertNotIn(SECRET, result)
        self.assertNotIn(PRIVATE_URL, result)
        return result

    def http_error(self, code):
        return HTTPError(PRIVATE_URL, code, "provider message " + SECRET,
                         {"Authorization": "Bearer " + SECRET}, io.BytesIO(SECRET.encode()))

    def test_http_errors_use_status_before_url_error_classification(self):
        for code, text in [
            (400, "Request rejected"), (401, "Authentication rejected"),
            (403, "Access denied"), (404, "Endpoint or model not found"),
            (422, "Request validation failed"), (429, "Rate limit or quota"),
            (500, "Provider server error"), (503, "Provider server error"),
        ]:
            with self.subTest(code=code):
                result = self.describe(self.http_error(code))
                self.assertIn(f"HTTPError: HTTP {code}.", result)
                self.assertIn(text, result)
                self.assertNotIn("URLError:", result)

    def test_other_http_status_uses_safe_generic_hint(self):
        result = self.describe(self.http_error(418))
        self.assertIn("HTTP 418", result)
        self.assertIn("HTTP request failed", result)

    def test_malformed_http_status_is_not_rendered(self):
        for code in (SECRET, None, True, -1, 700):
            with self.subTest(code=code):
                self.assertIn("HTTP request failed", self.describe(self.http_error(code)))

    def test_http_body_is_never_read(self):
        class UnreadableBody(io.BytesIO):
            def read(self, *args, **kwargs):
                raise AssertionError("Diagnostic must not read a provider body")

        error = HTTPError(PRIVATE_URL, 401, SECRET, {"X-Private": SECRET}, UnreadableBody())
        self.assertIn("Authentication rejected", self.describe(error))

    def test_certificate_failure_direct_and_wrapped(self):
        error = ssl.SSLCertVerificationError(1, "certificate data " + SECRET)
        for exc in (error, URLError(error)):
            with self.subTest(wrapped=isinstance(exc, URLError)):
                result = self.describe(exc)
                self.assertIn("TLS certificate verification failed", result)
                self.assertIn("Install Certificates.command", result)
                self.assertIn("Keep certificate verification enabled", result)

    def test_other_tls_failure_direct_and_wrapped(self):
        error = ssl.SSLError(1, SECRET)
        for exc in (error, URLError(error)):
            result = self.describe(exc)
            self.assertIn("SSLError: TLS connection failed", result)

    def test_dns_failure_direct_and_wrapped(self):
        error = socket.gaierror(socket.EAI_NONAME, SECRET)
        for exc in (error, URLError(error)):
            self.assertIn("DNS error", self.describe(exc))

    def test_connection_refused(self):
        error = ConnectionRefusedError(errno.ECONNREFUSED, SECRET)
        for exc in (error, URLError(error)):
            self.assertIn("Connection refused", self.describe(exc))

    def test_interrupted_connections(self):
        for error in (ConnectionResetError(errno.ECONNRESET, SECRET),
                      ConnectionAbortedError(errno.ECONNABORTED, SECRET),
                      BrokenPipeError(errno.EPIPE, SECRET)):
            with self.subTest(error_type=type(error).__name__):
                self.assertIn("Connection interrupted", self.describe(URLError(error)))

    def test_timeout_direct_and_wrapped(self):
        for error in (TimeoutError(SECRET), socket.timeout(SECRET)):
            for exc in (error, URLError(error)):
                self.assertIn("timed out", self.describe(exc))

    def test_network_unreachable(self):
        self.assertIn("Network unreachable", self.describe(URLError(OSError(errno.ENETUNREACH, SECRET))))

    def test_arbitrary_url_reason_never_reaches_message(self):
        self.assertIn("URLError: API connection failed", self.describe(URLError(PRIVATE_URL)))

    def test_generic_exception_exposes_type_only(self):
        self.assertEqual(self.describe(ValueError(SECRET)), "Model request failed: ValueError")

    def test_exception_chain_is_not_rendered(self):
        error = RuntimeError(SECRET)
        error.__cause__ = ValueError(PRIVATE_URL)
        error.__context__ = OSError(SECRET)
        self.assertEqual(self.describe(error), "Model request failed: RuntimeError")


if __name__ == "__main__":
    unittest.main()
