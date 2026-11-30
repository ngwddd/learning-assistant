"""Compatibility import for learning_core.lessons."""

import sys
from learning_core import lessons as _implementation

sys.modules[__name__] = _implementation
