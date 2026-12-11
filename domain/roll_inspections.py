"""Persist and issue the light-inspection ticket for one 240-frame roll.

The ticket is an immutable snapshot of the white card revision used at the
start of inspection.  Later white-card corrections affect later rolls, but a
recovered order still reports the black count, two texture levels and the one
retained reshoot frame from its original acceptance.
"""
import hashlib
import json
from decimal import Decimal

from domain.calibration import calibrate, as_decimal
from runtime.errors import BusinessError
from runtime.records import expect, pick, read, require, rows

TABLE = "roll_inspection_orders"

CODE_KEYS = ("code", "order_code", "ticket_code", "order_no", "order_id")
CARD_KEYS = ("card", "card_code", "white_card", "white_card_code", "white_card_id")
TAKE_KEYS = ("take", "take_code", "shot", "shot_code")
ROLL_KEYS = ("roll_code", "roll", "reel_code", "reel", "film_roll", "film_roll_code")
TOTAL_KEYS = ("total_frames", "frames_total", "total_frame_count", "frame_total", "total")
BLACK_KEYS = ("black_frames", "black_count", "black_frame_count", "black_total")
SLOTS_KEYS = ("reshoot_slots", "reshoot_count", "reshoot_limit", "pickup_slots", "pickup_count")
BANDS_KEYS = ("bands", "levels", "luma_bands", "dark_bands", "patterns", "segments", "band_reports")
FRAMES_KEYS = ("frames", "observations", "frame_observations", "readings")
FRAME_CODES_KEYS = ("frame_codes", "backup_codes", "exposure_codes", "frame_refs")

BAND_CODE_KEYS = ("code", "band_code", "id", "pattern_code")
BAND_TEXT_KEYS = ("name", "label", "description", "purpose", "note")
BAND_LUMA_KEYS = ("luma", "reading", "value", "luminance", "meter_reading")
BAND_COUNT_KEYS = ("count", "frames", "frame_count", "quantity", "occurrences")
FRAME_NUMBER_KEYS = ("frame", "frame_number", "frame_no", "index")
FRAME_CODE_KEYS = ("frame_code", "backup_frame", "backup_code", "exposure_code", "backup_frame_code")
ASSET_KEYS = ("asset", "asset_code", "asset_ref", "filename", "asset_name")

TOP_FIELDS = (
    *CODE_KEYS, *CARD_KEYS, *TAKE_KEYS, *ROLL_KEYS, *TOTAL_KEYS,
    *BLACK_KEYS, *SLOTS_KEYS, *BANDS_KEYS, *FRAMES_KEYS, *FRAME_CODES_KEYS,
    "limit", "after", "status",
)
BAND_FIELDS = (
    *BAND_CODE_KEYS, *BAND_TEXT_KEYS, *BAND_LUMA_KEYS, *BAND_COUNT_KEYS,
    *FRAME_NUMBER_KEYS, *FRAME_CODE_KEYS, *ASSET_KEYS,
)
SUMMARY_FIELDS = ("limit", "after", "take", "card", "roll_code", "status")


