"""Optional Google login of the public demo (ADR-0069 §8). Without demo mode and a client id
these routes do not exist (404)."""

from fastapi import APIRouter, Request, Response
from starlette.exceptions import HTTPException

from evidencerag.domain.login import KeysUnavailable, TokenRejected
from evidencerag.domain.visitor import Visitor
from evidencerag.interfaces.api.errors import LoginFailed, ServiceUnavailable
from evidencerag.interfaces.api.schemas import LoginIn, LoginOut
from evidencerag.services import login

router = APIRouter()


def _visitor(request: Request) -> Visitor:
    visitor: Visitor | None = request.state.visitor
    if visitor is None:  # demo mode is off
        raise HTTPException(404, "Not Found")
    return visitor


@router.post("/login")
async def sign_in(request: Request, body: LoginIn) -> LoginOut:
    visitor = _visitor(request)
    try:
        # The nonce ties the token to this browser's secret: the hash in "v:<hash>".
        subject = await request.app.state.google.subject(
            body.credential.get_secret_value(), nonce=visitor.owner.removeprefix("v:")
        )
    except TokenRejected:
        raise LoginFailed("Google sign-in did not work. Try again.") from None
    except KeysUnavailable:
        raise ServiceUnavailable("Google sign-in cannot be checked right now. Try again.") from None
    await login.sign_in(request.app.state.pool, visitor, subject)
    return LoginOut(account=True)


@router.get("/login")
async def signed_in(request: Request) -> LoginOut:
    return LoginOut(account=_visitor(request).owner.startswith("g:"))


@router.delete("/login", status_code=204)
async def sign_out(request: Request) -> Response:
    await login.sign_out(request.app.state.pool, _visitor(request))
    return Response(status_code=204)
