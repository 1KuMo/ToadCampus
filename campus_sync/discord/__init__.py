"""Discord digest delivery (webhook or bot token)."""

from .notify import build_digest, deliver_digest

__all__ = ["build_digest", "deliver_digest"]
