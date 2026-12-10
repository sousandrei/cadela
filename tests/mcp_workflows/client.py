import json
import subprocess
from queue import Empty, Queue
from threading import Thread
from time import monotonic, sleep
from typing import IO, Any

LEGACY = "2025-11-25"


MODERN = "2026-07-28"


class Client:
    def __init__(self, process: subprocess.Popen[str], version: str) -> None:
        if process.stdin is None or process.stdout is None:
            raise RuntimeError("Cadela stdio was not captured.")
        self.input = process.stdin
        self.version = version
        self.client_info = {"name": "cadela-smoke", "version": "0.1.0"}
        self.request_id = 0
        self.replies: Queue[str] = Queue()
        Thread(target=self._read, args=(process.stdout,), daemon=True).start()

    def _read(self, stream: IO[str]) -> None:
        for line in stream:
            self.replies.put(line)
        self.replies.put("")

    def request(
        self, method: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.request_id += 1
        message: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": self.request_id,
            "method": method,
        }
        if self.version == MODERN:
            params = {
                "_meta": {
                    "io.modelcontextprotocol/protocolVersion": self.version,
                    "io.modelcontextprotocol/clientInfo": self.client_info,
                    "io.modelcontextprotocol/clientCapabilities": {},
                },
                **(params or {}),
            }
        if params is not None:
            message["params"] = params
        self._send(message)
        try:
            line = self.replies.get(timeout=45)
        except Empty as error:
            raise RuntimeError(
                f"Cadela did not answer {method} in 45 seconds."
            ) from error
        if not line:
            raise RuntimeError(f"Cadela closed stdout while handling {method}.")
        reply = json.loads(line)
        if reply.get("id") != self.request_id or "error" in reply:
            raise RuntimeError(f"Unexpected {method} response: {reply}")
        return reply["result"]

    def _send(self, message: dict[str, Any]) -> None:
        self.input.write(json.dumps(message) + "\n")
        self.input.flush()

    def initialize(self) -> None:
        if self.version == MODERN:
            self.request("server/discover")
            return
        result = self.request(
            "initialize",
            {
                "protocolVersion": self.version,
                "capabilities": {},
                "clientInfo": self.client_info,
            },
        )
        if result["protocolVersion"] != self.version:
            raise RuntimeError(
                f"Unexpected protocol version: {result['protocolVersion']}"
            )
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def tools(self) -> list[dict[str, Any]]:
        return sorted(
            self.request("tools/list")["tools"], key=lambda tool: tool["name"]
        )

    def call(self, name: str, /, **arguments: Any) -> dict[str, Any]:
        reply = self.request("tools/call", {"name": name, "arguments": arguments})
        if reply.get("isError"):
            raise RuntimeError(f"{name}: {reply['content']}")
        return reply["structuredContent"]


def close_document(client: Client, document_id: str) -> None:
    response = client.call("close_document", document_id=document_id)
    assert response == {"document_id": document_id, "state": "close_requested"}, (
        response
    )
    deadline = monotonic() + 5
    while monotonic() < deadline:
        documents = client.call("list_documents")["documents"]
        if all(doc["document_id"] != document_id for doc in documents):
            return
        sleep(0.1)
    raise RuntimeError(f"FreeCAD did not close the saved document {document_id!r}.")
