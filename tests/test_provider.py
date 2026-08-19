from __future__ import annotations

import json
import sys
import types
from types import SimpleNamespace

import pytest

from hermes_crosmos.provider import CrosmosMemoryProvider


class FakeModel(SimpleNamespace):
    def to_dict(self):
        return dict(vars(self))


class FakeSpaces:
    def __init__(self, existing=None):
        self.existing = list(existing or [])
        self.list_calls = []
        self.create_calls = []

    def list(self, **kwargs):
        self.list_calls.append(kwargs)
        return SimpleNamespace(spaces=list(self.existing))

    def create(self, **kwargs):
        self.create_calls.append(kwargs)
        created = SimpleNamespace(id="space-created")
        self.existing.append(created)
        return created


class FakeSearch:
    def __init__(self):
        self.calls = []

    def hybrid(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            candidates=[
                FakeModel(
                    memory_id="memory-1",
                    content="The user prefers ramen.",
                    memory_type="semantic",
                    score=0.91,
                    source="User said they love ramen.",
                    event_time=None,
                    owner_name=None,
                )
            ]
        )


class FakeConversations:
    def __init__(self):
        self.calls = []
        self.failures_remaining = 0

    def ingest(self, **kwargs):
        self.calls.append(kwargs)
        if self.failures_remaining:
            self.failures_remaining -= 1
            raise RuntimeError("temporary ingest failure")
        return FakeModel(
            status="pending",
            job_id="job-1",
            source_id="source-1",
        )


class FakeMemories:
    def __init__(self):
        self.delete_calls = []

    def delete(self, memory_id, **kwargs):
        self.delete_calls.append((memory_id, kwargs))


class FakeClient:
    def __init__(self, spaces=None):
        self.spaces = FakeSpaces(spaces)
        self.search = FakeSearch()
        self.conversations = FakeConversations()
        self.memories = FakeMemories()
        self.closed = False

    def close(self):
        self.closed = True


def initialized_provider(tmp_path, monkeypatch, *, spaces=None):
    fake = FakeClient(spaces)
    provider = CrosmosMemoryProvider()
    monkeypatch.setattr("hermes_crosmos.provider.get_secret", lambda *_: "csk_test")
    monkeypatch.setattr(provider, "_create_client", lambda: fake)
    provider.initialize(
        "session-1",
        hermes_home=str(tmp_path),
        platform="cli",
        agent_identity="coder",
        agent_context="primary",
    )
    return provider, fake


def test_initialize_creates_missing_default_space(tmp_path, monkeypatch):
    provider, client = initialized_provider(tmp_path, monkeypatch)

    assert provider._space_id == "space-created"
    assert client.spaces.list_calls == [{"name": "hermes-agent"}]
    assert client.spaces.create_calls[0]["name"] == "hermes-agent"
    assert client.spaces.create_calls[0]["meta"]["agent_identity"] == "coder"


def test_prefetch_returns_plain_context_and_recall_status(tmp_path, monkeypatch):
    provider, client = initialized_provider(
        tmp_path,
        monkeypatch,
        spaces=[SimpleNamespace(id="space-existing")],
    )

    context = provider.prefetch("What food does the user prefer?")
    status = provider.recall_status()

    assert context == (
        "## Crosmos Memory\n"
        "- The user prefers ramen. [memory_id: memory-1]"
    )
    assert "<memory-context>" not in context
    assert status is not None
    assert status.provider_label == "Crosmos"
    assert status.count == 1
    assert client.search.calls[0]["space_id"] == "space-existing"
    assert client.search.calls[0]["recall_id"]


