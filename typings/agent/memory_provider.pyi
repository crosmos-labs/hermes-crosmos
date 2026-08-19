from typing import Any

class MemoryProvider:
    def __init__(self) -> None: ...

class RecallStatus:
    provider_label: str
    count: int
    glyph: str
    def __init__(self, provider_label: str, count: int, glyph: str = ...) -> None: ...
