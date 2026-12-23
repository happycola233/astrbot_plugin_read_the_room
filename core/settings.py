"""Typed access to the plugin's configuration.

``_conf_schema.json`` is the only place that holds defaults, limits and
labels; AstrBot's config page and the plugin's own page are both built from it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .prompts import BUILTIN

SCHEMA: dict[str, Any] = json.loads(
    (Path(__file__).parent.parent / "_conf_schema.json").read_text(encoding="utf-8")
)
MAX_TEXT = 8000


def clean_value(spec: dict[str, Any], value: Any) -> Any:
    """Make a value fit its schema entry, falling back to the default.

    Args:
        spec: The schema entry.
        value: The stored or submitted value.

    Returns:
        A value of the right type within the allowed range.
    """
    default = spec.get("default")
    kind = spec["type"]
    if value is None:
        return default
    if options := spec.get("options"):
        return value if value in options else default
    if kind == "bool":
        return value if isinstance(value, bool) else default
    if kind == "int":
        try:
            number = int(value)
        except (TypeError, ValueError):
            return default
        limits = spec.get("slider") or {}
        number = max(number, limits.get("min", number))
        return min(number, limits.get("max", number))
    if kind == "list":
        if not isinstance(value, list):
            return default
        items = [str(item).strip()[:100] for item in value]
        return list(dict.fromkeys(item for item in items if item))[:200]
    return str(value).strip()[:MAX_TEXT]


def clean_config(config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Every setting as a complete, valid nested dict."""
    result: dict[str, dict[str, Any]] = {}
    for group, spec in SCHEMA.items():
        stored = config.get(group)
        stored = stored if isinstance(stored, dict) else {}
        result[group] = {
            key: clean_value(item, stored.get(key))
            for key, item in spec["items"].items()
        }
    return result


@dataclass(slots=True)
class Settings:
    """All settings, one attribute each. See ``_conf_schema.json``."""

    groups: list[str] = field(default_factory=list)
    private: bool = True
    ignore: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    mute_on: str = ""
    mute_off: str = ""
    mute_minutes: int = 10
    gate_model: str = ""
    vision_model: str = ""
    memory_model: str = ""
    level: int = 3
    quiet_wait: int = 12
    called_wait: int = 3
    redo: bool = True
    remark: bool = True
    max_messages: int = 300
    max_hours: int = 24
    photos: int = 3
    look: bool = True
    stickers: int = 35
    limit_faces: bool = True
    faces: bool = True
    reactions: bool = True
    pokes: bool = True
    recall: bool = True
    report: bool = True
    style: str = ""
    rotate: bool = False
    memory: bool = True
    memory_every: int = 100
    # The editable prompts, built-in where the user wrote nothing.
    texts: dict[str, str] = field(default_factory=lambda: dict(BUILTIN))

    @property
    def bot(self) -> str:
        """What the bot is called in the chat log."""
        return self.names[0] if self.names else "机器人"

    @property
    def all_names(self) -> list[str]:
        """What the bot is called, the usual name first."""
        return self.names or [self.bot]

    def heard(self, phrase: str, said: str) -> bool:
        """Whether a text holds a phrase, with any of the bot's names for {bot}."""
        return bool(phrase) and any(
            phrase.replace("{bot}", name) in said for name in self.all_names
        )

    @classmethod
    def read(cls, config: dict[str, Any]) -> Settings:
        """Read the settings from AstrBot's config object."""
        data = clean_config(config)
        models, memory, texts = (
            data.pop(key) for key in ("models", "memory", "prompts")
        )
        flat = {key: value for group in data.values() for key, value in group.items()}
        return cls(
            **flat,
            gate_model=models["gate"],
            vision_model=models["vision"],
            memory_model=models["memory"],
            memory=memory["enabled"],
            memory_every=memory["every"],
            texts={key: text or BUILTIN[key] for key, text in texts.items()},
        )
