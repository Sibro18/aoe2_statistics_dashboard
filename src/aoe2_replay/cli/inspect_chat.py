"""List the recorded chat available through aoe2rec_py without importing games."""

import argparse
from pathlib import Path

from aoe2rec_py import RecSummary


def main():
	cli = argparse.ArgumentParser(description=__doc__)
	cli.add_argument("path", type=Path, help="Recording or directory")
	path = cli.parse_args().path
	for file in sorted(path.glob("*.aoe2record")) if path.is_dir() else [path]:
		with file.open("rb") as stream:
			messages = RecSummary(stream).get_chat()
		print(f"{file.name} ({len(messages)} messages)")
		for message in messages:
			print(message.timestamp, message.player, message.message)


if __name__ == "__main__":
	main()
