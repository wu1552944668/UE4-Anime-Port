"""Koikatsu-inspired PNG Character Card codec (embeds/extracts UE4AP_CARD JSON in PNG chunks)."""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path
from typing import Any

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
CARD_KEYWORD = b"UE4AP_CARD"
CARD_SCHEMA_VERSION = "1.0.0"


def _make_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _iter_png_chunks(png_bytes: bytes):
    if not png_bytes.startswith(PNG_SIGNATURE):
        raise ValueError("Invalid PNG signature")
    pos = len(PNG_SIGNATURE)
    total = len(png_bytes)
    while pos + 12 <= total:
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        ctype = png_bytes[pos + 4 : pos + 8]
        data_start = pos + 8
        data_end = data_start + length
        if data_end + 4 > total:
            raise ValueError("Truncated PNG chunk")
        data = png_bytes[data_start:data_end]
        pos = data_end + 4
        yield ctype, data
        if ctype == b"IEND":
            break


def embed_card_in_png(png_bytes: bytes, card_data: dict[str, Any]) -> bytes:
    """Embed UTF-8 JSON card_data into a PNG image as a compressed zTXt chunk before IEND."""
    envelope = {
        "schema_version": CARD_SCHEMA_VERSION,
        **card_data,
    }
    raw_json = json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    compressed = zlib.compress(raw_json, level=6)
    # PNG zTXt format: keyword + NUL + compression_method(0=zlib) + compressed_text
    chunk_payload = CARD_KEYWORD + b"\x00\x00" + compressed
    card_chunk = _make_chunk(b"zTXt", chunk_payload)

    out_parts = [PNG_SIGNATURE]
    inserted = False
    for ctype, data in _iter_png_chunks(png_bytes):
        # Strip any previous UE4AP_CARD chunk so re-saving updates cleanly
        if ctype == b"zTXt" and data.startswith(CARD_KEYWORD + b"\x00"):
            continue
        if ctype == b"IEND" and not inserted:
            out_parts.append(card_chunk)
            inserted = True
        out_parts.append(_make_chunk(ctype, data))
    if not inserted:
        raise ValueError("PNG missing IEND chunk")
    return b"".join(out_parts)


def extract_card_from_png(png_bytes: bytes) -> dict[str, Any]:
    """Extract UE4AP_CARD JSON payload from a PNG card."""
    for ctype, data in _iter_png_chunks(png_bytes):
        if ctype == b"zTXt" and data.startswith(CARD_KEYWORD + b"\x00"):
            # keyword + \x00 + method(1 byte) + compressed
            prefix_len = len(CARD_KEYWORD) + 2
            compressed = data[prefix_len:]
            raw_json = zlib.decompress(compressed).decode("utf-8")
            return json.loads(raw_json)
    raise KeyError("No UE4AP_CARD metadata found in PNG")


def list_saved_cards(cards_dir: Path) -> list[dict[str, Any]]:
    """List all valid UE4-Anime-Port PNG cards in cards_dir."""
    if not cards_dir.exists():
        return []
    cards: list[dict[str, Any]] = []
    for p in sorted(cards_dir.glob("*.png"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            meta = extract_card_from_png(p.read_bytes())
            cards.append(
                {
                    "filename": p.name,
                    "path": str(p),
                    "size_bytes": p.stat().st_size,
                    "card": meta,
                }
            )
        except Exception:
            continue
    return cards
