"""Compatibility import for learning_core.planner."""

import sys
from learning_core import planner as _implementation

sys.modules[__name__] = _implementation
