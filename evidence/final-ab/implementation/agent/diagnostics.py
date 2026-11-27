"""Useful model failures without persisting provider text or credentials."""
import errno
import socket
import ssl
from urllib.error import HTTPError, URLError


PREFIX = "Model request failed: "


def _transport_hint(error):
    if isinstance(error, ssl.SSLCertVerificationError):
        return (
            "SSLCertVerificationError: TLS certificate verification failed. "
            "Install or update trusted CA certificates for this Python. "
            "For python.org Python on macOS, run Install Certificates.command. "
            "Keep certificate verification enabled."
        )
    if isinstance(error, ssl.SSLError):
        return (
            "SSLError: TLS connection failed. Check the server certificate chain, "
            "HTTPS settings and proxy configuration."
        )
    if isinstance(error, socket.gaierror):
        return "DNS error: API hostname could not be resolved. Check OPENAI_BASE_URL and network access."
    if isinstance(error, TimeoutError):
        return "TimeoutError: API connection or response timed out. Check connectivity and OPENAI_TIMEOUT_SECONDS."
    if isinstance(error, ConnectionRefusedError):
        return "Connection refused: check the API address, port and whether the server is running."
    if isinstance(error, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
        return "Connection interrupted: the server or an intermediary closed the connection. Check network and proxy settings."
    if isinstance(error, OSError):
        if error.errno == errno.ETIMEDOUT:
            return "TimeoutError: API connection or response timed out. Check connectivity and OPENAI_TIMEOUT_SECONDS."
        if error.errno == errno.ECONNREFUSED:
            return "Connection refused: check the API address, port and whether the server is running."
        if error.errno in {errno.ECONNRESET, errno.ECONNABORTED, errno.EPIPE}:
            return "Connection interrupted: the server or an intermediary closed the connection. Check network and proxy settings."
        if error.errno in {errno.ENETUNREACH, errno.EHOSTUNREACH}:
            return "Network unreachable: check network access, routing and proxy settings."
    return None


def describe_model_error(exc):
    """Classify trusted exception types/codes; never render exception messages.

    HTTPError subclasses URLError, so its status is handled first. Provider
    bodies, URLs, headers, reason strings and exception chains are deliberately
    not included: any of them can contain credentials.
    """
    from .model import ModelResponseError
    if isinstance(exc,ModelResponseError):
        return PREFIX+'ModelResponseError: response was truncated or stopped abnormally. Increase max_tokens or configure the provider reasoning mode.'
    if isinstance(exc, HTTPError):
        code = exc.code if type(exc.code) is int and 100 <= exc.code <= 599 else None
        hints = {
            400: "Request rejected. Check model name, tool-calling support and optional request parameters.",
            401: "Authentication rejected. Check OPENAI_API_KEY for the selected provider.",
            403: "Access denied. Check the account and model permissions.",
            404: "Endpoint or model not found. Check OPENAI_BASE_URL and OPENAI_MODEL.",
            422: "Request validation failed. Check model name, tool schemas and optional request parameters.",
            429: "Rate limit or quota reached. Wait before retrying and check provider limits.",
        }
        if code in hints:
            hint = hints[code]
        elif code is not None and code >= 500:
            hint = "Provider server error. Retry later or check provider status."
        else:
            hint = "HTTP request failed. Check the provider API configuration."
        status = f"HTTP {code}. " if code is not None else ""
        return PREFIX + "HTTPError: " + status + hint
    if isinstance(exc, URLError):
        hint = _transport_hint(exc.reason)
        return PREFIX + (hint or (
            "URLError: API connection failed. Check effective API address, "
            "DNS, TLS certificates and proxy settings."
        ))
    hint = _transport_hint(exc)
    return PREFIX + (hint or type(exc).__name__)
