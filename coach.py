"""Compatibility import for learning_core.coach."""

import sys
from learning_core import coach as _implementation

sys.modules[__name__] = _implementation
