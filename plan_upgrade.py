"""Compatibility import for learning_core.plan_upgrade."""

import sys
from learning_core import plan_upgrade as _implementation

sys.modules[__name__] = _implementation
