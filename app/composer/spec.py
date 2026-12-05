"""What goes on a card. Kept free of Pillow so other modules can import it cheaply."""
from __future__ import annotations

from dataclasses import dataclass, field

TEMPLATES = ("boxoffice", "announcement", "headline", "event")
THEMES = ("maroon_gold", "teal_navy", "neon", "festive")
W, H = 1080, 1350


@dataclass
class CardSpec:
    template: str = "headline"
    theme: str = "maroon_gold"
    kicker: str = ""
    title: str = ""
    stat_value: str = ""
    stat_label: str = ""
    ribbon_text: str = ""
    headline: str = ""
    status: str = "confirmed"  # confirmed | rumour
    rumour_word: str = "RUMOUR"  # or REPORTEDLY
    slides: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.template not in TEMPLATES:
            raise ValueError(f"unknown template {self.template!r}")
        if self.theme not in THEMES:
            raise ValueError(f"unknown theme {self.theme!r}")

    @property
    def is_rumour(self) -> bool:
        return self.status == "rumour"
