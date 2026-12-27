"""Application errors. Messages are German because the API client shows them to end users."""


class AppError(Exception):
    status_code = 400

    def __init__(self, code: str, message_de: str, *, details: dict[str, object] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.message_de = message_de
        self.details = details or {}


class NotFound(AppError):
    status_code = 404

    def __init__(self, what: str = "Objekt") -> None:
        super().__init__("NOT_FOUND", f"{what} wurde nicht gefunden.")


class Forbidden(AppError):
    status_code = 403

    def __init__(self, message_de: str = "Für diese Aktion fehlt die Berechtigung.") -> None:
        super().__init__("FORBIDDEN", message_de)


class Unauthorized(AppError):
    status_code = 401

    def __init__(self, message_de: str = "Bitte melden Sie sich an.") -> None:
        super().__init__("UNAUTHORIZED", message_de)


class Conflict(AppError):
    status_code = 409


class Unprocessable(AppError):
    status_code = 422


class TooManyRequests(AppError):
    status_code = 429
