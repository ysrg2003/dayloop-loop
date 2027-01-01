#!/usr/bin/env python3
"""Plan a bounded chain of execution blocks for a relay that must survive
disposable CI runners (for example a 24h window on GitHub Actions).

The plan is deterministic: given the run start, run end, block length and a
maximum block count, it produces non-overlapping blocks that exactly cover the
window.  A block may be shortened to the window end; a very small tail is
absorbed into the previous block so the relay does not schedule a tiny block
after every long block.

Exit codes:
  0  plan is valid and the requested index exists
  2  bad input
  3  the requested maximum cannot cover the window (or the index is out of range)
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import Any

MIN_BLOCK_SECONDS = 60
# 5.5h = 330m.  The workflow job timeout is 360m, so this leaves 30m for
# setup, final state save, summary and the chain dispatch.
MAX_BLOCK_SECONDS = 19800
# Do not schedule a block this short at the end of a window; absorb it instead.
MIN_TAIL_SECONDS = 600


def parse_epoch(raw: str) -> int:
    """Accept epoch seconds or an ISO-8601 timestamp (Z or offset)."""
    text = (raw or "").strip()
    if not text:
        raise ValueError("empty timestamp")
    if text.lstrip("-").isdigit():
        return int(text)
    iso = text.replace("Z", "+00:00")
    dt = datetime.fromisoformat(iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def build_plan(
    start_epoch: int,
    end_epoch: int,
    block_seconds: int,
    max_blocks: int,
) -> dict[str, Any]:
    errors: list[str] = []
    if end_epoch <= start_epoch:
        errors.append("end must be later than start")
    if block_seconds < MIN_BLOCK_SECONDS:
        errors.append(f"block_seconds must be >= {MIN_BLOCK_SECONDS}")
    if block_seconds > MAX_BLOCK_SECONDS:
        errors.append(
            f"block_seconds must be <= {MAX_BLOCK_SECONDS} "
            "(5.5h leaves room under the 6h job timeout)"
        )
    if max_blocks < 1:
        errors.append("max_blocks must be >= 1")
    if errors:
        return {
            "ok": False,
            "errors": errors,
            "blocks": [],
            "covered_seconds": 0,
            "missing_seconds": max(0, end_epoch - start_epoch),
        }

    blocks: list[dict[str, Any]] = []
    cursor = start_epoch
    index = 0
    while cursor < end_epoch and index < max_blocks:
        remaining = end_epoch - cursor
        if (
            remaining <= MIN_TAIL_SECONDS
            and index > 0
            and index < max_blocks
            and blocks[-1]["seconds"] + remaining <= MAX_BLOCK_SECONDS
        ):
            # Absorb a tiny tail into the previous block, but never let that
            # block exceed the 5.5h cap.
            block_end = end_epoch
        elif remaining <= block_seconds:
            block_end = end_epoch
        else:
            block_end = cursor + block_seconds

        blocks.append(
            {
                "index": index,
                "start_epoch": cursor,
                "end_epoch": block_end,
                "seconds": block_end - cursor,
                "last": False,
            }
        )
        cursor = block_end
        index += 1

    covered = sum(b["seconds"] for b in blocks)
    if cursor < end_epoch:
        missing = end_epoch - cursor
        errors.append(
            f"max_blocks={max_blocks} covers {covered}s of {end_epoch - start_epoch}s; "
            f"{missing}s would be uncovered. Increase max_blocks or shorten block_seconds."
        )
        return {
            "ok": False,
            "errors": errors,
            "blocks": blocks,
            "covered_seconds": covered,
            "missing_seconds": missing,
        }

    for block in blocks:
        block["last"] = block["index"] == len(blocks) - 1

    return {
        "ok": True,
        "errors": [],
        "start_epoch": start_epoch,
        "end_epoch": end_epoch,
        "duration_seconds": end_epoch - start_epoch,
        "block_seconds": block_seconds,
        "max_blocks": max_blocks,
        "max_block_seconds": MAX_BLOCK_SECONDS,
        "blocks": blocks,
        "covered_seconds": covered,
        "missing_seconds": 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-epoch", default="0")
    parser.add_argument("--end-epoch", default="0")
    parser.add_argument("--end-at", default="", help="ISO-8601 end time")
    parser.add_argument("--duration-seconds", default="0")
    parser.add_argument("--block-seconds", default="19800")
    parser.add_argument("--max-blocks", default="5")
    parser.add_argument("--index", default="0")
    parser.add_argument("--quiet", action="store_true", help="print shell assignments")
    parser.add_argument("--print-plan", action="store_true", help="print the full plan")
    args = parser.parse_args(argv)

    try:
        start = parse_epoch(args.start_epoch)
        if args.end_at.strip():
            end = parse_epoch(args.end_at)
        elif args.end_epoch.strip() and int(args.end_epoch) > 0:
            end = int(args.end_epoch)
        elif args.duration_seconds.strip():
            end = start + int(args.duration_seconds)
        else:
            raise ValueError("provide --end-at, --end-epoch or --duration-seconds")
        block_seconds = int(args.block_seconds)
        max_blocks = int(args.max_blocks)
        index = int(args.index)
    except ValueError as exc:
        print(f"plan.py: {exc}", file=sys.stderr)
        return 2

    plan = build_plan(start, end, block_seconds, max_blocks)
    if not plan["ok"]:
        print(json.dumps(plan, indent=2, sort_keys=True))
        return 3

    if index < 0 or index >= len(plan["blocks"]):
        plan["ok"] = False
        plan["errors"] = [f"block index {index} out of range (plan has {len(plan['blocks'])} blocks)"]
        print(json.dumps(plan, indent=2, sort_keys=True))
        return 3

    plan["selected_index"] = index
    plan["selected"] = plan["blocks"][index]
    plan["is_last"] = bool(plan["selected"]["last"])

    if args.quiet:
        selected = plan["selected"]
        print(
            "BLOCK_INDEX={index} BLOCK_START_EPOCH={start} BLOCK_END_EPOCH={end} "
            "BLOCK_SECONDS={seconds} IS_LAST={last} COVERED_SECONDS={covered} "
            "MISSING_SECONDS={missing}".format(
                index=selected["index"],
                start=selected["start_epoch"],
                end=selected["end_epoch"],
                seconds=selected["seconds"],
                last=str(selected["last"]).lower(),
                covered=plan["covered_seconds"],
                missing=plan["missing_seconds"],
            )
        )
    else:
        print(json.dumps(plan, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
