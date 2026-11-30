"""Compatibility import for learning_ai.provider."""

import sys
from learning_ai import provider as _implementation

sys.modules[__name__] = _implementation
