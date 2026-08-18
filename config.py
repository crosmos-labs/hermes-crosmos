"""Configuration for the flat Hermes Crosmos memory plugin."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api.crosmos.dev"
DEFAULT_SPACE_NAME = "hermes-agent"
DEFAULT_VISIBILITY = "private"
VALID_VISIBILITIES = frozenset({"private", "org"})


@dataclass(frozen=True)
class CrosmosConfig:
    api_url: str = DEFAULT_BASE_URL
    space_name: str = DEFAULT_SPACE_NAME
    visibility: str = DEFAULT_VISIBILITY

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def normalize_api_url(value: Any) -> str:
    """Return the host/root URL expected by the generated SDK."""
    normalized = str(value or DEFAULT_BASE_URL).strip().rstrip("/")
    if normalized.endswith("/api/v1"):
        normalized = normalized[: -len("/api/v1")]
    return normalized or DEFAULT_BASE_URL


def load_config(hermes_home: str | Path) -> CrosmosConfig:
    """Load behavioral settings from ``$HERMES_HOME/crosmos.json``.

    Credentials deliberately do not live here. Hermes resolves
    ``CROSMOS_API_KEY`` through its profile-aware secret scope.
    """
    path = Path(hermes_home) / "crosmos.json"
    raw: dict[str, Any] = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw = loaded
        except Exception:
            logger.warning("Could not parse Crosmos config at %s", path, exc_info=True)

    visibility = str(raw.get("visibility") or DEFAULT_VISIBILITY).strip().lower()
    if visibility not in VALID_VISIBILITIES:
        logger.warning(
            "Unknown Crosmos visibility %r; falling back to %s",
            visibility,
            DEFAULT_VISIBILITY,
        )
        visibility = DEFAULT_VISIBILITY

    return CrosmosConfig(
        # ``base_url`` was used by pre-0.2 versions of this plugin. Continue
        # reading it so upgrades do not silently switch an existing endpoint.
        api_url=normalize_api_url(raw.get("api_url") or raw.get("base_url")),
        space_name=str(raw.get("space_name") or DEFAULT_SPACE_NAME).strip()
        or DEFAULT_SPACE_NAME,
        visibility=visibility,
    )
