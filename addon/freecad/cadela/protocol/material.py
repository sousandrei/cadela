from dataclasses import dataclass
from re import fullmatch

from .arguments import CommandError, nonempty_string, request_parser
from .objects import ObjectTarget


@dataclass(frozen=True)
class ListMaterials:
    query: str | None = None
    offset: int = 0
    limit: int = 20


@dataclass(frozen=True)
class AssignMaterial(ObjectTarget):
    material_uuid: str
    apply_appearance: bool = False


class InspectMaterial(ObjectTarget):
    pass


def _uuid(value: object) -> str:
    name = nonempty_string(value, "material_uuid")
    if fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", name) is None:
        raise CommandError("invalid_arguments", "Use a hyphenated material UUID.")
    return name.lower()


Request = ListMaterials | AssignMaterial | InspectMaterial
PARSERS = {
    "list_materials": request_parser(ListMaterials),
    "assign_material": request_parser(AssignMaterial, material_uuid=_uuid),
    "inspect_material": request_parser(InspectMaterial),
}
