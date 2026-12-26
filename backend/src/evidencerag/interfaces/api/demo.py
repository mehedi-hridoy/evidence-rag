"""The one gate of the public demo (ADR-0069): a dependency that runs before every route.

A route is looked up in ``DEMO_ROUTES``; one that is not listed, or that takes an id the gate
does not know, is closed. Another person's id gets the same 404 as an id that does not exist.
The browser's secret is hashed at once and never logged or echoed.
"""

import hashlib
import re
from collections.abc import Mapping
from dataclasses import replace
from enum import Enum
from typing import Any, get_args
from uuid import UUID

from fastapi import Request
from fastapi.routing import APIRoute
from psycopg import AsyncConnection
from psycopg.rows import TupleRow
from pydantic import BaseModel, TypeAdapter, ValidationError
from starlette.exceptions import HTTPException

from evidencerag.adapters.storage import logins
from evidencerag.adapters.storage.ownership import ID_PARAMS, owner_of
from evidencerag.domain.visitor import Visitor
from evidencerag.interfaces.api.access import client_network
from evidencerag.interfaces.api.errors import (
    LoginExpired,
    SamplesReadOnly,
    ValidationFailed,
    VisitorRequired,
)
from evidencerag.services.errors import (
    BuildNotFound,
    CollectionNotFound,
    ConversationNotFound,
    DocumentNotFound,
    GenerationNotFound,
    MessageNotFound,
    ServiceError,
    TraceNotFound,
)
from evidencerag.services.quota import Meter

VISITOR_HEADER = "X-Visitor"
SAMPLE = "sample"
_SECRET = re.compile(r"[0-9a-f]{64}")
_UUID: TypeAdapter[UUID] = TypeAdapter(UUID)


class Access(Enum):
    OPEN = "open"  # no visitor needed
    READ = "read"  # own or sample
    OWN = "own"
    CLOSED = "closed"
    SECRET = "secret"  # the browser's own secret, not the account it may stand for


# Route paths without the /api/v1 prefix.
DEMO_ROUTES: Mapping[tuple[str, str], Access] = {
    ("GET", "/alive"): Access.OPEN,
    ("GET", "/health"): Access.OPEN,
    ("DELETE", "/my-data"): Access.OWN,
    ("GET", "/login"): Access.OWN,  # so an ended login says so
    ("POST", "/login"): Access.SECRET,
    ("DELETE", "/login"): Access.SECRET,
    ("GET", "/collections"): Access.READ,
    ("POST", "/collections"): Access.OWN,
    ("PATCH", "/collections/{collection_id}"): Access.OWN,
    ("DELETE", "/collections/{collection_id}"): Access.OWN,
    ("GET", "/collections/{collection_id}/documents"): Access.READ,
    ("POST", "/collections/{collection_id}/documents"): Access.OWN,
    ("DELETE", "/collections/{collection_id}/documents/{document_id}"): Access.OWN,
    ("GET", "/collections/{collection_id}/index-builds"): Access.READ,
    ("POST", "/collections/{collection_id}/index-builds"): Access.OWN,
    ("GET", "/index-builds/{build_id}"): Access.READ,
    ("POST", "/index-builds/{build_id}/similarities"): Access.CLOSED,
    ("GET", "/documents/{document_id}/passages"): Access.READ,
    ("GET", "/conversations"): Access.OWN,
    ("POST", "/conversations"): Access.OWN,
    ("GET", "/conversations/{conversation_id}"): Access.OWN,
    ("PATCH", "/conversations/{conversation_id}"): Access.OWN,
    ("DELETE", "/conversations/{conversation_id}"): Access.OWN,
    ("GET", "/conversations/{conversation_id}/messages"): Access.OWN,
    ("POST", "/conversations/{conversation_id}/messages"): Access.OWN,
    ("POST", "/messages/{assistant_message_id}/regenerate"): Access.OWN,
    ("GET", "/messages/{message_id}/generations"): Access.OWN,
    ("GET", "/generations/{generation_id}/events"): Access.OWN,
    ("POST", "/generations/{generation_id}/cancel"): Access.OWN,
    ("GET", "/traces/{trace_id}"): Access.OWN,
    ("POST", "/traces/{trace_id}/promote"): Access.CLOSED,
    ("GET", "/runs"): Access.CLOSED,
    ("GET", "/runs/{run_id}"): Access.CLOSED,
    ("GET", "/runs/{run_id}/items"): Access.CLOSED,
    ("GET", "/comparisons"): Access.CLOSED,
    ("GET", "/evaluation/summary"): Access.CLOSED,
    ("GET", "/pipeline-configs"): Access.CLOSED,
    ("POST", "/pipeline-configs"): Access.CLOSED,
}

# Ids outside the path. A body id is checked for the access given here.
_BODY_IDS: Mapping[tuple[str, str], Mapping[str, Access]] = {
    ("POST", "/conversations"): {"collection_id": Access.READ},
}
# Body fields a visitor may not set.
_REFUSED_FIELDS: Mapping[tuple[str, str], tuple[str, ...]] = {
    ("POST", "/conversations"): ("pipeline_config_id",),
    ("POST", "/collections/{collection_id}/index-builds"): ("chunk_tokens", "overlap_tokens"),
}
# Query ids that only narrow a list already limited to the visitor's own rows: another's id
# and a missing one both give the empty list.
_FILTER_IDS: Mapping[tuple[str, str], tuple[str, ...]] = {
    ("GET", "/conversations"): ("collection_id",),
}

