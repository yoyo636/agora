"""Agora: an agent whose capabilities compound."""

from typing import TYPE_CHECKING, Any

__all__ = ["Agent"]
__version__ = "0.2.1"

if TYPE_CHECKING:
    from .core.agent import Agent


def __getattr__(name: str) -> Any:
    if name == "Agent":
        from .core.agent import Agent

        return Agent
    raise AttributeError("module %r has no attribute %r" % (__name__, name))
