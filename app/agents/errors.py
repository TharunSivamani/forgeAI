class ChatCancelled(Exception):
    """Raised when the user stops an in-flight chat generation."""


class ChatBusy(Exception):
    """Raised when a session already has a turn in flight."""
