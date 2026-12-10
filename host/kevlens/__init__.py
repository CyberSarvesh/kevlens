"""kevlens: timing tests for QNX 8.0.

Reads traces exported by ``kevlens-export`` (schema ``kevlens.events/1``),
checks them against timing contracts and explains what went wrong.
"""

__version__ = "0.1.0"

#: Trace schema this version of the analyser understands.
SCHEMA = "kevlens.events/1"