def digest(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def first_key(body, keys):
    for key in keys:
        if key in body:
            return key
    return None


def required_code(body, keys, label):
    key = first_key(body, keys)
    if key is None:
        raise BusinessError(f"{label} is required", code="missing_field")
    return read(body, key, "code")


def optional_code(body, keys):
    key = first_key(body, keys)
    if key is None:
        return None
    return read(body, key, "code")


def required_int(body, keys, minimum, maximum, label):
    key = first_key(body, keys)
    if key is None:
        raise BusinessError(f"{label} is required", code="missing_field")
    return read(body, key, f"int:{minimum}:{maximum}")


def optional_int(body, keys, minimum, maximum, default=None):
    key = first_key(body, keys)
    if key is None:
        return default
    return read(body, key, f"int:{minimum}:{maximum}")


def normalize_band(item, index, conn, take_code, total_frames):
    if isinstance(item, (int, float, str)) and not isinstance(item, bool):
        item = {"luma": item}
    if not isinstance(item, dict):
        raise BusinessError("Each light band must be an object", code="invalid_record")
    expect(item, BAND_FIELDS)

    luma_key = first_key(item, BAND_LUMA_KEYS)
    if luma_key is None:
        raise BusinessError("band luma is required", code="missing_field")
    raw = as_decimal(item[luma_key], luma_key)

    count_key = first_key(item, BAND_COUNT_KEYS)
    if count_key is None:
        raise BusinessError("band count is required", code="missing_field")
    count = read(item, count_key, f"int:1:{total_frames}")

    code = optional_code(item, BAND_CODE_KEYS) or f"BAND-{index:02d}"
    label = None
    text_key = first_key(item, BAND_TEXT_KEYS)
    if text_key is not None:
        label = read(item, text_key, "text")

    frame_number = optional_int(item, FRAME_NUMBER_KEYS, 0, 1_000_000)
    frame_code = optional_code(item, FRAME_CODE_KEYS)
    asset = optional_code(item, ASSET_KEYS)

    if frame_code is not None:
        exposure = require(conn, "exposures", frame_code, live=True)
        if exposure["take"] != take_code:
            raise BusinessError("Reshoot frame belongs to another take", code="frame_take_mismatch")
        frame_number = exposure["frame"] if frame_number is None else frame_number
        asset = exposure["asset"] if asset is None else asset
    if asset is None:
        asset_key = first_key(item, ASSET_KEYS)
        if asset_key is not None:
            asset = read(item, asset_key, "code")

    return {
        "code": code,
        "label": label,
        "luma_text": format(raw, "f"),
        "count": count,
        "frame_number": frame_number,
        "frame_code": frame_code,
        "asset": asset,
    }


def bands_from_observations(observations, conn, take_code, total_frames):
    groups = {}
    order = []
    for position, observation in enumerate(observations, 1):
        if isinstance(observation, (int, float, str)) and not isinstance(observation, bool):
            observation = {"luma": observation}
        if not isinstance(observation, dict):
            raise BusinessError("Frame observation must be an object", code="invalid_record")
        expect(observation, ("luma", "frame", "frame_number", "code", "frame_code", "asset"))
        raw = as_decimal(observation["luma"], "luma")
        key = format(raw, "f")
        if key not in groups:
            groups[key] = {
                "code": f"BAND-{len(order) + 1:02d}",
                "label": None,
                "luma_text": key,
                "count": 0,
                "frame_number": optional_int(observation, FRAME_NUMBER_KEYS, 0, 1_000_000),
                "frame_code": optional_code(observation, ("code", "frame_code", "backup_frame", "backup_code")),
                "asset": optional_code(observation, ASSET_KEYS),
            }
            order.append(key)
        groups[key]["count"] += 1
    return [groups[key] for key in order]


def bands_from_frame_codes(codes, conn, take_code):
    if not isinstance(codes, list) or not codes:
        raise BusinessError("frame_codes must be a non-empty list", code="invalid_field")
    groups = {}
    order = []
    for raw_code in codes:
        frame_code = read({"value": raw_code}, "value", "code")
        exposure = require(conn, "exposures", frame_code, live=True)
        if exposure["take"] != take_code:
            raise BusinessError("Reshoot frame belongs to another take", code="frame_take_mismatch")
        key = format(as_decimal(exposure["luma"], "luma"), "f")
        if key not in groups:
            groups[key] = {
                "code": f"BAND-{len(order) + 1:02d}",
                "label": None,
                "luma_text": key,
                "count": 0,
                "frame_number": exposure["frame"],
                "frame_code": exposure["code"],
                "asset": exposure["asset"],
            }
            order.append(key)
        groups[key]["count"] += 1
    return [groups[key] for key in order]


def normalize_request(conn, body):
    if not isinstance(body, dict):
        raise BusinessError("Command body must be an object", 400, code="invalid_record")
    expect(body, TOP_FIELDS)

    order_code = required_code(body, CODE_KEYS, "order code")
    card_code = required_code(body, CARD_KEYS, "white card")
    card = require(conn, "white_cards", card_code, live=True)

    take_code = optional_code(body, TAKE_KEYS)
    if take_code is not None and take_code != card["take"]:
        raise BusinessError("White card belongs to another take", code="card_take_mismatch")
    take = require(conn, "takes", card["take"], live=True)

    roll_code = optional_code(body, ROLL_KEYS) or order_code
    total_frames = required_int(body, TOTAL_KEYS, 1, 1_000_000, "total_frames")
    explicit_black = optional_int(body, BLACK_KEYS, 0, total_frames)
    reshoot_slots = optional_int(body, SLOTS_KEYS, 1, 1, default=1)

    bands = None
    band_key = first_key(body, BANDS_KEYS)
    if band_key is not None:
        raw_bands = body[band_key]
        if not isinstance(raw_bands, list) or not raw_bands:
            raise BusinessError("bands must be a non-empty list", code="invalid_field")
        bands = [
            normalize_band(item, index, conn, take["code"], total_frames)
            for index, item in enumerate(raw_bands, 1)
        ]
    else:
        observation_key = first_key(body, FRAMES_KEYS)
        frame_code_key = first_key(body, FRAME_CODES_KEYS)
        if observation_key is not None:
            bands = bands_from_observations(body[observation_key], conn, take["code"], total_frames)
        elif frame_code_key is not None:
            bands = bands_from_frame_codes(body[frame_code_key], conn, take["code"])
        else:
            raise BusinessError("bands, frames or frame_codes is required", code="missing_field")

    band_total = sum(band["count"] for band in bands)
    if explicit_black is None:
        black_frames = total_frames - band_total
    else:
        black_frames = explicit_black
    if black_frames < 0 or band_total + black_frames != total_frames:
        raise BusinessError(
            f"Frame counts do not reconcile: {band_total} patterned + {black_frames} black != {total_frames}",
            code="manifest_count_mismatch",
        )

    request = {
        "schema": "roll-inspection-request/v1",
        "order_code": order_code,
        "take": take["code"],
        "take_revision": take["revision"],
        "take_camera": take["camera"],
        "card": card["code"],
        "roll_code": roll_code,
        "total_frames": total_frames,
        "black_position_frames": black_frames,
        "reshoot_slots": reshoot_slots,
        "bands": bands,
    }
    request["digest"] = digest(request)
    return request


def legacy_round6_black_count(card, bands, black_position_frames):
    """Reproduce the old interface's six-decimal collapse for diagnosis."""
    count = black_position_frames
    for band in bands:
        signal = calibrate(card, band["luma_text"])
        if round(float(signal["corrected"]), 6) == 0.0:
            count += band["count"]
    return count


def build_ticket(request, card):
    reports = []
    black_band_frames = 0
    for band in request["bands"]:
        signal = calibrate(card, band["luma_text"])
        report = {
            "code": band["code"],
            "label": band["label"],
            "luma": float(signal["raw"]),
            "luma_text": format(signal["raw"], "f"),
            "count": band["count"],
            "black_frames": band["count"] if signal["is_black"] else 0,
            "frame_number": band["frame_number"],
            "frame_code": band["frame_code"],
            "asset": band["asset"],
            "corrected": float(signal["corrected_output"]),
            "corrected_text": signal["corrected_text"],
            "is_black": signal["is_black"],
            "clamped": signal["clamped"],
            "black_margin": float(signal["black_margin"]),
            "black_margin_text": format(signal["black_margin"], "f"),
            "visible_frames": 0 if signal["is_black"] else band["count"],
        }
        reports.append(report)
        if signal["is_black"]:
            black_band_frames += band["count"]

    black_frames = request["black_position_frames"] + black_band_frames
    textured_frames = request["total_frames"] - black_frames
    visible = [report for report in reports if not report["is_black"]]
    depth_order = [
        report["code"]
        for report in sorted(visible, key=lambda item: (Decimal(item["corrected_text"]), item["luma"], item["code"]))
    ]
    distinguishable = len({report["corrected_text"] for report in visible}) == len(visible)

    ranked = sorted(
        visible,
        key=lambda item: (
            -item["count"],
            -Decimal(item["corrected_text"]),
            -Decimal(item["black_margin_text"]),
            item["code"],
        ),
    )
    selected = ranked[0] if ranked and request["reshoot_slots"] >= 1 else None
    reshoot = None
    if selected is not None:
        reshoot = {
            "slot": 1,
            "band_code": selected["code"],
            "label": selected["label"],
            "frame_code": selected["frame_code"],
            "frame_number": selected["frame_number"],
            "asset": selected["asset"],
            "luma": selected["luma"],
            "luma_text": selected["luma_text"],
            "corrected": selected["corrected"],
            "corrected_text": selected["corrected_text"],
            "band_frames": selected["count"],
            "selection_policy": "coverage_first_then_signal_margin",
            "reason": (
                "Only one reshoot slot is available; the largest visible band also has "
                "the larger separation from the corrected black floor."
            ),
        }

    applicable = (
        card.get("take_seen") == request["take_revision"]
        and card.get("sensor") == request["take_camera"]
    )
    ticket = {
        "schema": "roll-inspection-ticket/v1",
        "status": "issued" if applicable else "uncalibrated",
        "order_code": request["order_code"],
        "roll_code": request["roll_code"],
        "take": request["take"],
        "card": card["code"],
        "card_revision": card["revision"],
        "card_snapshot": {
            "code": card["code"],
            "revision": card["revision"],
            "take": card["take"],
            "sensor": card["sensor"],
            "lower": card["lower"],
            "median": card["median"],
            "upper": card["upper"],
            "take_seen": card["take_seen"],
            "witness": card["witness"],
        },
        "calibration": {
            "method": "three_point_piecewise_linear_decimal",
            "output_decimals": 12,
            "black_rule": "unrounded calibrated value equals zero",
        },
        "total_frames": request["total_frames"],
        "black_frames": black_frames,
        "black_count": black_frames,
        "black_frame_count": black_frames,
        "full_black_frames": black_frames,
        "textured_frames": textured_frames,
        "pattern_frames": textured_frames,
        "black_frame_breakdown": {
            "black_position": request["black_position_frames"],
            "pattern_bands": black_band_frames,
        },
        "bands": reports,
        "visible_depth_order": depth_order,
        "levels_distinguishable": distinguishable,
        "legacy_round6_black_frames": legacy_round6_black_count(
            card, request["bands"], request["black_position_frames"]
        ),
        "reshoot_slots": request["reshoot_slots"],
        "reshoot_band": selected["code"] if selected else None,
        "reshoot_frame_code": selected["frame_code"] if selected else None,
        "reshoot_frame_number": selected["frame_number"] if selected else None,
        "reshoot_asset": selected["asset"] if selected else None,
        "reshoot_frame": (
            (selected["frame_code"] or selected["asset"]
             or (f"FRAME-{selected['frame_number']}" if selected["frame_number"] is not None
                 else selected["code"]))
            if selected else None
        ),
        "selected_frame": (
            (selected["frame_code"] or selected["asset"]
             or (f"FRAME-{selected['frame_number']}" if selected["frame_number"] is not None
                 else selected["code"]))
            if selected else None
        ),
        "reshoot_code": selected["frame_code"] if selected else None,
        "reshoot": reshoot,
        "reshoot_candidates": [
            {
                "band_code": item["code"],
                "count": item["count"],
                "corrected_text": item["corrected_text"],
                "frame_code": item["frame_code"],
                "asset": item["asset"],
                "selected": item is selected,
            }
            for item in reports
        ],
    }
    return ticket


def row_view(row):
    item = dict(row)
    for key in ("request_snapshot", "card_snapshot", "ticket_snapshot"):
        if item.get(key):
            item[key] = json.loads(item[key])
    return item


def open_order(conn, body, role):
    request = normalize_request(conn, body)
    code = request["order_code"]
    existing = pick(conn, TABLE, code)
    if existing is not None:
        if existing["request_digest"] == request["digest"]:
            return row_view(existing)
        raise BusinessError("Order code was already used with a different manifest", code="duplicate_order")

    card = require(conn, "white_cards", request["card"])
    card_snapshot = json.dumps(dict(card), ensure_ascii=False, sort_keys=True)
    request_snapshot = json.dumps(request, ensure_ascii=False, sort_keys=True)
    conn.execute(
        f"""INSERT INTO {TABLE} (
            code, revision, status, take, card, card_revision, roll_code, total_frames,
            request_digest, request_snapshot, card_snapshot
        ) VALUES (?, 1, 'accepted', ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            code, request["take"], request["card"], card["revision"], request["roll_code"],
            request["total_frames"], request["digest"], request_snapshot, card_snapshot,
        ),
    )
    return row_view(require(conn, TABLE, code))


def issue_order(conn, code):
    order = require(conn, TABLE, code)
    if order["status"] == "issued":
        return json.loads(order["ticket_snapshot"])
    if order["status"] != "accepted":
        raise BusinessError(f"Order is {order['status']}", code="invalid_order_status")

    request = json.loads(order["request_snapshot"])
    card = json.loads(order["card_snapshot"])
    ticket = build_ticket(request, card)
    conn.execute(
        f"""UPDATE {TABLE} SET
            status='issued',
            black_frames=?,
            textured_frames=?,
            reshoot_band=?,
            reshoot_frame=?,
            reshoot_asset=?,
            ticket_snapshot=?,
            issued_at=CURRENT_TIMESTAMP
        WHERE code=?""",
        (
            ticket["black_frames"], ticket["textured_frames"], ticket["reshoot_band"],
            ticket["reshoot_frame"], ticket["reshoot_asset"],
            json.dumps(ticket, ensure_ascii=False, sort_keys=True), code,
        ),
    )
    return ticket


def inspect_order(conn, body, role):
    code = required_code(body, CODE_KEYS, "order code")
    existing = pick(conn, TABLE, code)
    manifest_keys = (*CARD_KEYS, *TOTAL_KEYS, *BANDS_KEYS, *FRAMES_KEYS, *FRAME_CODES_KEYS)
    has_manifest = any(key in body for key in manifest_keys)

    if existing is None:
        open_order(conn, body, role)
    elif existing["status"] == "issued":
        if has_manifest:
            request = normalize_request(conn, body)
            if request["digest"] != existing["request_digest"]:
                raise BusinessError("Order code was already used with a different manifest", code="duplicate_order")
        return json.loads(existing["ticket_snapshot"])
    elif has_manifest:
        request = normalize_request(conn, body)
        if request["digest"] != existing["request_digest"]:
            raise BusinessError("Order code was already used with a different manifest", code="duplicate_order")

    return issue_order(conn, code)


def issue_command(conn, body, role):
    return issue_order(conn, required_code(body, CODE_KEYS, "order code"))


def recover_order(conn, body, role):
    code = required_code(body, CODE_KEYS, "order code")
    order = require(conn, TABLE, code)
    if order["status"] == "issued":
        return json.loads(order["ticket_snapshot"])
    return issue_order(conn, code)


def get_order(conn, body, role):
    code = required_code(body, CODE_KEYS, "order code")
    order = require(conn, TABLE, code)
    if order["status"] == "issued" and order["ticket_snapshot"]:
        return json.loads(order["ticket_snapshot"])
    return {"order_code": code, "status": order["status"], "order": row_view(order)}


def browse_orders(conn, body, role):
    limit = read(body, "limit", "int:1:100", default=30)
    after = read(body, "after", "code", default=None)
    expect(body, SUMMARY_FIELDS)

    where = []
    values = []
    if after is not None:
        where.append("code > ?")
        values.append(after)
    for column, keys in (("take", TAKE_KEYS), ("card", CARD_KEYS), ("roll_code", ROLL_KEYS)):
        key = first_key(body, keys)
        if key is not None:
            where.append(f"{column}=?")
            values.append(read(body, key, "code"))
    if "status" in body:
        where.append("status=?")
        values.append(read(body, "status", "choice:accepted:issued:failed"))

    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    matches = rows(
        conn,
        f"""SELECT code, revision, status, take, card, card_revision, roll_code,
                   total_frames, black_frames, textured_frames, reshoot_band,
                   reshoot_frame, reshoot_asset, created_at, issued_at
            FROM {TABLE}{where_sql} ORDER BY code LIMIT ?""",
        (*values, limit + 1),
    )
    return {
        "items": matches[:limit],
        "next": matches[limit - 1]["code"] if len(matches) > limit else None,
    }


# Conventional module-level entry points for direct domain calls.
evaluate = inspect_order
register = open_order
get = get_order
browse = browse_orders
recover = recover_order
issue = issue_command
