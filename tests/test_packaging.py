from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

from hermes_crosmos.provider import CrosmosMemoryProvider


class SimpleCollector:
    def __init__(self):
        self.provider = None

    def register_memory_provider(self, provider):
        self.provider = provider


def test_repository_root_supports_hermes_directory_install():
    project_root = Path(__file__).resolve().parents[1]
    parent_name = "_hermes_user_memory"
    module_name = f"{parent_name}.crosmos"

    parent = types.ModuleType(parent_name)
    parent.__path__ = []
    sys.modules[parent_name] = parent
    try:
        spec = importlib.util.spec_from_file_location(
            module_name,
            project_root / "__init__.py",
            submodule_search_locations=[str(project_root)],
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)

        assert f"{module_name}.provider" not in sys.modules

        collector = SimpleCollector()
        module.register(collector)
        assert f"{module_name}.provider" in sys.modules
        from agent.memory_provider import MemoryProvider

        assert isinstance(collector.provider, MemoryProvider)
        assert collector.provider.name == "crosmos"
    finally:
        for loaded_name in list(sys.modules):
            if loaded_name == parent_name or loaded_name.startswith(f"{parent_name}."):
                sys.modules.pop(loaded_name, None)


def test_repository_has_flat_provider_layout():
    project_root = Path(__file__).resolve().parents[1]

    for filename in (
        "provider.py",
        "config.py",
        "tools.py",
        "schemas.py",
        "security.py",
    ):
        assert (project_root / filename).is_file()
    assert not (project_root / "hermes_crosmos").exists()


def test_repository_ignores_profile_secrets_and_local_config():
    project_root = Path(__file__).resolve().parents[1]
    ignore_rules = (
        (project_root / ".gitignore").read_text(encoding="utf-8").splitlines()
    )

    assert ".env" in ignore_rules
    assert ".env.*" in ignore_rules
    assert "crosmos.json" in ignore_rules
