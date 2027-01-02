"""Secure localhost HTTP bridge for the X Content Guard browser extension.

Provides a loopback-only ``ThreadingHTTPServer`` bound strictly to ``127.0.0.1``
with DNS-rebinding protection (``Host`` validation), browser-extension ``Origin``
validation + CORS preflight handling, and constant-time ``X-Bridge-Token`` auth.
"""

from __future__ import annotations

from datetime import date
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import secrets
import threading
from typing import Any, Callable
from urllib.parse import urlsplit

from PyQt6.QtCore import QObject, pyqtSignal

DEFAULT_BRIDGE_PORT = 48731

_MAX_BODY_BYTES = 16384
_MAX_SHORTS_SECONDS = 86400
_MAX_BONUS_MIN = 1440
_MAX_BLOCKED_COUNT = 100000
_SHORTS_KEYS = (
    "youtube_shorts",
    "instagram_reels",
    "tiktok",
    "facebook_reels",
)


def _clamp_nonneg_int(val: Any, upper: int) -> int:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
        return 0
    return max(0, min(upper, int(val)))


def sanitize_shorts_usage_payload(
    body: dict[str, Any] | None,
    today_str: str | None = None,
) -> dict[str, Any]:
    """Sanitize incoming shorts-usage payload and reset any date older than local today."""
    today = (today_str or date.today().isoformat()).strip()[:32]
    fresh: dict[str, Any] = {
        "date": today,
        "youtube_shorts": 0,
        "instagram_reels": 0,
        "tiktok": 0,
        "facebook_reels": 0,
        "bonusMin": 0,
        "blockedToday": 0,
    }
    if not isinstance(body, dict):
        return fresh
    raw_date = body.get("date")
    clean_date = raw_date.strip()[:32] if isinstance(raw_date, str) else ""
    if clean_date and clean_date < today:
        return fresh
    if not clean_date:
        clean_date = today
    sanitized: dict[str, Any] = {"date": clean_date}
    for key in _SHORTS_KEYS:
        sanitized[key] = _clamp_nonneg_int(body.get(key, 0), _MAX_SHORTS_SECONDS)
    sanitized["bonusMin"] = _clamp_nonneg_int(body.get("bonusMin", 0), _MAX_BONUS_MIN)
    sanitized["blockedToday"] = _clamp_nonneg_int(body.get("blockedToday", 0), _MAX_BLOCKED_COUNT)
    return sanitized
_HEX_CHARS = frozenset("0123456789abcdef")
_ALLOWED_ORIGIN_PREFIXES = ("chrome-extension://", "moz-extension://")


def _get_extension_version() -> str:
    """Return canonical extension version from ``content_blocker``."""
    try:
        from content_blocker import X_GUARD_EXT_VERSION  # noqa: PLC0415

        return str(X_GUARD_EXT_VERSION)
    except Exception:
        return "2.1.0"


def _get_active_language() -> str:
    """Return active UI language code from ``i18n``."""
    try:
        from i18n import get_language  # noqa: PLC0415

        return str(get_language() or "en")
    except Exception:
        return "en"


def _get_active_theme() -> str:
    """Return active UI theme ID from ``ui_theme``."""
    try:
        from ui_theme import get_active_theme_id  # noqa: PLC0415

        return str(get_active_theme_id() or "nocturnal_emerald")
    except Exception:
        return "nocturnal_emerald"


def _get_active_anchor_mode() -> str:
    """Return active schedule rhythm mode from ``i18n``."""
    try:
        from i18n import get_anchor_mode  # noqa: PLC0415

        return str(get_anchor_mode() or "prayer")
    except Exception:
        return "prayer"


def _is_valid_port(value: Any) -> bool:
    """Return True if *value* is a valid bridge port (0 or 1024..65535)."""
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and (value == 0 or 1024 <= value <= 65535)
    )


def _is_valid_token(value: Any) -> bool:
    """Return True if *value* is a 32-character lowercase hex token."""
    return (
        isinstance(value, str)
        and len(value) == 32
        and all(ch in _HEX_CHARS for ch in value)
    )


