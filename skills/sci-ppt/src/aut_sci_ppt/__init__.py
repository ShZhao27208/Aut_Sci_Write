"""aut-sci-ppt: agent-authored academic slide decks with measured, overflow-checked layout."""

from .build import BuildResult, build, layout_deck
from .spec import Deck, Slide

__version__ = "2.0.0"
__all__ = ["BuildResult", "Deck", "Slide", "build", "layout_deck"]