def test_sync_turn_ingests_each_completed_turn_and_tracks_active_session(
    tmp_path, monkeypatch
):
    provider, client = initialized_provider(
        tmp_path,
        monkeypatch,
        spaces=[SimpleNamespace(id="space-existing")],
    )

    provider.on_session_switch("session-2")
    provider.sync_turn(
        "I switched my editor to Helix.",
        "I will remember that you now use Helix.",
    )

    assert len(client.conversations.calls) == 1
    payload = client.conversations.calls[0]
    assert payload["session_id"] == "session-2"
    assert payload["visibility"] == "private"
    assert payload["messages"][0]["role"] == "user"
    assert len(payload["messages"]) == 2
    assert payload["meta"]["turn_count"] == "1"
    assert payload["meta"]["message_count"] == "2"
    assert payload["meta"]["platform"] == "cli"
    assert payload["meta"]["session_id"] == "session-2"


def test_session_end_retries_a_failed_turn(tmp_path, monkeypatch):
    provider, client = initialized_provider(
        tmp_path,
        monkeypatch,
        spaces=[SimpleNamespace(id="space-existing")],
    )

    client.conversations.failures_remaining = 1
    with pytest.raises(RuntimeError, match="temporary ingest failure"):
        provider.sync_turn(
            "The user moved their standup to ten.",
            "I will remember the updated standup time.",
        )

    assert len(provider._pending_turns["session-1"]) == 1

    provider.on_session_end(
        [
            {"role": "user", "content": "The user moved their standup to ten."},
            {
                "role": "assistant",
                "content": "I will remember the updated standup time.",
            },
        ]
    )

    assert len(client.conversations.calls) == 2
    payload = client.conversations.calls[1]
    assert len(payload["messages"]) == 2
    assert payload["meta"]["turn_count"] == "1"
    assert payload["session_id"] == "session-1"
    assert "session-1" not in provider._pending_turns


def test_session_end_does_not_reingest_an_already_flushed_batch(
    tmp_path, monkeypatch
):
    provider, client = initialized_provider(
        tmp_path,
        monkeypatch,
        spaces=[SimpleNamespace(id="space-existing")],
    )

    provider.sync_turn("The first useful user message.", "The first useful reply.")
    provider.sync_turn("The second useful user message.", "The second useful reply.")
    assert len(client.conversations.calls) == 2

    provider.on_session_end(
        [
            {"role": "user", "content": "The first useful user message."},
            {"role": "assistant", "content": "The first useful reply."},
            {"role": "user", "content": "The second useful user message."},
            {"role": "assistant", "content": "The second useful reply."},
        ]
    )

    assert len(client.conversations.calls) == 2


def test_session_switch_flushes_old_session_without_mixing_new_turns(
    tmp_path, monkeypatch
):
    provider, client = initialized_provider(
        tmp_path,
        monkeypatch,
        spaces=[SimpleNamespace(id="space-existing")],
    )

    client.conversations.failures_remaining = 1
    with pytest.raises(RuntimeError, match="temporary ingest failure"):
        provider.sync_turn(
            "An unfinished old-session turn.",
            "The old-session reply.",
        )
    provider.on_session_switch("session-2")
    provider.sync_turn("An unfinished new-session turn.", "The new-session reply.")
    provider.on_session_end([])

    assert [call["session_id"] for call in client.conversations.calls] == [
        "session-1",
        "session-1",
        "session-2",
    ]
    assert all(len(call["messages"]) == 2 for call in client.conversations.calls)


def test_manual_tools_use_generated_sdk_resources(tmp_path, monkeypatch):
    provider, client = initialized_provider(
        tmp_path,
        monkeypatch,
        spaces=[SimpleNamespace(id="space-existing")],
    )

    remember = json.loads(
        provider.handle_tool_call(
            "crosmos_remember",
            {"content": "The user prefers dark mode."},
        )
    )
    recall = json.loads(
        provider.handle_tool_call(
            "crosmos_recall",
            {"query": "interface preferences", "limit": 3},
        )
    )
    forgotten = json.loads(
        provider.handle_tool_call(
            "crosmos_forget",
            {"memory_id": "memory-1"},
        )
    )

    assert remember["job_id"] == "job-1"
    assert remember["source_id"] == "source-1"
    assert recall["count"] == 1
    assert forgotten == {"status": "forgotten", "memory_id": "memory-1"}
    assert client.memories.delete_calls == [
        ("memory-1", {"space_id": "space-existing"})
    ]


