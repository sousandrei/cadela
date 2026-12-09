try:
    from PySide6.QtCore import QTimer
except ImportError:
    from PySide2.QtCore import QTimer

from .bridge import start

QTimer.singleShot(0, start)
