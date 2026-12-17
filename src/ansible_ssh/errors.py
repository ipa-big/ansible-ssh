class AnsibleSshError(Exception):
    """A user-facing failure; str() is the message without the 'error: ' prefix."""
