import json
import os
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

import FreeCAD as App
import FreeCADGui as Gui

try:
    from PySide6.QtCore import QCoreApplication, QTimer
    from PySide6.QtNetwork import QLocalServer
except ImportError:
    from PySide2.QtCore import QCoreApplication, QTimer
    from PySide2.QtNetwork import QLocalServer


_bridge = None
_max_request_bytes = 4096
_protocol = 1


class Bridge:
    def __init__(self):
        addon = Path(__file__).resolve().parents[2]
        self.marker = addon / ".cadela-installation"
        self.generation = self.marker.read_text(encoding="utf-8")
        runtime = addon.parents[1] / "Cadela"
        self.record = runtime / f"session-{os.getpid()}.json"
        self.server = QLocalServer()
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.directory = None
        self.closing = False

    def start(self):
        if os.name == "nt":
            address = "cadela-" + secrets.token_hex(16)
        else:
            self.directory = TemporaryDirectory(prefix="cadela-", dir="/tmp")
            address = str(Path(self.directory.name) / "bridge")
        if not self.server.listen(address):
            raise RuntimeError(self.server.errorString())
        self.server.newConnection.connect(self.accept)
        temporary = self.record.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(
                {
                    "address": self.server.fullServerName(),
                    "generation": self.generation,
                }
            ),
            encoding="utf-8",
        )
        temporary.replace(self.record)
        QCoreApplication.instance().aboutToQuit.connect(self.stop)
        self.watch = QTimer(self.server)
        self.watch.timeout.connect(self.check_installation)
        self.watch.start(1000)

    def installed(self):
        try:
            return self.marker.read_text(encoding="utf-8") == self.generation
        except OSError:
            return False

    def check_installation(self):
        if not self.installed():
            self.stop()

    def stop(self):
        if hasattr(self, "watch"):
            self.watch.stop()
        self.server.close()
        self.record.unlink(missing_ok=True)
        if self.directory is not None:
            self.directory.cleanup()

    def accept(self):
        while self.server.hasPendingConnections():
            peer = self.server.nextPendingConnection()
            peer.setReadBufferSize(_max_request_bytes)
            peer.readyRead.connect(lambda peer=peer: self.read(peer))
            peer.disconnected.connect(peer.deleteLater)
            deadline = QTimer(peer)
            deadline.setSingleShot(True)
            deadline.timeout.connect(peer.abort)
            deadline.start(2000)
            if peer.bytesAvailable():
                self.read(peer)

    def read(self, peer):
        if not self.installed():
            peer.abort()
            return
        if not peer.canReadLine():
            if peer.bytesAvailable() >= _max_request_bytes:
                peer.abort()
            return
        try:
            request = json.loads(bytes(peer.readLine(_max_request_bytes)))
        except (ValueError, UnicodeError):
            peer.abort()
            return
        if not isinstance(request, dict) or request.get("protocol") != _protocol:
            peer.abort()
            return
        command = request.get("command")
        if command not in ("ping", "close"):
            peer.abort()
            return
        response = {
            "protocol": _protocol,
            "pid": os.getpid(),
            "version": ".".join(App.Version()[:3]),
        }
        peer.write((json.dumps(response) + "\n").encode("utf-8"))
        peer.disconnectFromServer()
        if command == "close" and not self.closing:
            self.closing = True
            QTimer.singleShot(0, self.close_freecad)

    def close_freecad(self):
        try:
            Gui.getMainWindow().close()
        finally:
            self.closing = False


def start():
    global _bridge
    if _bridge is not None:
        return
    try:
        bridge = Bridge()
        try:
            bridge.start()
        except (OSError, RuntimeError):
            bridge.stop()
            raise
        _bridge = bridge
    except (OSError, RuntimeError) as error:
        App.Console.PrintError(f"Cadela bridge could not start: {error}\n")
