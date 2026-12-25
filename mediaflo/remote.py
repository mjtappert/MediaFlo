"""Remote access: one MediaFlo shows and controls another over Tailscale.

The MediaFlo shared listens on its Tailscale address only, answers only computers on the tailnet, and asks each request
for its pairing code. Tailscale encrypts the connection, so the requests are plain HTTP with JSON:

    GET  /api/v1/state    what automation, the file list, and plugins are doing (see RemoteControl.remote_state)
    POST /api/v1/action   {"action": name, ...} to run automation, match, apply, and so on

Requests carry the code as `Authorization: Bearer <code>`. The window that shows the other MediaFlo is RemoteWindow,
in remote_view.py; what the shared one answers with is in ui_remote.py.
"""

import hmac
import ipaddress
import json
import logging
import secrets
import time
from dataclasses import dataclass

from PySide6.QtCore import QObject, QSysInfo, QTimer, QUrl, Signal
from PySide6.QtNetwork import QHostAddress, QNetworkAccessManager, QNetworkInterface, QNetworkReply, QNetworkRequest, QTcpServer

from .i18n import tr

logger = logging.getLogger(__name__)

API = 1
DEFAULT_PORT = 47823
ENABLED = "remote/enabled"
PORT = "remote/port"
CODE = "remote/code"
SESSIONS = "remote/sessions"
# Tailscale gives each computer an address in these ranges.
TAILNET = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
# Letters and digits that cannot be mistaken for one another when read off one screen and typed on another.
CODE_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
MAX_REQUEST = 256 * 1024
REQUEST_TIMEOUT = 15_000
# After this many wrong codes from one computer, it has to wait before trying again.
MAX_FAILURES = 10
FAILURE_WINDOW = 600


@dataclass(frozen=True)
class Options:
    enabled: bool = False
    port: int = DEFAULT_PORT
    code: str = ""


def new_code():
    """A pairing code like K7QM-2HXP-9RTD-4WVA: 80 random bits, in groups that are easy to read out."""
    letters = "".join(secrets.choice(CODE_LETTERS) for _ in range(16))
    return "-".join(letters[start:start + 4] for start in range(0, 16, 4))


def clean_code(code):
    """A code as typed, without spaces or dashes and in capitals, so K7qm 2hxp… matches K7QM-2HXP-…."""
    return "".join(char for char in str(code or "").upper() if char.isalnum())


def options(settings):
    port = settings.value(PORT, DEFAULT_PORT, type=int)
    return Options(enabled=settings.value(ENABLED, False, type=bool), port=port if 1024 <= port <= 65535 else DEFAULT_PORT,
                   code=settings.value(CODE, "", type=str))


def ensure_code(settings):
    """This computer's pairing code, made the first time it is needed."""
    code = settings.value(CODE, "", type=str)
    if not clean_code(code):
        code = new_code()
        settings.setValue(CODE, code)
    return code


def save_options(settings, enabled, port, code):
    settings.setValue(ENABLED, bool(enabled))
    settings.setValue(PORT, int(port))
    settings.setValue(CODE, code)


def computer_name():
    return QSysInfo.machineHostName() or tr("This computer")


def tailnet_address(text):
    """Whether `text`, an IP address, is a Tailscale one."""
    try:
        address = ipaddress.ip_address(str(text).split("%")[0])
    except ValueError:
        return False
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return any(address in network for network in TAILNET if network.version == address.version)


def allowed_peer(text):
    """Whether a computer at `text` may connect: one on the tailnet, or this one."""
    try:
        address = ipaddress.ip_address(str(text).split("%")[0])
    except ValueError:
        return False
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_loopback or tailnet_address(str(address))


def tailscale_addresses():
    """This computer's Tailscale IPv4 addresses; none when Tailscale is not connected."""
    found = []
    for address in QNetworkInterface.allAddresses():
        if address.protocol() == QHostAddress.NetworkLayerProtocol.IPv4Protocol and tailnet_address(address.toString()):
            found.append(address.toString())
    return found


def load_sessions(settings):
    """The other MediaFlos this one connects to, as [{"name", "address", "port", "code"}]."""
    try:
        sessions = json.loads(settings.value(SESSIONS, "[]", type=str) or "[]")
    except ValueError:
        return []
    kept = []
    for session in sessions if isinstance(sessions, list) else []:
        if isinstance(session, dict) and str(session.get("address", "")).strip():
            port = session.get("port", DEFAULT_PORT)
            kept.append({"name": str(session.get("name", "")).strip() or str(session["address"]).strip(),
                         "address": str(session["address"]).strip(),
                         "port": port if isinstance(port, int) and 1 <= port <= 65535 else DEFAULT_PORT,
                         "code": str(session.get("code", ""))})
    return kept


