"""Hermes ``MemoryProvider`` implementation backed by the Crosmos SDK."""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from agent.memory_provider import MemoryProvider
from agent.secret_scope import get_secret

try:
    from agent.memory_provider import RecallStatus
except ImportError:
    # Hermes <0.20.2 has the same provider lifecycle but no deterministic
    # recall-status UI type. Keep the provider loadable there; older managers
    # simply never call recall_status().
    @dataclass(frozen=True)
    class RecallStatus:  # type: ignore[no-redef]
        provider_label: str
        count: int
        glyph: str = "🧠"

try:
    from . import schemas, tools
    from .config import (
        DEFAULT_BASE_URL,
        DEFAULT_SPACE_NAME,
        DEFAULT_VISIBILITY,
        VALID_VISIBILITIES,
        CrosmosConfig,
        load_config,
        normalize_api_url,
    )
except ImportError:  # Direct import by test runners from a hyphenated repo.
    import schemas
    import tools
    from config import (
        DEFAULT_BASE_URL,
        DEFAULT_SPACE_NAME,
        DEFAULT_VISIBILITY,
        VALID_VISIBILITIES,
        CrosmosConfig,
        load_config,
        normalize_api_url,
    )

if TYPE_CHECKING:
    from crosmos import Crosmos

logger = logging.getLogger(__name__)

_API_TIMEOUT_SECONDS = 30.0
_API_MAX_RETRIES = 2
_INGEST_EVERY_TURNS = 1
_MIN_USER_LENGTH = 10
_MIN_ASSISTANT_LENGTH = 10
_MEMORY_FENCE_RE = re.compile(r"</?\s*memory-context\s*>", re.IGNORECASE)


def _clean_content(value: Any) -> str:
    """Remove provider fence tokens before persisting or reinjecting text."""
    return _MEMORY_FENCE_RE.sub("", str(value or "")).strip()


