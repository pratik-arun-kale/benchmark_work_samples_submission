"""Errors that the HTTP layer turns into a status code and {"error": message}."""


class LedgerError(Exception):
    status = 400

    def __init__(self, message):
        super().__init__(message)
        self.message = message