def test_save_config_keeps_secrets_out_of_json(tmp_path):
    provider = CrosmosMemoryProvider()
    provider.save_config(
        {
            "api_key": "csk_must_not_be_written",
            "api_url": "https://example.test/api/v1/",
            "space_name": "personal",
            "visibility": "org",
        },
        str(tmp_path),
    )

    saved = json.loads((tmp_path / "crosmos.json").read_text(encoding="utf-8"))
    assert saved == {
        "api_url": "https://example.test",
        "space_name": "personal",
        "visibility": "org",
    }
    assert (tmp_path / "crosmos.json").stat().st_mode & 0o777 == 0o600


def test_legacy_base_url_is_migrated_to_api_url(tmp_path):
    (tmp_path / "crosmos.json").write_text(
        json.dumps(
            {
                "base_url": "https://legacy.example/api/v1",
                "space_name": "legacy-space",
            }
        ),
        encoding="utf-8",
    )
    provider = CrosmosMemoryProvider()

    provider.save_config(
        {
            "api_url": "https://new.example/api/v1",
            "space_name": "legacy-space",
            "visibility": "private",
        },
        str(tmp_path),
    )

    saved = json.loads((tmp_path / "crosmos.json").read_text(encoding="utf-8"))
    assert saved["api_url"] == "https://new.example"
    assert "base_url" not in saved


def _install_setup_stubs(
    monkeypatch,
    *,
    prompt,
    select,
    saved_hermes_configs,
    env_writes,
):
    config_module = types.ModuleType("hermes_cli.config")
    config_module.save_config = lambda value: saved_hermes_configs.append(
        json.loads(json.dumps(value))
    )

    setup_module = types.ModuleType("hermes_cli.memory_setup")
    setup_module._CANCELLED = -1
    setup_module._prompt = prompt
    setup_module._curses_select = select
    setup_module._print_cancelled_setup = lambda: None

    def write_env(path, values):
        env_writes.append(dict(values))
        path.write_text(
            "".join(f"{key}={value}\n" for key, value in values.items()),
            encoding="utf-8",
        )
        path.chmod(0o600)

    setup_module._write_env_vars = write_env
    monkeypatch.setitem(sys.modules, "hermes_cli.config", config_module)
    monkeypatch.setitem(sys.modules, "hermes_cli.memory_setup", setup_module)


def test_post_setup_configures_credentials_space_and_visibility(tmp_path, monkeypatch):
    saved_hermes_configs = []
    env_writes = []
    answers = {
        "Crosmos API key": "csk_new",
        "Crosmos API URL": "https://custom.example/api/v1/",
        "Default Crosmos space": "team-memory",
    }

    def prompt(label, default=None, secret=False):
        del secret
        return answers.get(label, default or "")

    _install_setup_stubs(
        monkeypatch,
        prompt=prompt,
        select=lambda *args, **kwargs: 1,
        saved_hermes_configs=saved_hermes_configs,
        env_writes=env_writes,
    )
    monkeypatch.setattr("hermes_crosmos.provider.get_secret", lambda *_: "")
    provider = CrosmosMemoryProvider()
    hermes_config = {"memory": {"memory_enabled": True}}

    provider.post_setup(str(tmp_path), hermes_config)

    assert json.loads((tmp_path / "crosmos.json").read_text(encoding="utf-8")) == {
        "api_url": "https://custom.example",
        "space_name": "team-memory",
        "visibility": "org",
    }
    assert (tmp_path / ".env").read_text(encoding="utf-8") == (
        "CROSMOS_API_KEY=csk_new\n"
    )
    assert (tmp_path / ".env").stat().st_mode & 0o777 == 0o600
    assert env_writes == [{"CROSMOS_API_KEY": "csk_new"}]
    assert saved_hermes_configs == [
        {"memory": {"memory_enabled": True, "provider": "crosmos"}}
    ]


