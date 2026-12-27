"""Export the complete aoe2rec-py decoded structure and summarize its fields."""

import argparse
import json
from collections import Counter
from pathlib import Path

from aoe2_replay.parser.tools import raw_recording


def inventory(value):
	"""Count paths and types throughout the decoded object, including list elements."""
	counts = Counter()
	stack = [("$", value)]
	while stack:
		path, item = stack.pop()
		counts[(path, type(item).__name__)] += 1
		if isinstance(item, dict):
			stack.extend((f"{path}.{key}", child) for key, child in item.items())
		elif isinstance(item, (list, tuple)):
			stack.extend((f"{path}[]", child) for child in item)
	return [
		{"path": path, "type": kind, "count": count}
		for (path, kind), count in sorted(counts.items())
	]


def export_recording(recording, output, inventory_file):
	decoded = raw_recording(recording)
	if output:
		with output.open("w", encoding="utf-8") as handle:
			# JSON represents library tuples as arrays. Values and field order are retained.
			json.dump(decoded, handle, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
	if inventory_file:
		with inventory_file.open("w", encoding="utf-8") as handle:
			json.dump(inventory(decoded), handle, indent=2, ensure_ascii=False)
	return decoded


def main():
	cli = argparse.ArgumentParser(description=__doc__)
	cli.add_argument("recording", type=Path)
	cli.add_argument("--json", type=Path, help="Write the full decoded replay as JSON")
	cli.add_argument("--inventory", type=Path, help="Write the path/type/count inventory as JSON")
	args = cli.parse_args()
	if not args.json and not args.inventory:
		cli.error("Supply --json, --inventory, or both")
	if args.json and args.inventory and args.json.resolve() == args.inventory.resolve():
		cli.error("Use different output paths")
	if args.recording.resolve() in {p.resolve() for p in (args.json, args.inventory) if p}:
		cli.error("Output cannot overwrite the recording")
	decoded = export_recording(args.recording, args.json, args.inventory)
	print(f"Decoded {len(decoded['chapters'])} chapters from {args.recording.name}.")


if __name__ == "__main__":
	main()
