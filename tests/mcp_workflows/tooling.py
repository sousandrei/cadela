import re
from pathlib import Path
from time import monotonic, sleep

from .client import Client, close_document


def tooling_workflow(client: Client, directory: Path) -> None:
    catalog = {tool["name"]: tool for tool in client.tools()}
    matches = client.call("search_tools", query="create box", limit=3)["tools"]
    assert matches[0]["name"] == "create_box", matches
    for name in ("create_box", "run_python"):
        loaded = client.call("get_tool_schema", name=name)["tool"]
        assert loaded["inputSchema"] == catalog[name]["inputSchema"], loaded
        assert loaded["outputSchema"] == catalog[name]["outputSchema"], loaded
    assert "wait_ms" in catalog["run_python"]["inputSchema"]["properties"]

    doc = {
        "document_id": client.call("create_document", label="Embedded Python")[
            "document_id"
        ]
    }
    executed = client.call(
        "run_python",
        **doc,
        source="print('FreeCAD Python')\nresult = {'document': doc.Name, 'version': App.Version()[:3]}",
    )
    assert executed["succeeded"] and executed["stdout"] == "FreeCAD Python\n", executed
    assert executed["result"]["document"] == doc["document_id"], executed
    failed = client.call(
        "run_python", **doc, source="raise ValueError('fixture failure')"
    )
    assert not failed["succeeded"] and "fixture failure" in failed["error"], failed
    latest = client.call("list_recent_operations", limit=1)["operations"][0]
    assert latest["state"] == "failed", latest
    failure = client.call("inspect_operation", operation_id=latest["operation_id"])
    assert "fixture failure" in failure["error"], failure
    bounded = client.call("run_python", source="print('x' * 10000)")
    assert bounded["output_truncated"] and len(bounded["stdout"]) == 4096, bounded

    release = directory / "release-script"
    pending = client.request(
        "tools/call",
        {
            "name": "run_python",
            "arguments": {
                **doc,
                "wait_ms": 40,
                "source": (
                    "from pathlib import Path\nfrom time import monotonic, sleep\n"
                    f"release = Path({str(release)!r})\n"
                    "deadline = monotonic() + 8\n"
                    "while not release.exists():\n"
                    "    if monotonic() >= deadline:\n"
                    "        raise TimeoutError('fixture release was not received')\n"
                    "    sleep(0.02)\n"
                    "box = doc.addObject('Part::Box', 'ScriptBox')\n"
                    "box.Length = 23\ndoc.recompute()\n"
                    "result = {'object_id': box.Name}"
                ),
            },
        },
    )
    try:
        assert pending["isError"], pending
        operation_id = pending.get("_meta", {}).get("cadela/operation_id")
        assert operation_id and re.fullmatch(r"[a-f0-9]{32}", operation_id), pending
        recent = client.call("list_recent_operations", limit=8)["operations"]
        assert any(
            item["operation_id"] == operation_id
            and item["command"] == "run_python"
            and item["state"] == "running"
            for item in recent
        ), recent
        assert (
            client.call("inspect_operation", operation_id=operation_id)["state"]
            == "running"
        )
    finally:
        release.touch()
    deadline = monotonic() + 10
    while True:
        recovered = client.call("inspect_operation", operation_id=operation_id)
        if recovered["state"] != "running" or monotonic() >= deadline:
            break
        sleep(0.05)
    assert recovered["state"] == "succeeded", recovered
    assert recovered["result"]["result"]["object_id"] == "ScriptBox", recovered
    objects = client.call("list_objects", **doc)["objects"]
    assert sum(obj["object_id"] == "ScriptBox" for obj in objects) == 1, objects
    client.call(
        "save_document_as", **doc, path=str(directory / "Embedded Python.FCStd")
    )
    close_document(client, doc["document_id"])
