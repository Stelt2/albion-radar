"""Post-processing helpers for decoded Photon events, requests, and responses."""

from __future__ import annotations

import struct

from ass_radar.photon.deserializer import is_finite_float
from ass_radar.photon.types import ByteArray, EventData, OperationRequest, OperationResponse

EVENT_MOVE = 3


def post_process_event(event: EventData | None) -> None:
    if event is None:
        return None
    event.parameters.setdefault(252, event.code)
    if event.code == EVENT_MOVE:
        _extract_move_positions(event.parameters)


def post_process_request(request: OperationRequest | None) -> None:
    if request is None:
        return None
    request.parameters.setdefault(253, request.operation_code)


def post_process_response(response: OperationResponse | None) -> None:
    if response is None:
        return None
    response.parameters.setdefault(253, response.operation_code)


def _extract_move_positions(parameters: dict[int, object]) -> None:
    raw = parameters.get(1)
    if not isinstance(raw, (ByteArray, bytes, bytearray)) or len(raw) < 17:
        return None
    x = struct.unpack("<f", bytes(raw[9:13]))[0]
    y = struct.unpack("<f", bytes(raw[13:17]))[0]
    if not is_finite_float(x) or not is_finite_float(y):
        return None
    parameters[4] = x
    parameters[5] = y

