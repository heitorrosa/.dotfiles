"""Harness-v2 orchestrator sidecar (stdlib only).

The sidecar is a detached Windows process that owns orchestrator state for a
board root and exposes a tiny authenticated HTTP API. Nothing here imports the
OpenCode plugins or the board.
"""

__version__ = "0.1.0"
