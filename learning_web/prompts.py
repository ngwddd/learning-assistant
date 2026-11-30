"""Compatibility import for learning_ai.prompts."""

import sys
from learning_ai import prompts as _implementation

sys.modules[__name__] = _implementation
