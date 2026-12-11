import json
import traceback
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from typing import TypedDict

import FreeCAD as App
import FreeCADGui as Gui

from .native import require_document
from .protocol.scripting import RunPython

MAX_STREAM = 4096
MAX_RESULT = 64 * 1024


class _Capture(StringIO):
    remaining = MAX_STREAM
    truncated = False

    def write(self, text: str) -> int:
        available = self.remaining
        self.truncated |= len(text) > available
        self.remaining = max(0, available - len(text))
        super().write(text[:available])
        return len(text)


class ScriptResult(TypedDict):
    succeeded: bool
    result: object
    stdout: str
    stderr: str
    output_truncated: bool
    error: str | None


def run(args: RunPython) -> ScriptResult:
    document = (
        require_document(args.document_id) if args.document_id else App.ActiveDocument
    )
    namespace = {
        "__name__": "__cadela_script__",
        "App": App,
        "Gui": Gui,
        "doc": document,
    }
    out, err = _Capture(), _Capture()
    value = None
    failure = None
    with redirect_stdout(out), redirect_stderr(err):
        try:
            exec(compile(args.source, "<cadela-python>", "exec"), namespace)  # noqa: S102 -- This is the native scripting entry point.
            encoded = json.dumps(namespace.get("result"), allow_nan=False)
            if len(encoded) > MAX_RESULT:
                raise ValueError("The script's JSON result exceeds 64 KiB.")
            candidate = json.loads(encoded)
            json.dumps(candidate, ensure_ascii=False).encode("utf-8")
            value = candidate
        except (Exception, SystemExit, KeyboardInterrupt) as error:  # noqa: BLE001 -- Return script failures at the execution boundary.
            failure = (
                "".join(
                    traceback.format_exception(
                        type(error), error, error.__traceback__, limit=8
                    )
                )[-MAX_STREAM:]
                .encode("utf-8", "replace")
                .decode("utf-8")
            )
    return {
        "succeeded": failure is None,
        "result": value,
        "stdout": out.getvalue().encode("utf-8", "replace").decode("utf-8"),
        "stderr": err.getvalue().encode("utf-8", "replace").decode("utf-8"),
        "output_truncated": out.truncated or err.truncated,
        "error": failure,
    }
