"""Broken trading rules. These are bugs or refused requests, never normal results."""


class DomainError(Exception):
    """Base class for every error raised by the trading rules."""


class InvalidStateChangeError(DomainError):
    """An order or a position was asked to move to a state it cannot reach."""


class InvariantError(DomainError):
    """A rule that must always hold was about to be broken, so nothing may be saved."""
