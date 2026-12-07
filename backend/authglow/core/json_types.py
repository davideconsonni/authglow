"""Aliases for JSON-shaped payloads (CLEAN-19).

Claims, audit metadata, API bodies and persisted JSON records all have
the same shape: a mapping whose values vary by payload. ``Any`` is
confined to this module instead of being repeated in every annotation;
``JsonDict`` is deliberately interchangeable with ``Dict[str, Any]`` so
existing call sites keep working unchanged.
"""

from typing import Any, Dict

JsonDict = Dict[str, Any]
