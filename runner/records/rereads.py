"""Count the repeated reads of each session: those with a line already read in the same version of the file."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Hashable, Sequence


def _overlaps(first: list, second: list) -> bool:
    return any(start <= end_ and start_ <= end for start, end in first for start_, end_ in second)


def _file(path: str, blobs: list, lines: list | None, seen: dict) -> dict:
    """Reads of one path. Seen has the lines of the earlier reads of each version and gets those of these reads."""
    if lines is None:
        return {"path": path, "reads": len(blobs), "repeated": None, "unmeasured": len(blobs)}
    repeated = 0
    for blob, shown in zip(blobs, lines):
        if shown is not None:
            repeated += _overlaps(shown, seen[path, blob])
            seen[path, blob].extend(shown)
    unmeasured = sum(shown is None for shown in lines)
    return {"path": path, "reads": len(blobs), "repeated": None if unmeasured == len(blobs) else repeated,
            "unmeasured": unmeasured}


def _session(record: dict, seen: dict) -> dict:
    reads, lines = record.get("reads"), record.get("read_lines")
    if not isinstance(reads, dict):
        return {"repeated_reads": None, "unmeasured_reads": None, "files": None}
    known = isinstance(lines, dict)
    files = [_file(path, blobs, lines.get(path) if known else None, seen) for path, blobs in reads.items()]
    measured = [item["repeated"] for item in files if item["repeated"] is not None]
    # A record without lines, or whose reads were all unknown, says nothing about repetition, never zero.
    repeated = sum(measured) if known and (measured or not files) else None
    return {"repeated_reads": repeated, "unmeasured_reads": sum(item["unmeasured"] for item in files),
            "files": sorted(files, key=lambda item: (-item["reads"], item["path"]))}


def count(records: Sequence[dict], groups: Sequence[Hashable]) -> list[dict]:
    """The counts of each record, in the same order.

    A read is compared with every earlier one of its group, in its own session and in the sessions before it.
    """
    seen = defaultdict(lambda: defaultdict(list))
    result: list = [None] * len(records)
    for index in sorted(range(len(records)), key=lambda index: records[index]["session"] or 0):
        result[index] = _session(records[index], seen[groups[index]])
    return result