def ensure_bridge_config(data: dict) -> bool:
    """Ensure ``data['settings']`` has valid ``bridge_port`` and ``bridge_token``.

    - ``bridge_port`` defaults to ``DEFAULT_BRIDGE_PORT`` (48731); allows ``0``
      (ephemeral test port) or ``1024..65535``.
    - ``bridge_token`` is seeded with a 32-char lowercase hex string via
      ``secrets.token_hex(16)`` if missing, empty, or invalid.

    Returns ``True`` if *data* was modified, ``False`` otherwise.
    """
    modified = False
    settings = data.get("settings")
    if not isinstance(settings, dict):
        settings = {}
        data["settings"] = settings
        modified = True

    if not _is_valid_port(settings.get("bridge_port")):
        settings["bridge_port"] = DEFAULT_BRIDGE_PORT
        modified = True

    if not _is_valid_token(settings.get("bridge_token")):
        settings["bridge_token"] = secrets.token_hex(16)
        modified = True

    return modified


def rotate_token(data: dict) -> str:
    """Generate, persist, and return a new 32-char lowercase hex bridge token."""
    settings = data.get("settings")
    if not isinstance(settings, dict):
        settings = {}
        data["settings"] = settings
    new_token = secrets.token_hex(16)
    settings["bridge_token"] = new_token
    return new_token


