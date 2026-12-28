class TrafficError(Exception):
    """Something the person asking can be told as it is. choices: what would have been taken."""

    def __init__(self, message, choices=()):
        super().__init__(message)
        self.choices = list(choices)


class Unavailable(TrafficError):
    """The map engine or the traffic provider can't answer now: nothing wrong with the question."""
