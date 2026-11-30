"""Compatibility import for learning_contracts.results."""

import sys
from learning_contracts import results as _implementation

sys.modules[__name__] = _implementation