def test_post_setup_reconfiguration_keeps_existing_api_key(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(
        "CROSMOS_API_KEY=csk_existing\n",
        encoding="utf-8",
    )
    (tmp_path / "crosmos.json").write_text(
        json.dumps(
            {
                "api_url": "https://old.example",
                "space_name": "old-space",
                "visibility": "org",
            }
        ),
        encoding="utf-8",
    )
    saved_hermes_configs = []
    env_writes = []
    prompt_labels = []

    def prompt(label, default=None, secret=False):
        del secret
        prompt_labels.append(label)
        if label.startswith("Crosmos API key"):
            return ""
        if label == "Default Crosmos space":
            return "new-space"
        return default or ""

    _install_setup_stubs(
        monkeypatch,
        prompt=prompt,
        select=lambda *args, **kwargs: 0,
        saved_hermes_configs=saved_hermes_configs,
        env_writes=env_writes,
    )
    monkeypatch.setattr(
        "hermes_crosmos.provider.get_secret", lambda *_: "csk_existing"
    )
    provider = CrosmosMemoryProvider()

    provider.post_setup(str(tmp_path), {})

    assert (tmp_path / ".env").read_text(encoding="utf-8") == (
        "CROSMOS_API_KEY=csk_existing\n"
    )
    assert env_writes == []
    saved = json.loads((tmp_path / "crosmos.json").read_text(encoding="utf-8"))
    assert saved == {
        "api_url": "https://old.example",
        "space_name": "new-space",
        "visibility": "private",
    }
    assert prompt_labels[0] == "Crosmos API key (configured, blank to keep)"
    assert "existing" not in prompt_labels[0]
    assert saved_hermes_configs == [{"memory": {"provider": "crosmos"}}]


def test_post_setup_cancel_does_not_write_any_configuration(tmp_path, monkeypatch):
    saved_hermes_configs = []
    env_writes = []

    def prompt(label, default=None, secret=False):
        del secret
        if label == "Crosmos API key":
            return "csk_not_saved"
        return default or ""

    _install_setup_stubs(
        monkeypatch,
        prompt=prompt,
        select=lambda *args, **kwargs: -1,
        saved_hermes_configs=saved_hermes_configs,
        env_writes=env_writes,
    )
    monkeypatch.setattr("hermes_crosmos.provider.get_secret", lambda *_: "")
    provider = CrosmosMemoryProvider()

    provider.post_setup(str(tmp_path), {})

    assert not (tmp_path / ".env").exists()
    assert not (tmp_path / "crosmos.json").exists()
    assert saved_hermes_configs == []
    assert env_writes == []


def test_shutdown_closes_sdk_client(tmp_path, monkeypatch):
    provider, client = initialized_provider(
        tmp_path,
        monkeypatch,
        spaces=[SimpleNamespace(id="space-existing")],
    )

    provider.shutdown()

    assert client.closed is True
    assert provider._client is None


def test_shutdown_retries_a_failed_turn_before_closing(tmp_path, monkeypatch):
    provider, client = initialized_provider(
        tmp_path,
        monkeypatch,
        spaces=[SimpleNamespace(id="space-existing")],
    )
    client.conversations.failures_remaining = 1
    with pytest.raises(RuntimeError, match="temporary ingest failure"):
        provider.sync_turn(
            "A final useful user message.",
            "A final useful response.",
        )

    provider.shutdown()

    assert len(client.conversations.calls) == 2
    assert client.conversations.calls[1]["session_id"] == "session-1"
    assert len(client.conversations.calls[1]["messages"]) == 2
    assert client.closed is True
