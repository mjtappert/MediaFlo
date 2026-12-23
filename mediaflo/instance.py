"""One MediaFlo per user and copy of MediaFlo. A second launch hands what it was asked to do, such as opening a plugin
as an app, to the MediaFlo already running and quits, so app launchers and the tray never start a second copy."""

import getpass
import hashlib
import json

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from . import autostart


def server_name():
    """A name for this user and this copy of MediaFlo, so a copy run from its project folder and an installed one, or
    two people on one computer, each keep their own."""
    try:
        user = getpass.getuser()
    except (KeyError, OSError):
        user = ""
    identity = json.dumps([user, autostart.command()[:-1], str(autostart.project_folder() or "")])
    return "mediaflo-" + hashlib.sha256(identity.encode()).hexdigest()[:16]


def hand_off(request, name=None, timeout=2000):
    """Send `request`, a dict, to the MediaFlo already running. True when it took it."""
    socket = QLocalSocket()
    socket.connectToServer(name or server_name())
    if not socket.waitForConnected(timeout):
        return False
    socket.write(json.dumps(request).encode() + b"\n")
    # flush() may already have sent everything, when there is nothing left to wait for.
    socket.flush()
    if socket.bytesToWrite() and not socket.waitForBytesWritten(timeout):
        return False
    taken = socket.waitForReadyRead(timeout) and socket.readAll().data().startswith(b"ok")
    socket.disconnectFromServer()
    return bool(taken)


class Listener(QObject):
    """Takes requests from later launches and emits each as `requested`."""

    requested = Signal(dict)

    def __init__(self, parent=None, name=None):
        super().__init__(parent)
        self.name = name or server_name()
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._connected)

    def listen(self):
        """Start listening; a socket left behind by a MediaFlo that crashed is cleared first. False if it cannot."""
        if self.server.listen(self.name):
            return True
        QLocalServer.removeServer(self.name)
        return self.server.listen(self.name)

    def _connected(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            socket.readyRead.connect(lambda socket=socket: self._read(socket))
            socket.disconnected.connect(socket.deleteLater)

    def _read(self, socket):
        if not socket.canReadLine():
            return
        try:
            request = json.loads(bytes(socket.readLine().data()).decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            request = None
        socket.write(b"ok\n" if isinstance(request, dict) else b"no\n")
        socket.flush()
        if isinstance(request, dict):
            self.requested.emit(request)
