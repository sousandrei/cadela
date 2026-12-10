from pathlib import Path

from .client import Client, close_document


def document_workflow(client: Client, directory: Path) -> None:
    first = client.call("create_document", label="History A")["document_id"]
    second = client.call("create_document", label="History B")["document_id"]
    for document_id in (first, second):
        client.call(
            "create_box", document_id=document_id, length_mm=3, width_mm=4, height_mm=5
        )
    assert client.call("get_document")["document_id"] == second
    initial = client.call("get_document", document_id=first)
    assert initial["modified"] and initial["undo_count"] > 0, initial
    unchanged = client.call("list_objects", document_id=second)

    undone = client.call("undo_document", document_id=first)
    assert undone["undo_count"] == initial["undo_count"] - 1, undone
    assert undone["redo_count"] == initial["redo_count"] + 1, undone
    assert client.call("list_objects", document_id=first)["objects"] == []
    assert client.call("get_document")["document_id"] == second

    redone = client.call("redo_document", document_id=first)
    assert redone["undo_count"] == initial["undo_count"], redone
    assert redone["redo_count"] == initial["redo_count"], redone
    assert len(client.call("list_objects", document_id=first)["objects"]) == 1
    assert client.call("list_objects", document_id=second) == unchanged

    activated = client.call("activate_document", document_id=first)
    assert activated["active"] and client.call("get_document")["document_id"] == first
    client.call(
        "save_document_as", document_id=first, path=str(directory / "History A.FCStd")
    )
    assert client.call("get_document", document_id=first)["modified"] is False
    assert client.call("undo_document", document_id=first)["modified"] is True
    client.call("redo_document", document_id=first)
    client.call("save_document", document_id=first)
    close_document(client, first)
    assert client.call("list_objects", document_id=second) == unchanged
    first_path = str(directory / "History A.FCStd")
    reopened = client.call("open_document", path=first_path)["document_id"]
    client.call(
        "create_box", document_id=reopened, length_mm=9, width_mm=9, height_mm=9
    )
    assert client.call("get_document", document_id=reopened)["modified"]
    closed = client.call("discard_document", document_id=reopened)
    assert closed == {"document_id": reopened, "state": "closed"}, closed
    assert client.call("get_document", document_id=second)["modified"]
    assert client.call("list_objects", document_id=second) == unchanged
    reopened = client.call("open_document", path=first_path)["document_id"]
    assert len(client.call("list_objects", document_id=reopened)["objects"]) == 1
    close_document(client, reopened)
    client.call(
        "save_document_as", document_id=second, path=str(directory / "History B.FCStd")
    )
    close_document(client, second)
