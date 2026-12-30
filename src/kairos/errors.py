"""What Kairos says when it will not do something."""


class Refused(Exception):
    """A request Kairos turns down. `said` is shown to the person or the session as it is."""

    def __init__(self, said: str, status: int = 400, why: str = '') -> None:
        super().__init__(said)
        self.said = said
        self.status = status
        self.why = why  # of a session that failed on this: the reason the hub acts on
        # (see FAILED_FOR in floor/sessions.py)


def missing(what: str) -> Refused:
    return Refused(f'{what} does not exist.', 404)
