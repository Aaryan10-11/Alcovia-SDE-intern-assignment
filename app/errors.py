"""The single error type every tool raises. main.py turns it into the response envelope."""

FORBIDDEN = "forbidden"
NOT_FOUND = "not_found"
INVALID_REQUEST = "invalid_request"
NEEDS_CLARIFICATION = "needs_clarification"

HTTP_STATUS = {
    FORBIDDEN: 403,
    NOT_FOUND: 404,
    INVALID_REQUEST: 400,
    NEEDS_CLARIFICATION: 422,
}


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        assert code in HTTP_STATUS, code
        super().__init__(message)
        self.code = code
        self.message = message


def forbidden(msg: str) -> ToolError:
    return ToolError(FORBIDDEN, msg)


def not_found(msg: str) -> ToolError:
    return ToolError(NOT_FOUND, msg)


def invalid(msg: str) -> ToolError:
    return ToolError(INVALID_REQUEST, msg)


def clarify(msg: str) -> ToolError:
    return ToolError(NEEDS_CLARIFICATION, msg)
