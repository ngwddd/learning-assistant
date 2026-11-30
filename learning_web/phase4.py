"""Compatibility import for learning_services.ongoing."""

import sys
from learning_services import ongoing as _implementation

sys.modules[__name__] = _implementation
