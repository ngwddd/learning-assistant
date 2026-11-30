"""Compatibility import for learning_services.course."""

import sys
from learning_services import course as _implementation

sys.modules[__name__] = _implementation
