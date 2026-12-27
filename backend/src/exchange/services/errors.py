"""Refused requests. Each has a stable code that API clients can rely on."""

from typing import Any


class ServiceError(Exception):
    code = "error"

    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class InvalidApiKeyError(ServiceError):
    code = "invalid_api_key"


class AdminRequiredError(ServiceError):
    code = "admin_required"


class NotFoundError(ServiceError):
    code = "not_found"


class OrderAlreadyFinalError(ServiceError):
    code = "order_already_final"


class AccountNotEmptyError(ServiceError):
    code = "account_not_empty"


class AccountClosedError(ServiceError):
    code = "account_closed"


class NameTakenError(ServiceError):
    code = "name_taken"


class InvalidRequestError(ServiceError):
    code = "invalid_request"


class PricesStaleError(ServiceError):
    code = "prices_stale"


class SourceError(Exception):
    """An outside data source did not answer, or answered with something unusable."""
