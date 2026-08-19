from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(ctx: Any) -> None:
    """Register Crosmos with Hermes's exclusive memory-provider loader."""
    from .provider import CrosmosMemoryProvider

    ctx.register_memory_provider(CrosmosMemoryProvider())
