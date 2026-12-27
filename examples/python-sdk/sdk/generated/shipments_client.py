# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: ce7f536956ec8f1a34ebb3ef9381c99c895014a46329ae5d0ef0576b8ec2142b
"""Typed Python HTTPX SDK client generated for module `shipments`."""

from __future__ import annotations

from decimal import Decimal
from types import TracebackType
from typing import Literal, Self

import httpx
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

ShipmentStatus = Literal["created", "in_transit", "delivered"]


class ShipmentDTO(BaseModel):
    """Public response DTO for `Shipment` (excludes secret fields)."""

    model_config = ConfigDict(extra="ignore")

    id: str
    tracking_ref: str = Field(min_length=1, max_length=64)
    weight_kg: Decimal = Field(gt=0.0)
    status: ShipmentStatus = Field(default='created')


class CreateShipmentRequest(BaseModel):
    """Request payload for `POST /shipments`."""

    model_config = ConfigDict(extra="forbid")

    tracking_ref: str = Field(min_length=1, max_length=64)
    weight_kg: Decimal = Field(gt=0.0, le=10000.0)


class ApiError(RuntimeError):
    """Raised when the remote service returns a non-2xx HTTP status."""

    def __init__(self, status_code: int, body: str) -> None:
        super().__init__(f"API request failed with status {status_code}")
        self.status_code = status_code
        self.body = body


class ShipmentsClient:
    """Synchronous typed HTTPX client for `shipments` endpoints."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        *,
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
            headers={"Accept": "application/json"},
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def create_shipment(
        self,
        payload: CreateShipmentRequest,
    ) -> ShipmentDTO:
        """Call `POST /shipments`."""
        url = "/shipments"
        response = self._client.request(
            "POST",
            url,
            json=payload.model_dump(mode="json"),
        )
        if response.is_error:
            raise ApiError(response.status_code, response.text)
        return ShipmentDTO.model_validate(response.json())

    def list_shipments(
        self,
    ) -> list[ShipmentDTO]:
        """Call `GET /shipments`."""
        url = "/shipments"
        response = self._client.request(
            "GET",
            url,
        )
        if response.is_error:
            raise ApiError(response.status_code, response.text)
        adapter = TypeAdapter(list[ShipmentDTO])
        return adapter.validate_python(response.json())
