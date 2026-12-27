"""Bounded HTTP and recording archive helpers shared by integrations."""

import gzip
import io
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

USER_AGENT = "aoe2-replay-parser/1.0 (replay analysis utility)"
MAX_RESPONSE_BYTES = 100 * 1024 * 1024


def request_bytes(url, *, delay=0, retries=4, opener=None, sleeper=time.sleep):
    """GET a bounded response, retrying rate limits and transient failures."""
    open_url = opener or urllib.request.urlopen
    for attempt in range(retries + 1):
        if delay > 0:
            sleeper(delay)
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
        try:
            with open_url(request, timeout=30) as response:
                data = response.read(MAX_RESPONSE_BYTES + 1)
            if len(data) > MAX_RESPONSE_BYTES:
                raise ValueError("response exceeds 100 MiB safety limit")
            return data
        except urllib.error.HTTPError as exc:
            if (exc.code != 429 and not 500 <= exc.code <= 599) or attempt >= retries:
                raise
            sleeper(min(30.0, 1.0 * (2**attempt)))
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt >= retries:
                raise
            sleeper(min(30.0, 1.0 * (2**attempt)))
    raise RuntimeError("Request did not run")


def extract_record(archive, temp_dir: Path, stem):
    """Extract one bounded recording archive to a caller-owned temporary folder."""
    if len(archive) > MAX_RESPONSE_BYTES:
        raise ValueError("replay archive exceeds 100 MiB safety limit")
    if archive.startswith(b"PK\x03\x04"):
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            names = [name for name in zipped.namelist() if name.lower().endswith(".aoe2record")]
            if len(names) != 1:
                raise ValueError(f"Expected one .aoe2record in archive, found {len(names)}")
            info = zipped.getinfo(names[0])
            if info.file_size > MAX_RESPONSE_BYTES:
                raise ValueError("expanded replay exceeds 100 MiB safety limit")
            data = zipped.read(names[0])
    elif archive.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(archive)) as zipped:
            data = zipped.read(MAX_RESPONSE_BYTES + 1)
        if len(data) > MAX_RESPONSE_BYTES:
            raise ValueError("expanded replay exceeds 100 MiB safety limit")
    else:
        data = archive
    if not data:
        raise ValueError("Replay archive contained an empty recording")
    path = temp_dir / f"{stem}.aoe2record"
    path.write_bytes(data)
    return path
