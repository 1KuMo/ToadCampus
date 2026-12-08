"""Shared exception types with user-actionable meanings."""

from __future__ import annotations


class CampusSyncError(RuntimeError):
    """Base class for expected, human-readable failures."""


class ConfigError(CampusSyncError):
    """Configuration is missing or invalid."""


class ModuleDisabled(CampusSyncError):
    """A module was skipped because optional configuration is absent."""


class ExternalServiceError(CampusSyncError):
    """A remote service (IMAP, HTTP, Boostcamp) could not be used."""


class AuthenticationError(ExternalServiceError):
    """Login/session could not be established."""