def save_sessions(settings, sessions):
    settings.setValue(SESSIONS, json.dumps(sessions))


REASONS = {200: "OK", 400: "Bad Request", 401: "Unauthorized", 404: "Not Found", 405: "Method Not Allowed",
           409: "Conflict", 413: "Payload Too Large", 429: "Too Many Requests", 500: "Internal Server Error"}


class Server(QObject):
    """Answers other MediaFlos. `handler` gives remote_state() and remote_action(request), which run on the main
    thread like everything else the window does, so they can use its state directly."""

    def __init__(self, handler, parent=None):
        super().__init__(parent)
        self.handler = handler
        self.code = ""
        self.server = QTcpServer(self)
        self.server.newConnection.connect(self._connected)
        self.buffers = {}
        self.failures = {}

    @property
    def listening(self):
        return self.server.isListening()

    def address(self):
        return self.server.serverAddress().toString() if self.listening else ""

    def port(self):
        return self.server.serverPort() if self.listening else 0

    def listen(self, address, port):
        """Listen on `address`, such as this computer's Tailscale address. False, with error() saying why, if it cannot."""
        self.close()
        return self.server.listen(QHostAddress(address), port)

    def error(self):
        return self.server.errorString()

    def close(self):
        if self.server.isListening():
            self.server.close()

    def _connected(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            if not allowed_peer(socket.peerAddress().toString()):
                logger.info("Remote access refused a connection from %s, which is not on the tailnet", socket.peerAddress().toString())
                socket.abort()
                socket.deleteLater()
                continue
            self.buffers[socket] = b""
            socket.readyRead.connect(lambda socket=socket: self._read(socket))
            socket.disconnected.connect(lambda socket=socket: self._gone(socket))
            QTimer.singleShot(REQUEST_TIMEOUT, socket, socket.abort)

    def _gone(self, socket):
        self.buffers.pop(socket, None)
        socket.deleteLater()

    def _read(self, socket):
        if socket not in self.buffers:
            return
        data = self.buffers[socket] + bytes(socket.readAll().data())
        self.buffers[socket] = data
        if len(data) > MAX_REQUEST:
            self._respond(socket, 413, {"error": "Request too large"})
            return
        head, found, body = data.partition(b"\r\n\r\n")
        if not found:
            return
        try:
            lines = head.decode("iso-8859-1").split("\r\n")
            method, target, _version = lines[0].split(" ", 2)
            headers = {name.strip().lower(): value.strip() for name, _, value in (line.partition(":") for line in lines[1:])}
            length = int(headers.get("content-length", "0") or 0)
        except ValueError:
            self._respond(socket, 400, {"error": "Bad request"})
            return
        if length < 0 or length > MAX_REQUEST:
            self._respond(socket, 413, {"error": "Request too large"})
            return
        if len(body) < length:
            return
        del self.buffers[socket]
        status, answer = self.handle(method, target, headers, body[:length], socket.peerAddress().toString())
        self._respond(socket, status, answer)

    def handle(self, method, target, headers, body, peer):
        """(status, JSON answer) for one request."""
        peer = peer.split("%")[0]
        now = time.monotonic()
        recent = [moment for moment in self.failures.get(peer, []) if now - moment < FAILURE_WINDOW]
        self.failures[peer] = recent
        if len(recent) >= MAX_FAILURES:
            return 429, {"error": "Too many wrong pairing codes. Wait a few minutes and try again."}
        scheme, _, given = headers.get("authorization", "").partition(" ")
        expected = clean_code(self.code)
        if not expected or scheme.lower() != "bearer" or not hmac.compare_digest(clean_code(given).encode(), expected.encode()):
            recent.append(now)
            return 401, {"error": "The pairing code does not match."}
        self.failures.pop(peer, None)
        path = target.split("?", 1)[0]
        try:
            if path == "/api/v1/state":
                if method != "GET":
                    return 405, {"error": "Use GET"}
                return 200, self.handler.remote_state()
            if path == "/api/v1/action":
                if method != "POST":
                    return 405, {"error": "Use POST"}
                try:
                    request = json.loads(body.decode("utf-8") or "{}")
                except (UnicodeDecodeError, ValueError):
                    return 400, {"error": "The request is not JSON"}
                if not isinstance(request, dict) or not isinstance(request.get("action"), str):
                    return 400, {"error": "The request names no action"}
                answer = self.handler.remote_action(request)
                return (200 if answer.get("ok") else 409), answer
        except Exception:
            logger.exception("Remote access could not answer %s %s", method, path)
            return 500, {"error": "MediaFlo could not answer. See its log for details."}
        return 404, {"error": "Not found"}

    def _respond(self, socket, status, answer):
        self.buffers.pop(socket, None)
        body = json.dumps(answer).encode("utf-8")
        head = (f"HTTP/1.1 {status} {REASONS.get(status, 'Error')}\r\nContent-Type: application/json; charset=utf-8\r\n"
                f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n")
        socket.write(head.encode("ascii") + body)
        socket.flush()
        socket.disconnectFromHost()


class Client(QObject):
    """Talks to one other MediaFlo. Each answer comes back as a signal: `stateReceived` with what it is doing,
    `actionFinished` with whether an action was done and what it said, and `failed` with why it could not be reached."""

    stateReceived = Signal(dict)
    actionFinished = Signal(bool, str)
    failed = Signal(str)

    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = dict(session)
        self.network = QNetworkAccessManager(self)
        self.fetching = None
        self.pending = set()

    def url(self, path):
        host = self.session["address"]
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return QUrl(f"http://{host}:{self.session['port']}{path}")

    def request(self, path):
        request = QNetworkRequest(self.url(path))
        request.setRawHeader(b"Authorization", f"Bearer {clean_code(self.session['code'])}".encode("ascii"))
        request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
        request.setTransferTimeout(10_000)
        return request

    def fetch_state(self):
        """Ask what the other MediaFlo is doing; one request at a time, so a slow answer is not asked for twice."""
        if self.fetching is not None:
            return
        self.fetching = self.network.get(self.request("/api/v1/state"))
        self.pending.add(self.fetching)
        self.fetching.finished.connect(lambda reply=self.fetching: self._state_finished(reply))

    def send(self, action, **values):
        reply = self.network.post(self.request("/api/v1/action"), json.dumps({"action": action, **values}).encode("utf-8"))
        self.pending.add(reply)
        reply.finished.connect(lambda: self._action_finished(reply))

    def close(self):
        """Drop the requests still on their way, quietly, and delete this client once Qt is done with it."""
        for reply in self.pending:
            reply.finished.disconnect()
            reply.abort()
            reply.deleteLater()
        self.pending.clear()
        self.fetching = None
        self.deleteLater()

    def _answer(self, reply):
        """(HTTP status, the answer as a dict or None, why it failed or "")."""
        self.pending.discard(reply)
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) or 0
        data = bytes(reply.readAll().data())
        reply.deleteLater()
        try:
            answer = json.loads(data.decode("utf-8")) if data else None
        except (UnicodeDecodeError, ValueError):
            answer = None
        if not isinstance(answer, dict):
            answer = None
        name = self.session["name"]
        if status == 401:
            return status, answer, tr("The pairing code for {v0} does not match. Copy it again from Settings → Remote access on that computer.").format(v0=name)
        if status == 429:
            return status, answer, tr("{v0} has had too many wrong pairing codes. Wait a few minutes and try again.").format(v0=name)
        if status and answer is not None:
            return status, answer, "" if status in (200, 409) else str(answer.get("error", ""))
        error = reply.error()
        if error == QNetworkReply.NetworkError.ConnectionRefusedError:
            return status, None, tr("{v0} is not accepting connections. Check that MediaFlo is running there with Remote access turned on in its Settings.").format(v0=name)
        if error in (QNetworkReply.NetworkError.HostNotFoundError, QNetworkReply.NetworkError.TimeoutError,
                     QNetworkReply.NetworkError.OperationCanceledError):
            return status, None, tr("{v0} could not be reached. Check that Tailscale is connected on both computers.").format(v0=name)
        return status, None, reply.errorString() or tr("{v0} did not answer.").format(v0=name)

    def _state_finished(self, reply):
        self.fetching = None
        status, answer, problem = self._answer(reply)
        if problem or answer is None or status != 200:
            self.failed.emit(problem or tr("{v0} did not answer.").format(v0=self.session["name"]))
        elif answer.get("api") != API:
            self.failed.emit(tr("{v0} runs a different version of MediaFlo. Update MediaFlo on both computers.").format(v0=self.session["name"]))
        else:
            self.stateReceived.emit(answer)

    def _action_finished(self, reply):
        status, answer, problem = self._answer(reply)
        if problem or answer is None:
            self.actionFinished.emit(False, problem or tr("{v0} did not answer.").format(v0=self.session["name"]))
        else:
            self.actionFinished.emit(bool(answer.get("ok")) and status == 200, str(answer.get("message", "")))
