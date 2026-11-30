"""Compatibility import for learning_services.library."""

import sys
from learning_services import library as _implementation

sys.modules[__name__] = _implementation
