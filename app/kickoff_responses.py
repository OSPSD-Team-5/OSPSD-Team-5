"""Public success responses consumed by the Kickoff web client."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.kickoff_providers import Provider


class SessionUser(BaseModel):
    id: str


class ProviderConnection(BaseModel):
    provider: Provider
    status: Literal["connected", "disconnected", "reconnect_required"]
    account_label: str | None
    target_label: str | None


class SessionResponse(BaseModel):
    user: SessionUser
    csrf_token: str
    connections: list[ProviderConnection]


class DisconnectResponse(BaseModel):
    status: Literal["disconnected"]
    provider_revocation: Literal["revoked", "unconfirmed", "not_connected"]


class DeletionRequestResponse(BaseModel):
    status: Literal["pending_removal"]
    revocation_unconfirmed: list[Provider]


class StartRunResponse(BaseModel):
    run_id: UUID