def _atomic_json_write(path: Path, payload: dict[str, Any]) -> None:
    """Atomically write a private JSON config using only the standard library."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_name = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_name = temporary.name
            json.dump(payload, temporary, indent=2)
            temporary.write("\n")
            temporary.flush()
            os.fsync(temporary.fileno())
        os.chmod(temporary_name, 0o600)
        os.replace(temporary_name, path)
    finally:
        if temporary_name:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass


class CrosmosMemoryProvider(MemoryProvider):
    """Persistent Hermes memory using Crosmos hybrid recall and ingestion."""

    def __init__(self) -> None:
        self._client: Optional["Crosmos"] = None
        self._config = CrosmosConfig()
        self._api_key = ""
        self._space_id = ""
        self._space_id_cache: dict[str, str] = {}
        self._session_id = ""
        self._hermes_home = ""
        self._platform = "cli"
        self._agent_identity = "default"
        self._write_enabled = True
        self._last_recall_count = 0
        self._pending_turns: dict[str, list[tuple[str, str]]] = {}

    @property
    def name(self) -> str:
        return "crosmos"

    def is_available(self) -> bool:
        return bool(get_secret("CROSMOS_API_KEY", "")) and (
            importlib.util.find_spec("crosmos") is not None
        )

    def unavailable_reason(self) -> str:
        if importlib.util.find_spec("crosmos") is None:
            return "Install the provider dependencies with `hermes plugins update crosmos`."
        if not get_secret("CROSMOS_API_KEY", ""):
            return "Set CROSMOS_API_KEY with `hermes memory setup crosmos`."
        return ""

    def get_config_schema(self) -> list[dict[str, Any]]:
        return [
            {
                "key": "api_key",
                "description": "Crosmos API key",
                "secret": True,
                "required": True,
                "env_var": "CROSMOS_API_KEY",
                "url": "https://console.crosmos.dev",
            },
            {
                "key": "space_name",
                "description": "Default Crosmos memory space",
                "default": DEFAULT_SPACE_NAME,
            },
            {
                "key": "api_url",
                "description": "Crosmos API base URL",
                "default": DEFAULT_BASE_URL,
            },
            {
                "key": "visibility",
                "description": "Visibility for newly ingested memories",
                "default": DEFAULT_VISIBILITY,
                "choices": ["private", "org"],
            },
        ]

    def post_setup(self, hermes_home: str, config: dict[str, Any]) -> None:
        """Run Crosmos's interactive setup when selected from Hermes CLI."""
        from hermes_cli.config import save_config as save_hermes_config
        from hermes_cli.memory_setup import (
            _CANCELLED,
            _curses_select,
            _print_cancelled_setup,
            _prompt,
            _write_env_vars,
        )

        home = Path(hermes_home)
        current = load_config(home)

        print("\n  Configuring Crosmos memory:\n")
        print("  Get your API key at https://console.crosmos.dev\n")

        # Setup can run before Hermes has loaded the profile's .env into a
        # secret scope. Read it without mutating os.environ so reconfiguration
        # still offers the expected "blank to keep" behavior.
        try:
            existing_key = get_secret("CROSMOS_API_KEY", "") or ""
        except Exception:
            existing_key = ""
        if not existing_key:
            try:
                from agent.secret_scope import load_env_file

                existing_key = load_env_file(home / ".env").get(
                    "CROSMOS_API_KEY", ""
                )
            except Exception:
                existing_key = ""

        if existing_key:
            masked = f"...{existing_key[-4:]}" if len(existing_key) > 4 else "set"
            entered_key = _prompt(
                f"Crosmos API key (current: {masked}, blank to keep)",
                secret=True,
            ).strip()
        else:
            entered_key = _prompt("Crosmos API key", secret=True).strip()

        api_key = entered_key or existing_key
        if not api_key:
            print("\n  A Crosmos API key is required. No changes saved.\n")
            return

        api_url = normalize_api_url(
            _prompt("Crosmos API URL", default=current.api_url)
        )
        space_name = _prompt(
            "Default Crosmos space", default=current.space_name
        ).strip()
        if not space_name:
            print("\n  A Crosmos space name is required. No changes saved.\n")
            return

        visibility_choices = ["private", "org"]
        visibility_items = [
            ("private", "Only memories owned by this principal"),
            ("org", "Memories visible to authorized organization members"),
        ]
        current_visibility_index = visibility_choices.index(current.visibility)
        selected_visibility = _curses_select(
            "  Visibility for newly ingested memories",
            visibility_items,
            default=current_visibility_index,
            cancel_returns=_CANCELLED,
        )
        if selected_visibility == _CANCELLED:
            _print_cancelled_setup()
            return
        visibility = visibility_choices[selected_visibility]

        self.save_config(
            {
                "api_url": api_url,
                "space_name": space_name,
                "visibility": visibility,
            },
            hermes_home,
        )
        if entered_key:
            _write_env_vars(home / ".env", {"CROSMOS_API_KEY": entered_key})

        if not isinstance(config.get("memory"), dict):
            config["memory"] = {}
        config["memory"]["provider"] = self.name
        save_hermes_config(config)

        print("\n  Memory provider: crosmos")
        print("  Activation saved to config.yaml")
        print("  Provider config saved to crosmos.json")
        if entered_key:
            print("  API key saved to .env")
        print(f"  API URL: {api_url}")
        print(f"  Default space: {space_name}")
        print(f"  Visibility: {visibility}")
        print("\n  Start a new session to activate.\n")

    def save_config(self, values: dict[str, Any], hermes_home: str) -> None:
        """Persist non-secret settings in the active Hermes profile."""
        config_path = Path(hermes_home) / "crosmos.json"
        existing: dict[str, Any] = {}
        if config_path.exists():
            try:
                loaded = json.loads(config_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    existing = loaded
            except Exception:
                logger.warning("Replacing invalid Crosmos config at %s", config_path)

        visibility = str(values.get("visibility") or DEFAULT_VISIBILITY).lower()
        if visibility not in VALID_VISIBILITIES:
            raise ValueError("visibility must be 'private' or 'org'")

        existing.update(
            {
                "api_url": normalize_api_url(
                    values.get("api_url") or values.get("base_url")
                ),
                "space_name": str(values.get("space_name") or DEFAULT_SPACE_NAME).strip(),
                "visibility": visibility,
            }
        )
        existing.pop("api_key", None)
        existing.pop("base_url", None)

        _atomic_json_write(config_path, existing)

    def get_status_config(self, _config: Any = None) -> dict[str, str]:
        if not self._hermes_home:
            try:
                from hermes_constants import get_hermes_home

                hermes_home = str(get_hermes_home())
            except Exception:
                return {}
        else:
            hermes_home = self._hermes_home
        return load_config(hermes_home).to_dict()

    def initialize(self, session_id: str, **kwargs: Any) -> None:
        from hermes_constants import get_hermes_home

        self._hermes_home = kwargs.get("hermes_home") or str(get_hermes_home())
        self._session_id = session_id
        self._platform = str(kwargs.get("platform") or "cli")
        self._agent_identity = str(kwargs.get("agent_identity") or "default")
        self._write_enabled = kwargs.get("agent_context", "primary") not in {
            "cron",
            "flush",
            "subagent",
        }
        self._pending_turns = {}
        self._config = load_config(self._hermes_home)
        self._api_key = get_secret("CROSMOS_API_KEY", "") or ""

        if not self._api_key:
            logger.warning("Crosmos is configured but CROSMOS_API_KEY is missing")
            return
        if importlib.util.find_spec("crosmos") is None:
            logger.warning("Crosmos SDK is not installed")
            return

        try:
            self._client = self._create_client()
            space_id, error = self._resolve_space_id(
                self._config.space_name,
                create=True,
            )
            if space_id:
                self._space_id = space_id
            elif error:
                logger.warning("Crosmos default space is not ready: %s", error)
        except Exception:
            logger.warning("Crosmos client initialization failed", exc_info=True)
            self._client = None

    def _create_client(self) -> "Crosmos":
        from crosmos import Crosmos

        return Crosmos(
            api_key=self._api_key,
            base_url=self._config.api_url,
            timeout=_API_TIMEOUT_SECONDS,
            max_retries=_API_MAX_RETRIES,
        )

    def _space_metadata(self) -> dict[str, str]:
        return {
            "integration": "hermes-agent",
            "agent_identity": self._agent_identity,
        }

    def _write_metadata(self, session_id: str = "") -> dict[str, str]:
        metadata = self._space_metadata()
        metadata["platform"] = self._platform
        active_session_id = session_id or self._session_id
        if active_session_id:
            metadata["session_id"] = active_session_id
        return metadata

    @staticmethod
    def _exception_text(exc: Exception) -> str:
        status_code = getattr(exc, "status_code", None)
        if status_code:
            return f"HTTP {status_code}: {exc}"
        return f"{type(exc).__name__}: {exc}"

    def _resolve_space_id(
        self,
        name: str,
        *,
        create: bool = False,
    ) -> tuple[str | None, str | None]:
        name = str(name or "").strip()
        if not name:
            return None, "No Crosmos space name was configured."
        if name in self._space_id_cache:
            return self._space_id_cache[name], None
        if self._client is None:
            return None, "Crosmos client is not initialized."

        try:
            page = self._client.spaces.list(name=name)
            spaces = list(getattr(page, "spaces", page))
            if spaces:
                space_id = str(spaces[0].id)
                self._space_id_cache[name] = space_id
                return space_id, None
            if not create:
                return None, f"No Crosmos space named '{name}' exists."

            created = self._client.spaces.create(
                name=name,
                description="Persistent context for Hermes Agent",
                meta=self._space_metadata(),
            )
            space_id = str(created.id)
            self._space_id_cache[name] = space_id
            logger.info("Created Crosmos memory space %s (%s)", name, space_id)
            return space_id, None
        except Exception as exc:
            return None, self._exception_text(exc)

    def _space_id_for(self, args: dict[str, Any]) -> tuple[str | None, str | None]:
        requested = str(args.get("space_name") or "").strip()
        if requested:
            return self._resolve_space_id(requested, create=False)
        if self._space_id:
            return self._space_id, None
        space_id, error = self._resolve_space_id(self._config.space_name, create=True)
        if space_id:
            self._space_id = space_id
        return space_id, error

    def system_prompt_block(self) -> str:
        if self._client is None:
            return ""
        return (
            "# Crosmos Memory\n"
            f"Active in memory space: {self._config.space_name}.\n"
            "Relevant memories are recalled automatically and completed turns are "
            "saved automatically. Use crosmos_recall for deeper searches, "
            "crosmos_remember for an explicit durable fact, and crosmos_forget "
            "when the user asks to remove a stored memory."
        )

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        self._last_recall_count = 0
        query = str(query or "").strip()
        if self._client is None or len(query) < 5:
            return ""

        space_id, error = self._space_id_for({})
        if not space_id:
            logger.debug("Crosmos prefetch skipped: %s", error)
            return ""

        try:
            candidates = tools.search(
                self._client,
                space_id,
                query,
                limit=5,
                include_source=True,
            )
        except Exception as exc:
            logger.debug("Crosmos prefetch failed: %s", exc)
            return ""

        lines = []
        for candidate in candidates[:5]:
            content = _clean_content(candidate.get("content"))
            if not content:
                continue
            memory_id = candidate.get("memory_id")
            line = f"- {content}"
            if memory_id:
                line += f" [memory_id: {memory_id}]"
            lines.append(line)

        self._last_recall_count = len(lines)
        if not lines:
            return ""
        return "## Crosmos Memory\n" + "\n".join(lines)

    def recall_status(self) -> Optional[RecallStatus]:
        if self._last_recall_count <= 0:
            return None
        return RecallStatus(
            provider_label="Crosmos",
            count=self._last_recall_count,
            glyph="🌌",
        )

    def sync_turn(
        self,
        user_content: str,
        assistant_content: str,
        *,
        session_id: str = "",
        messages: Optional[list[dict[str, Any]]] = None,
    ) -> None:
        """Buffer and ingest each completed turn on Hermes's serialized worker."""
        del messages  # Crosmos batches completed turns without transcript replay.
        if self._client is None or not self._write_enabled:
            return

        user_content = _clean_content(user_content)
        assistant_content = _clean_content(assistant_content)
        if not user_content or not assistant_content:
            return
        if (
            len(user_content) < _MIN_USER_LENGTH
            and len(assistant_content) < _MIN_ASSISTANT_LENGTH
        ):
            return

        active_session_id = session_id or self._session_id
        pending = self._pending_turns.setdefault(active_session_id, [])
        pending.append((user_content, assistant_content))
        self._flush_pending_turns(active_session_id, force=False)

    def _flush_pending_turns(self, session_id: str, *, force: bool) -> None:
        """Ingest one completed turn, or all retryable turns at a boundary."""
        if self._client is None or not self._write_enabled:
            return
        pending = self._pending_turns.get(session_id, [])
        if not pending or (not force and len(pending) < _INGEST_EVERY_TURNS):
            return

        batch_size = len(pending) if force else _INGEST_EVERY_TURNS
        batch = pending[:batch_size]
        space_id, error = self._space_id_for({})
        if not space_id:
            logger.debug("Crosmos turn batch skipped: %s", error)
            return

        messages: list[dict[str, str]] = []
        for user_content, assistant_content in batch:
            messages.extend(
                [
                    {"role": "user", "content": user_content},
                    {"role": "assistant", "content": assistant_content},
                ]
            )
        metadata = self._write_metadata(session_id)
        metadata.update(
            {
                "type": "turn_batch",
                "turn_count": str(len(batch)),
                "message_count": str(len(messages)),
            }
        )
        tools.ingest_messages(
            self._client,
            space_id,
            messages,
            session_id=session_id,
            visibility=self._config.visibility,
            metadata=metadata,
        )

        del pending[:batch_size]
        if not pending:
            self._pending_turns.pop(session_id, None)

    def on_session_end(self, messages: list[dict[str, Any]]) -> None:
        """Flush only unsubmitted turns; the full transcript would duplicate them."""
        del messages
        try:
            self._flush_pending_turns(self._session_id, force=True)
        except Exception:
            logger.warning("Crosmos session-end flush failed", exc_info=True)

    def on_session_switch(
        self,
        new_session_id: str,
        *,
        parent_session_id: str = "",
        reset: bool = False,
        rewound: bool = False,
        **kwargs: Any,
    ) -> None:
        del parent_session_id, reset, rewound, kwargs
        old_session_id = self._session_id
        try:
            self._flush_pending_turns(old_session_id, force=True)
        except Exception:
            # Keep the old session's buffer isolated in the per-session map;
            # shutdown gets one final retry without mixing it into the new ID.
            logger.warning("Crosmos session-switch flush failed", exc_info=True)
        self._session_id = new_session_id

    def get_tool_schemas(self) -> list[dict[str, Any]]:
        return list(schemas.ALL_SCHEMAS)

    def handle_tool_call(
        self,
        tool_name: str,
        args: dict[str, Any],
        **kwargs: Any,
    ) -> str:
        del kwargs
        if self._client is None:
            return json.dumps({"error": "Crosmos is not initialized"})

        space_id, error = self._space_id_for(args)
        if not space_id:
            return json.dumps({"error": error})

        if tool_name == "crosmos_remember":
            return tools.remember(
                self._client,
                space_id,
                args,
                session_id=self._session_id,
                visibility=self._config.visibility,
                metadata=self._write_metadata(),
            )
        if tool_name == "crosmos_recall":
            return tools.recall(self._client, space_id, args)
        if tool_name == "crosmos_forget":
            return tools.forget(self._client, space_id, args)
        return json.dumps({"error": f"Unknown Crosmos memory tool: {tool_name}"})

    def shutdown(self) -> None:
        client = self._client
        if client is not None:
            for session_id in list(self._pending_turns):
                try:
                    self._flush_pending_turns(session_id, force=True)
                except Exception:
                    logger.warning(
                        "Crosmos shutdown flush failed for session %s",
                        session_id,
                        exc_info=True,
                    )
            self._client = None
            try:
                client.close()
            except Exception:
                logger.debug("Crosmos client close failed", exc_info=True)
        else:
            self._client = None
