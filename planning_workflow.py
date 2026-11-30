"""Compatibility import for learning_core.planning_workflow."""

import sys
from learning_core import planning_workflow as _implementation

sys.modules[__name__] = _implementation
