"""Compatibility import for storage.model_records."""

import sys
from storage import model_records as _implementation

sys.modules[__name__] = _implementation
