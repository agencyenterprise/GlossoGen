"""The objects rounds are drawn from, read from ``object_bank.json`` beside this module.

Each object has a name the judge scores against, a category, and a description
that does not contain the name. A round's two objects always come from
different categories.
"""

import functools
from pathlib import Path

from pydantic import BaseModel, TypeAdapter

OBJECT_BANK_PATH = Path(__file__).parent / "object_bank.json"


class GameObject(BaseModel):
    """One object a player can be given a description of."""

    name: str
    category: str
    description: str


@functools.cache
def load_object_bank() -> tuple[GameObject, ...]:
    """Return every object in the bank, in file order."""
    adapter = TypeAdapter(list[GameObject])
    return tuple(adapter.validate_json(OBJECT_BANK_PATH.read_text(encoding="utf-8")))
