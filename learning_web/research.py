"""Compatibility import for learning_ai.research."""

import sys
from learning_ai import research as _implementation

sys.modules[__name__] = _implementation
