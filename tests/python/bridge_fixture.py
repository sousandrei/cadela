import sys
import unittest
from functools import cache
from importlib import import_module
from types import ModuleType
from unittest.mock import Mock, patch


@cache
def load_bridge() -> ModuleType:
    core = ModuleType("PySide6.QtCore")
    core.__dict__.update(QCoreApplication=Mock(), QTimer=Mock())
    network = ModuleType("PySide6.QtNetwork")
    network.__dict__.update(QLocalServer=Mock(), QLocalSocket=Mock())
    with patch.dict(
        sys.modules,
        {
            "FreeCAD": Mock(),
            "FreeCADGui": Mock(),
            core.__name__: core,
            network.__name__: network,
        },
    ):
        return import_module("addon.freecad.cadela.bridge")


class BridgeTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bridge_module = load_bridge()
