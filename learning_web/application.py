"""Compatibility import for learning_services.application."""

import sys
from learning_services import application as _implementation

sys.modules[__name__] = _implementation
