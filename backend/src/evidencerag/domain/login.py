"""Why a sign-in could not be accepted (ADR-0069 §8)."""


class TokenRejected(Exception):
    """Not a current Google ID token for this app and this browser."""


class KeysUnavailable(Exception):
    """Google's public keys could not be fetched, so nothing can be checked."""
