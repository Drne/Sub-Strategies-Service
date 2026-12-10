class GameError(Exception):
    """A rule or state violation that should be reported to the API caller."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
