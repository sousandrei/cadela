from __future__ import annotations

import json
from typing import TypedDict

from . import cam
from .interchange import _export_file
from .protocol import cam as requests


class AssetPage(TypedDict):
    asset_ids: list[str]
    next_offset: int | None


class ToolFile(TypedDict):
    path: str
    size_bytes: int


def list_assets(args: requests.ListCamToolAssets) -> AssetPage:
    from Path.Tool.camassets import cam_assets

    kind = {"toolbit": "toolbit", "shape": "toolbitshape", "library": "toolbitlibrary"}[
        args.kind
    ]
    limit = min(100, max(1, args.limit))
    assets = cam_assets.list_assets(
        asset_type=kind, store=args.store, offset=args.offset, limit=limit + 1
    )
    return {
        "asset_ids": [asset.asset_id for asset in assets[:limit]],
        "next_offset": args.offset + limit if len(assets) > limit else None,
    }


def export_tool(args: requests.ExportCamToolBit) -> ToolFile:
    job = cam._job(args)
    controller = cam._member(job.Tools, args.tool_id, "tool")
    with _export_file(args.path, (".fctb",)) as (staged, path):
        staged.write_text(
            json.dumps(controller.Tool.Proxy.to_dict(), indent=2) + "\n",
            encoding="utf-8",
        )
    return {"path": str(path), "size_bytes": path.stat().st_size}
