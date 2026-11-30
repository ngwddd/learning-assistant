"""Compatibility import for learning_core.path_compiler."""

import sys
from learning_core import path_compiler as _implementation

sys.modules[__name__] = _implementation
