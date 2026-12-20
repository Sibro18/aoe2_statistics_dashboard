import math
import struct


def decode_build(data_list: list[int]) -> dict:
	"""Read the build header and the trailing array of selected object IDs."""
	raw = bytes(data_list)
	if len(raw) < 28:
		raise ValueError("Truncated Build header")
	selected, x, y, building_id = struct.unpack_from("<IffI", raw)
	offset = len(raw) - selected * 4
	if offset < 28 or not math.isfinite(x) or not math.isfinite(y):
		raise ValueError("Invalid Build selection or location")
	return {
		"selected": selected,
		"x": x,
		"y": y,
		"building_id": building_id,
		"unit_ids": list(struct.unpack_from(f"<{selected}I", raw, offset)),
	}


def interrupt_ids(kind: str, data: list[int]) -> list[int]:
	"""Decode only exact-length Stop and Delete payloads."""
	raw = bytes(data)
	if kind == "Delete" and len(raw) == 4:
		return [struct.unpack("<I", raw)[0]]
	if kind == "Stop" and len(raw) >= 4:
		count = struct.unpack_from("<I", raw)[0]
		if len(raw) == 4 + 4 * count:
			return list(struct.unpack_from(f"<{count}I", raw, 4))
	return []


def tactical_selection(kind: str, data: list[int]) -> dict:
	"""Decode DE selections only for layouts whose actor array fits exactly."""
	raw = bytes(data)
	header = 88 if kind == "Patrol" else 8
	if len(raw) < header:
		return {}
	count = struct.unpack_from("<I", raw)[0]
	if not count or len(raw) != header + 4 * count:
		return {}
	payload = {"unit_ids": list(struct.unpack_from(f"<{count}I", raw, header))}
	# A single patrol waypoint uses the first entry of each 10-float array.
	# Leave multi-point routes out of the proximity filter.
	if kind == "Patrol" and raw[4] == 1:
		x = struct.unpack_from("<f", raw, 8)[0]
		y = struct.unpack_from("<f", raw, 48)[0]
		if math.isfinite(x) and math.isfinite(y):
			payload.update(x=x, y=y)
	return payload
