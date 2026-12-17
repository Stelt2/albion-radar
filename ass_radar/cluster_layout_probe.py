"""Vergleicht bereits dekodierte Clusterereignisse aus lokalen JSON-Aufzeichnungen."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import sys
from typing import Any

from ass_radar.product_events import OP_CHANGE_CLUSTER, OP_JOIN, resolve_event_route


EVENT_BUILD = "1.32.050.348616"
LAYOUT_EVENTS = {604: "DynamicTemplate", 605: "DynamicTemplateForcedStateChange"}


@dataclass
class Sample:
    name: str
    events: dict[int, list[dict[int, Any]]]
    without_zone: int


def read_records(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8-sig")
    try:
        document = json.loads(text)
    except json.JSONDecodeError:
        records = []
        for line_number, line in enumerate(text.splitlines(), start=1):
            if line.strip():
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError as error:
                    raise ValueError(f"{path.name}, Zeile {line_number}: {error.msg}") from error
    else:
        records = document if isinstance(document, list) else [document]
    if any(not isinstance(record, dict) for record in records):
        raise ValueError(f"{path.name}: Jeder Eintrag muss ein JSON-Objekt sein.")
    return records


def map_id(value: object) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    return None


def number_parameters(parameters: dict[str, Any]) -> dict[int, Any]:
    return {
        int(key): value for key, value in parameters.items()
        if 1 <= len(key) <= 3 and key.isascii() and key.isdecimal()
        and str(int(key)) == key and int(key) <= 255
    }


def select_sample(
    name: str,
    records: list[dict[str, Any]],
    zone_id: str,
    slot: str | None = None,
) -> Sample:
    active_zone: str | None = None
    samples: dict[int, list[dict[int, Any]]] = {code: [] for code in LAYOUT_EVENTS}
    without_zone = 0
    for record in records:
        zone = record.get("zone")
        if isinstance(zone, dict):
            active_zone = map_id(zone.get("mapId"))

        parameters = record.get("parameters")
        if not isinstance(parameters, dict):
            continue
        resolution = resolve_event_route(
            kind=record.get("kind"), observed_code=record.get("code", 0), parameters=parameters
        )
        if resolution is None:
            continue
        route = resolution.routed
        numbered = number_parameters(parameters)
        if route.kind == "response" and record.get("returnCode", 0) == 0:
            if route.code == OP_CHANGE_CLUSTER:
                # The destination is announced. Wait for a join or explicit zone marker.
                active_zone = None
            elif route.code == OP_JOIN:
                active_zone = map_id(numbered.get(8))
        if route.kind != "event" or route.code not in LAYOUT_EVENTS:
            continue
        event_zone = map_id(record.get("mapId")) or active_zone
        if event_zone is None:
            without_zone += 1
        if event_zone != zone_id:
            continue
        if slot is not None and slot not in numbered.values():
            continue
        samples[route.code].append({k: v for k, v in numbered.items() if k != 252})
    return Sample(name, samples, without_zone)


def observed_values(events: list[dict[int, Any]], key: int) -> set[tuple[str, str]]:
    """Compare JSON values with their type and distinguish absent values from null."""
    return {
        (type(event[key]).__name__, json.dumps(event[key], ensure_ascii=False, sort_keys=True))
        if key in event else ("missing", "")
        for event in events
    }


def compare_event(code: int, state_a: list[Sample], state_b: list[Sample]) -> dict[str, Any]:
    events_a = [s.events[code] for s in state_a]
    events_b = [s.events[code] for s in state_b]
    batches = events_a + events_b
    result: dict[str, Any] = {
        "eventCode": code,
        "eventName": LAYOUT_EVENTS[code],
        "countsA": [len(events) for events in events_a],
        "countsB": [len(events) for events in events_b],
    }
    if not all(batches):
        result["status"] = "missing_event_in_sample"
        return result

    keys = sorted({key for events in batches for event in events for key in event})
    fields = []
    for key in keys:
        signatures_a = [observed_values(events, key) for events in events_a]
        signatures_b = [observed_values(events, key) for events in events_b]
        stable_a = all(x == signatures_a[0] for x in signatures_a)
        stable_b = all(x == signatures_b[0] for x in signatures_b)
        if stable_a and stable_b:
            status = "unchanged" if signatures_a[0] == signatures_b[0] else "candidate"
        else:
            status = "varies_within_state"
        fields.append({
            "parameter": key,
            "status": status,
            "stableInA": stable_a,
            "stableInB": stable_b,
            "types": sorted({kind for signature in signatures_a + signatures_b for kind, _ in signature}),
        })
    result["status"] = "compared" if len(state_a) > 1 else "single_control"
    result["parameters"] = fields
    return result


def compare_samples(
    state_a: list[Sample], state_b: list[Sample], zone_id: str, slot: str | None
) -> dict[str, Any]:
    return {
        "zone": zone_id,
        "slotFilter": slot,
        "eventCodeBuild": EVENT_BUILD,
        "samplesA": [{"file": s.name, "layoutEventsWithoutZone": s.without_zone} for s in state_a],
        "samplesB": [{"file": s.name, "layoutEventsWithoutZone": s.without_zone} for s in state_b],
        "events": [compare_event(code, state_a, state_b) for code in LAYOUT_EVENTS],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zone", default="0220", help="Exakte Map-ID mit Standardwert 0220")
    parser.add_argument("--slot", help="Optionaler Slot-String, etwa instanceslot_00")
    parser.add_argument("--a", nargs="+", required=True, type=Path, help="Exports desselben Ausgangszustands")
    parser.add_argument("--b", nargs="+", required=True, type=Path, help="Exports desselben Vergleichszustands")
    args = parser.parse_args(argv)

    def load(paths: list[Path]) -> list[Sample]:
        return [select_sample(path.name, read_records(path), args.zone, args.slot) for path in paths]

    try:
        result = compare_samples(load(args.a), load(args.b), args.zone, args.slot)
    except (OSError, ValueError) as error:
        print(f"Fehler beim Einlesen: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
