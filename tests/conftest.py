"""Hermes contract and flat-plugin bootstrap for tests."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import types
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Narrow stubs keep the standalone test environment independent of a full
# Hermes checkout while preserving the provider contract used by the plugin.
agent_package = types.ModuleType("agent")
agent_package.__path__ = []  # type: ignore[attr-defined]

memory_module = types.ModuleType("agent.memory_provider")


class MemoryProvider:
    pass


@dataclass(frozen=True)
class RecallStatus:
    provider_label: str
    count: int
    glyph: str = "🧠"


memory_module.MemoryProvider = MemoryProvider
memory_module.RecallStatus = RecallStatus

secret_module = types.ModuleType("agent.secret_scope")
secret_module.get_secret = lambda name, default=None: os.environ.get(name, default)
secret_module.load_env_file = lambda _path: {}

constants_module = types.ModuleType("hermes_constants")
constants_module.get_hermes_home = lambda: PROJECT_ROOT / ".test-hermes-home"

utils_module = types.ModuleType("utils")


def atomic_json_write(path, payload, mode=0o600):
    path = Path(path)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    path.chmod(mode)


utils_module.atomic_json_write = atomic_json_write

sys.modules.update(
    {
        "agent": agent_package,
        "agent.memory_provider": memory_module,
        "agent.secret_scope": secret_module,
        "hermes_constants": constants_module,
        "utils": utils_module,
    }
)

# The repository directory contains a hyphen, so load its root package under a
# stable synthetic name. This is the same package-style loading Hermes uses for
# user-installed directory plugins and keeps relative imports honest.
plugin_spec = importlib.util.spec_from_file_location(
    "hermes_crosmos",
    PROJECT_ROOT / "__init__.py",
    submodule_search_locations=[str(PROJECT_ROOT)],
)
assert plugin_spec is not None and plugin_spec.loader is not None
plugin_module = importlib.util.module_from_spec(plugin_spec)
sys.modules["hermes_crosmos"] = plugin_module
plugin_spec.loader.exec_module(plugin_module)
