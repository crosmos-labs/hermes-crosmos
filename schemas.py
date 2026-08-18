"""Function schemas exposed by the Crosmos memory provider."""

CROSMOS_REMEMBER = {
    "name": "crosmos_remember",
    "description": (
        "Store a durable fact in Crosmos. Use this when the user explicitly "
        "shares a lasting preference, correction, decision, instruction, or "
        "personal detail worth recalling in future sessions."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "content": {
                "type": "string",
                "description": "The durable fact or note to remember.",
            },
            "space_name": {
                "type": "string",
                "description": "Optional existing Crosmos space name.",
            },
        },
        "required": ["content"],
    },
}

CROSMOS_RECALL = {
    "name": "crosmos_recall",
    "description": (
        "Search Crosmos for relevant persistent memories. Use this before "
        "answering questions that may depend on the user's prior preferences, "
        "history, projects, people, or earlier decisions."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Natural-language memory search query.",
            },
            "space_name": {
                "type": "string",
                "description": "Optional existing Crosmos space name.",
            },
            "limit": {
                "type": "integer",
                "description": "Maximum results to return (1-50, default 10).",
                "default": 10,
                "minimum": 1,
                "maximum": 50,
            },
            "include_source": {
                "type": "boolean",
                "description": "Include original source text (default true).",
                "default": True,
            },
        },
        "required": ["query"],
    },
}

CROSMOS_FORGET = {
    "name": "crosmos_forget",
    "description": (
        "Forget a Crosmos memory by ID. Use when the user explicitly asks to "
        "remove stored information. Obtain the ID from crosmos_recall first."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "memory_id": {
                "type": "string",
                "description": "UUID of the memory to forget.",
            },
            "space_name": {
                "type": "string",
                "description": "Optional existing Crosmos space name.",
            },
        },
        "required": ["memory_id"],
    },
}

ALL_SCHEMAS = [CROSMOS_REMEMBER, CROSMOS_RECALL, CROSMOS_FORGET]