class _LoopbackHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server configured for safe loopback reuse and shutdown."""

    allow_reuse_address = True
    daemon_threads = True


class LocalBridgeServer(QObject):
    """Loopback-only HTTP bridge server emitting Qt signals on extension events."""

    urge_defeated_received = pyqtSignal(int)
    shorts_usage_received = pyqtSignal(dict)

    def __init__(
        self,
        token: str,
        status_provider: Callable[[], dict],
        port: int = DEFAULT_BRIDGE_PORT,
        on_urge_defeated: Callable[[], int] | None = None,
        on_shorts_usage: Callable[[dict], dict] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._token_lock = threading.Lock()
        self._token: str = str(token or "")
        self._status_provider = status_provider
        self._requested_port = int(port)
        self._on_urge_defeated = on_urge_defeated
        self._on_shorts_usage = on_shorts_usage

        self._urge_lock = threading.Lock()
        self._shorts_lock = threading.Lock()
        self._lifecycle_lock = threading.Lock()
        self._server: _LoopbackHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._bound_port: int = 0
        self._last_error: str | None = None

    @property
    def is_running(self) -> bool:
        """Whether the HTTP server thread is currently running."""
        with self._lifecycle_lock:
            return (
                self._server is not None
                and self._thread is not None
                and self._thread.is_alive()
            )

    @property
    def bound_port(self) -> int:
        """The actual TCP port bound by the server, or 0 when stopped."""
        return self._bound_port

    @property
    def token(self) -> str:
        """Current shared secret token (thread-safe read)."""
        with self._token_lock:
            return self._token

    @property
    def last_error(self) -> str | None:
        """Last socket/start error message, or None if the last start succeeded."""
        return self._last_error

    def set_token(self, new_token: str) -> None:
        """Thread-safely replace the active authentication token."""
        with self._token_lock:
            self._token = str(new_token or "")

    def _make_handler_class(self) -> type[BaseHTTPRequestHandler]:
        bridge = self

        class _BridgeRequestHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                """Silence stdlib HTTP request logging."""
                return

            def _write_cors_headers(self, cors_origin: str | None) -> None:
                if cors_origin:
                    self.send_header("Access-Control-Allow-Origin", cors_origin)
                    self.send_header(
                        "Access-Control-Allow-Methods", "GET, POST, OPTIONS"
                    )
                    self.send_header(
                        "Access-Control-Allow-Headers", "X-Bridge-Token, Content-Type"
                    )
                    self.send_header("Vary", "Origin")

            def _send_json(
                self,
                status_code: int,
                payload: dict[str, Any],
                cors_origin: str | None = None,
            ) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                try:
                    self.send_response(status_code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self._write_cors_headers(cors_origin)
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:
                    self.close_connection = True

            def _check_host_and_origin(self) -> tuple[bool, str | None]:
                # 1. DNS rebinding guard: require exact loopback Host with bound port.
                port = bridge.bound_port
                host_values = self.headers.get_all("Host") or []
                if len(host_values) != 1:
                    self._send_json(403, {"error": "forbidden_host"})
                    return False, None
                host = host_values[0].strip().lower()
                allowed_hosts = (f"127.0.0.1:{port}", f"localhost:{port}")
                if host not in allowed_hosts:
                    self._send_json(403, {"error": "forbidden_host"})
                    return False, None

                # 2. Origin guard: when present and non-empty, allow extension origins only.
                origin_values = self.headers.get_all("Origin") or []
                if len(origin_values) > 1:
                    self._send_json(403, {"error": "forbidden_origin"})
                    return False, None
                origin = origin_values[0].strip() if origin_values else ""
                if origin:
                    if not origin.lower().startswith(_ALLOWED_ORIGIN_PREFIXES):
                        self._send_json(403, {"error": "forbidden_origin"})
                        return False, None
                    return True, origin
                return True, None

            def _check_token(self, cors_origin: str | None) -> bool:
                expected = bridge.token
                provided = self.headers.get("X-Bridge-Token") or ""
                if (
                    not expected
                    or not provided
                    or not hmac.compare_digest(
                        provided.encode("utf-8"), expected.encode("utf-8")
                    )
                ):
                    self.close_connection = True
                    self._send_json(401, {"error": "unauthorized"}, cors_origin)
                    return False
                return True

            def _drain_small_body(self) -> None:
                raw_len = self.headers.get("Content-Length")
                if not raw_len:
                    return
                try:
                    length = int(raw_len.strip())
                except ValueError:
                    self.close_connection = True
                    return
                if length <= 0:
                    return
                if length > _MAX_BODY_BYTES:
                    self.rfile.read(_MAX_BODY_BYTES)
                    self.close_connection = True
                    return
                remaining = length
                while remaining > 0:
                    chunk = self.rfile.read(remaining)
                    if not chunk:
                        break
                    remaining -= len(chunk)

            def _read_json_body(self) -> tuple[bool, dict | None]:
                len_values = self.headers.get_all("Content-Length") or []
                if len(len_values) != 1:
                    if len(len_values) > 1:
                        self.close_connection = True
                    return False, None
                raw_len = len_values[0].strip()
                if not raw_len:
                    return False, None
                try:
                    length = int(raw_len)
                except ValueError:
                    self.close_connection = True
                    return False, None
                if length <= 0:
                    return False, None
                if length > _MAX_BODY_BYTES:
                    self.rfile.read(_MAX_BODY_BYTES)
                    self.close_connection = True
                    return False, None
                chunks: list[bytes] = []
                remaining = length
                while remaining > 0:
                    chunk = self.rfile.read(remaining)
                    if not chunk:
                        self.close_connection = True
                        return False, None
                    chunks.append(chunk)
                    remaining -= len(chunk)
                try:
                    obj = json.loads(b"".join(chunks).decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
                    return False, None
                if not isinstance(obj, dict):
                    return False, None
                return True, obj

            def do_OPTIONS(self) -> None:  # noqa: N802
                ok, cors_origin = self._check_host_and_origin()
                if not ok:
                    return
                try:
                    self.send_response(204)
                    self.send_header("Content-Length", "0")
                    self.send_header("Cache-Control", "no-store")
                    self._write_cors_headers(cors_origin)
                    self.send_header("Access-Control-Allow-Private-Network", "true")
                    self.end_headers()
                except OSError:
                    self.close_connection = True

            def do_GET(self) -> None:  # noqa: N802
                ok, cors_origin = self._check_host_and_origin()
                if not ok:
                    return
                if not self._check_token(cors_origin):
                    return

                path = urlsplit(self.path).path
                if path == "/api/v1/status":
                    try:
                        status = dict(bridge._status_provider())
                        status.setdefault("extension_version", _get_extension_version())
                        status.setdefault("lang", _get_active_language())
                        status.setdefault("theme", _get_active_theme())
                        status.setdefault("anchor_mode", _get_active_anchor_mode())
                        # Pre-serialize so non-JSON-serializable payloads map to 500 cleanly.
                        body = json.dumps(status, ensure_ascii=False).encode("utf-8")
                    except Exception:
                        self._send_json(500, {"error": "status_error"}, cors_origin)
                        return
                    try:
                        self.send_response(200)
                        self.send_header(
                            "Content-Type", "application/json; charset=utf-8"
                        )
                        self.send_header("Content-Length", str(len(body)))
                        self.send_header("Cache-Control", "no-store")
                        self._write_cors_headers(cors_origin)
                        self.end_headers()
                        self.wfile.write(body)
                    except OSError:
                        self.close_connection = True
                    return

                self._send_json(404, {"error": "not_found"}, cors_origin)

            def do_POST(self) -> None:  # noqa: N802
                ok, cors_origin = self._check_host_and_origin()
                if not ok:
                    return
                if not self._check_token(cors_origin):
                    return

                path = urlsplit(self.path).path
                if path == "/api/v1/urge-defeated":
                    self._drain_small_body()
                    try:
                        with bridge._urge_lock:
                            if bridge._on_urge_defeated is not None:
                                new_count = int(bridge._on_urge_defeated())
                            else:
                                new_count = 0
                    except Exception:
                        self._send_json(500, {"error": "urge_error"}, cors_origin)
                        return
                    bridge.urge_defeated_received.emit(new_count)
                    self._send_json(
                        200,
                        {"ok": True, "urges_defeated": new_count},
                        cors_origin,
                    )
                    return

                if path == "/api/v1/shorts-usage":
                    ok_body, body = self._read_json_body()
                    if not ok_body or body is None:
                        self._send_json(400, {"error": "invalid_json"}, cors_origin)
                        return
                    sanitized = sanitize_shorts_usage_payload(body)
                    try:
                        with bridge._shorts_lock:
                            if bridge._on_shorts_usage is not None:
                                cb_result = bridge._on_shorts_usage(sanitized)
                                result = (
                                    dict(cb_result)
                                    if cb_result is not None
                                    else sanitized
                                )
                            else:
                                result = sanitized
                    except Exception:
                        self._send_json(
                            500, {"error": "shorts_usage_error"}, cors_origin
                        )
                        return
                    bridge.shorts_usage_received.emit(result)
                    self._send_json(
                        200,
                        {"ok": True, "usage": result},
                        cors_origin,
                    )
                    return

                self._drain_small_body()
                self._send_json(404, {"error": "not_found"}, cors_origin)

        return _BridgeRequestHandler

    def start(self) -> bool:
        """Bind to ``127.0.0.1:<port>`` and start serving in a daemon thread."""
        with self._lifecycle_lock:
            if (
                self._server is not None
                and self._thread is not None
                and self._thread.is_alive()
            ):
                return True
            try:
                server = _LoopbackHTTPServer(
                    ("127.0.0.1", self._requested_port),
                    self._make_handler_class(),
                )
            except OSError as exc:
                self._last_error = str(exc)
                return False

            self._bound_port = int(server.server_address[1])
            self._server = server
            self._last_error = None
            thread = threading.Thread(
                target=server.serve_forever,
                kwargs={"poll_interval": 0.2},
                name="LocalBridgeServer",
                daemon=True,
            )
            self._thread = thread
            thread.start()
            return True

    def stop(self) -> None:
        """Gracefully stop and close the HTTP server (idempotent)."""
        with self._lifecycle_lock:
            server = self._server
            thread = self._thread
            self._server = None
            self._thread = None

        if server is not None:
            try:
                server.shutdown()
            except OSError:
                pass
            try:
                server.server_close()
            except OSError:
                pass

        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

        with self._lifecycle_lock:
            if self._server is None:
                self._bound_port = 0


__all__ = [
    "DEFAULT_BRIDGE_PORT",
    "ensure_bridge_config",
    "rotate_token",
    "LocalBridgeServer",
]
