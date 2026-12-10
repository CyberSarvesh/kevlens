"""Errors that the CLI reports as a short message plus a hint, never a traceback."""


class KevlensError(Exception):
    """A problem the user can fix. ``hint`` says how."""

    exit_code = 2

    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        self.message = message
        self.hint = hint


class TraceError(KevlensError):
    """The trace file is missing, unreadable or not a kevlens export."""

    exit_code = 3


class ContractError(KevlensError):
    """The contract file is missing or invalid."""

    exit_code = 2
