class EventNotCreatedException(Exception):
    """Raise if an event cannot be created on a remote calendar"""

    pass


class EventNotPatchedException(Exception):
    """Raise if an event cannot be patched on a remote calendar"""

    pass


class EventNotDeletedException(Exception):
    """Raise if an event cannot be deleted on a remote calendar"""

    pass


class EventNotFoundException(Exception):
    """Raise if an event to delete no longer exists on the remote calendar"""

    pass


class FreeBusyTimeException(Exception):
    """Generic error with the free busy time api"""

    pass


class TestConnectionFailed(Exception):
    """Raise if test connection fails, include remote error message."""

    def __init__(self, reason: str | None = None):
        self.reason = reason


class RemoteCalendarAuthenticationError(Exception):
    """Raise if the calendar authentication fails"""

    def __init__(self, reason: str | None = None):
        self.reason = reason
