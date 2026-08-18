"""Crosmos persistent-context provider for Hermes Agent."""

from __future__ import annotations

try:
    from .provider import CrosmosMemoryProvider
except ImportError:  # Direct import by test runners from a hyphenated repo.
    from provider import CrosmosMemoryProvider

__all__ = ["CrosmosMemoryProvider", "register"]


def register(ctx) -> None:
    """Register Crosmos with Hermes's exclusive memory-provider loader."""
    ctx.register_memory_provider(CrosmosMemoryProvider())
