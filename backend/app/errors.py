class DomainError(Exception):
    """Base class for domain-rule violations raised by workflow modules.

    Kept as a single shared root so a future API layer has one place to map
    every domain-rule violation to an HTTP status, rather than needing to
    know about each module's specific exception types.
    """
