"""Stateless helpers that translate Hermes tool calls to the Crosmos SDK."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from .security import redact_secrets

if TYPE_CHECKING:
    from crosmos import Crosmos


def _json(payload: Any) -> str:
    return json.dumps(payload, default=str)


def _error(prefix: str, exc: Exception) -> str:
    """Return a stable JSON error without depending on raw HTTP plumbing."""
    try:
        from crosmos import APIStatusError

        if isinstance(exc, APIStatusError):
            request_id = exc.response.headers.get("x-request-id")
            payload: dict[str, Any] = {
                "error": prefix,
                "status_code": exc.status_code,
                "detail": redact_secrets(exc),
            }
            if request_id:
                payload["request_id"] = request_id
            return _json(payload)
    except ImportError:
        pass
    return _json(
        {
            "error": prefix,
            "detail": redact_secrets(f"{type(exc).__name__}: {exc}"),
        }
    )


def remember(
    client: "Crosmos",
    space_id: str,
    args: dict[str, Any],
    *,
    session_id: str = "",
    visibility: str = "private",
    metadata: dict[str, Any] | None = None,
) -> str:
    """Queue an explicit durable fact through the conversation pipeline."""
    content = str(args.get("content") or "").strip()
    if not content:
        return _json({"error": "Missing required parameter: content"})

    payload: dict[str, Any] = {
        "space_id": space_id,
        "messages": [{"role": "user", "content": content}],
        "visibility": visibility,
        "meta": metadata or {},
    }
    if session_id:
        payload["session_id"] = session_id

    try:
        result = client.conversations.ingest(**payload)
        return _json(
            {
                "status": result.status,
                "job_id": result.job_id,
                "source_id": result.source_id,
                "message": "Memory accepted for processing.",
            }
        )
    except Exception as exc:
        return _error("Failed to store memory", exc)


def ingest_turn(
    client: "Crosmos",
    space_id: str,
    user_content: str,
    assistant_content: str,
    *,
    session_id: str = "",
    visibility: str = "private",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist one completed turn. Errors propagate to MemoryManager logging."""
    return ingest_messages(
        client,
        space_id,
        [
            {"role": "user", "content": user_content},
            {"role": "assistant", "content": assistant_content},
        ],
        session_id=session_id,
        visibility=visibility,
        metadata=metadata,
    )


def ingest_messages(
    client: "Crosmos",
    space_id: str,
    messages: list[dict[str, str]],
    *,
    session_id: str = "",
    visibility: str = "private",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist a conversation batch through the generated SDK."""
    payload: dict[str, Any] = {
        "space_id": space_id,
        "messages": messages,
        "visibility": visibility,
        "meta": metadata or {},
    }
    if session_id:
        payload["session_id"] = session_id
    return client.conversations.ingest(**payload).to_dict()


def search(
    client: "Crosmos",
    space_id: str,
    query: str,
    *,
    limit: int = 5,
    include_source: bool = True,
) -> list[dict[str, Any]]:
    """Run one logical hybrid recall and return plain dictionaries."""
    result = client.search.hybrid(
        query=query,
        space_id=space_id,
        limit=max(1, min(int(limit), 50)),
        include_source=include_source,
        recall_id=str(uuid4()),
    )
    return [candidate.to_dict() for candidate in result.candidates]


def recall(client: "Crosmos", space_id: str, args: dict[str, Any]) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        return _json({"error": "Missing required parameter: query"})

    try:
        limit = max(1, min(int(args.get("limit", 10) or 10), 50))
    except (TypeError, ValueError):
        return _json({"error": "limit must be an integer between 1 and 50"})
    include_source = bool(args.get("include_source", True))

    try:
        candidates = search(
            client,
            space_id,
            query,
            limit=limit,
            include_source=include_source,
        )
        results: list[dict[str, Any]] = []
        for candidate in candidates:
            entry: dict[str, Any] = {
                "memory_id": candidate.get("memory_id"),
                "content": candidate.get("content"),
                "score": round(float(candidate.get("score") or 0), 4),
                "memory_type": candidate.get("memory_type"),
                "event_time": candidate.get("event_time"),
                "owner_name": candidate.get("owner_name"),
            }
            if include_source and candidate.get("source"):
                entry["source"] = candidate["source"]
            results.append(entry)
        return _json({"query": query, "results": results, "count": len(results)})
    except Exception as exc:
        return _error("Memory search failed", exc)


def forget(client: "Crosmos", space_id: str, args: dict[str, Any]) -> str:
    memory_id = str(args.get("memory_id") or "").strip()
    if not memory_id:
        return _json({"error": "Missing required parameter: memory_id"})

    try:
        client.memories.delete(memory_id, space_id=space_id)
        return _json({"status": "forgotten", "memory_id": memory_id})
    except Exception as exc:
        try:
            from crosmos import NotFoundError

            if isinstance(exc, NotFoundError):
                return _json({"error": f"Memory {memory_id} was not found"})
        except ImportError:
            pass
        return _error("Failed to forget memory", exc)
