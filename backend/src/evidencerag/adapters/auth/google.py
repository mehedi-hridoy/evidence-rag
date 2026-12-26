"""Checks a Google ID token with google-auth: signature, audience, issuer and expiry, then the
nonce. Its key fetch goes through our HTTP client, with a timeout and a cache, so there is no
second HTTP library. The token and its claims are never logged."""

import hmac
import json
import re
import time
from dataclasses import dataclass
from typing import Any

import anyio
import httpx
from google.auth import exceptions, transport
from google.oauth2 import id_token

from evidencerag.domain.login import KeysUnavailable, TokenRejected

TIMEOUT_S = 5.0
CLOCK_SKEW_S = 10
_MAX_AGE = re.compile(r"max-age=(\d+)")


@dataclass(frozen=True, slots=True)
class _Response:
    status: int
    data: bytes
    headers: dict[str, str]


class _CachedKeys(transport.Request):
    """google-auth's HTTP interface, for the one GET it makes: Google's certificates, kept as
    long as Google says (an hour if it does not)."""

    def __init__(self, http: httpx.Client) -> None:
        self._http = http
        self._kept: tuple[float, _Response] | None = None

    def __call__(
        self,
        url: Any,
        method: Any = "GET",
        body: Any = None,
        headers: Any = None,
        timeout: Any = None,
        **kwargs: Any,
    ) -> _Response:
        kept = self._kept
        if kept is not None and time.monotonic() < kept[0]:
            return kept[1]
        try:
            got = self._http.request(method, url)
            got.raise_for_status()
            if not isinstance(json.loads(got.content), dict):
                raise ValueError("not a set of keys")
        except (httpx.HTTPError, ValueError) as exc:
            raise exceptions.TransportError("could not fetch Google's keys") from exc  # type: ignore[no-untyped-call]
        response = _Response(got.status_code, got.content, dict(got.headers))
        age = _MAX_AGE.search(got.headers.get("cache-control", ""))
        self._kept = (time.monotonic() + (int(age[1]) if age else 3600), response)
        return response


class GoogleSignIn:
    def __init__(self, client_id: str, *, transport: httpx.BaseTransport | None = None) -> None:
        """``transport``: tests answer for Google."""
        self.client_id = client_id
        self._http = httpx.Client(timeout=TIMEOUT_S, transport=transport)
        self._keys = _CachedKeys(self._http)

    def close(self) -> None:
        self._http.close()

    async def subject(self, credential: str, *, nonce: str) -> str:
        """Google's id of the person. Raises TokenRejected or KeysUnavailable."""
        return await anyio.to_thread.run_sync(self._subject, credential, nonce)

    def _subject(self, credential: str, nonce: str) -> str:
        try:
            claims = id_token.verify_oauth2_token(  # type: ignore[no-untyped-call]
                credential, self._keys, self.client_id, clock_skew_in_seconds=CLOCK_SKEW_S
            )
        except exceptions.TransportError as exc:
            raise KeysUnavailable from exc
        except (exceptions.GoogleAuthError, ValueError, KeyError, TypeError):
            raise TokenRejected from None  # the reason may quote the token
        claimed, subject = claims.get("nonce"), claims.get("sub")
        if not isinstance(claimed, str) or not hmac.compare_digest(
            claimed.encode(), nonce.encode()
        ):
            raise TokenRejected
        if not isinstance(subject, str) or not subject:
            raise TokenRejected
        return subject