_MISSING: Mapping[str, tuple[type[ServiceError], str]] = {
    "collection_id": (CollectionNotFound, "Collection"),
    "document_id": (DocumentNotFound, "Document"),
    "build_id": (BuildNotFound, "Build"),
    "conversation_id": (ConversationNotFound, "Conversation"),
    "message_id": (MessageNotFound, "Message"),
    "assistant_message_id": (MessageNotFound, "Message"),
    "generation_id": (GenerationNotFound, "Generation"),
    "trace_id": (TraceNotFound, "Trace"),
}


def _closed() -> HTTPException:
    return HTTPException(404, "Not Found")  # what an unknown path answers


def _visitor(request: Request) -> Visitor:
    secret = request.headers.get(VISITOR_HEADER, "")
    if not _SECRET.fullmatch(secret):
        raise VisitorRequired(f"The {VISITOR_HEADER} header is missing or malformed")
    return Visitor(
        owner="v:" + hashlib.sha256(bytes.fromhex(secret)).hexdigest(),
        network=client_network(request.scope, request.app.state.trusted_networks),
    )


async def _as_account(conn: AsyncConnection[TupleRow], visitor: Visitor) -> Visitor:
    found = await logins.get(conn, visitor.owner)
    if found is None:
        return visitor
    account, running = found
    if not running:
        raise LoginExpired("You were signed out. Sign in again to see your files.")
    return replace(visitor, owner=account)


def meter(request: Request) -> Meter | None:
    """Whom to count this request's work against; None when demo mode is off."""
    visitor: Visitor | None = request.state.visitor
    return None if visitor is None else Meter(request.app.state.quota, visitor)


def _is_id(name: str, annotation: Any) -> bool:
    return name.endswith("_id") or annotation is UUID or UUID in get_args(annotation)


def _has_unknown_id(route: APIRoute, key: tuple[str, str]) -> bool:
    """True if the route takes an id in its query or body that the gate has no rule for."""
    known_query = _FILTER_IDS.get(key, ())
    for param in route.dependant.query_params:
        if _is_id(param.name, param.field_info.annotation) and param.name not in known_query:
            return True
    known_body = (*_BODY_IDS.get(key, {}), *_REFUSED_FIELDS.get(key, ()))
    for param in route.dependant.body_params:
        annotation = param.field_info.annotation
        models = [a for a in (annotation, *get_args(annotation)) if _is_model(a)]
        fields = (
            [(n, f.annotation) for m in models for n, f in m.model_fields.items()]
            if models
            else [(param.name, annotation)]
        )
        if any(_is_id(n, a) and n not in known_body for n, a in fields):
            return True
    return False


def _is_model(annotation: Any) -> bool:
    return isinstance(annotation, type) and issubclass(annotation, BaseModel)


async def _body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except (ValueError, RecursionError):  # empty, not JSON, nested too deep: the route answers
        return {}
    return body if isinstance(body, dict) else {}


def _parse(raw: object) -> UUID | None:
    """As the route will parse it. None: not an id, so the route's validation answers 422."""
    try:
        return _UUID.validate_python(raw)
    except ValidationError:
        return None


async def authorize(request: Request) -> None:
    """Sets ``request.state.visitor`` (None: demo mode is off and nothing else happens). Its
    owner is the account while the browser's secret is signed in to one."""
    request.state.visitor = None
    if not request.app.state.settings.demo:
        return
    route = request.scope["route"]
    key = (request.method, route.path.removeprefix("/api/v1"))
    access = DEMO_ROUTES.get(key, Access.CLOSED)
    if access is Access.OPEN:
        return
    login_on = request.app.state.google is not None
    if key[1] == "/login" and not login_on:
        raise _closed()
    path_ids: dict[str, str] = request.path_params
    if access is Access.CLOSED or set(path_ids) - ID_PARAMS or _has_unknown_id(route, key):
        raise _closed()
    visitor = _visitor(request)
    request.state.visitor = visitor

    wanted: list[tuple[str, UUID, Access]]
    wanted = [(name, ident, access) for name, raw in path_ids.items() if (ident := _parse(raw))]
    body_ids = _BODY_IDS.get(key, {})
    refused = _REFUSED_FIELDS.get(key, ())
    body = await _body(request) if body_ids or refused else {}
    wanted += [(n, i, a) for n, a in body_ids.items() if (i := _parse(body.get(n)))]

    resolve = login_on and access is not Access.SECRET
    if resolve or wanted:
        read_only = False
        async with request.app.state.pool.connection() as conn:
            if resolve:
                visitor = await _as_account(conn, visitor)
                request.state.visitor = visitor
            # Every id must be visible before any of them may answer "read only".
            for name, ident, need in wanted:
                owner = await owner_of(conn, name, ident)
                if owner == visitor.owner:
                    continue
                if owner != SAMPLE:
                    error, kind = _MISSING[name]
                    raise error(f"{kind} {ident} not found")
                read_only = read_only or need is Access.OWN
        if read_only:
            raise SamplesReadOnly("The sample files cannot be changed")

    for field in refused:
        if body.get(field) is not None:
            raise ValidationFailed(f"Invalid request: body.{field} (not_available_in_demo)")
    if "chunk_tokens" in refused and body.get("chunker") not in (None, "fixed"):
        raise ValidationFailed("Invalid request: body.chunker (not_available_in_demo)")
