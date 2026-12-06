from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.pipeline import process_documents_sync


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: python scripts/verify_samples.py <file1> [<file2> ...]")
        return 1

    files: list[tuple[str, bytes]] = []
    for raw_path in sys.argv[1:]:
        p = Path(raw_path)
        if not p.exists():
            print(f"File not found: {p}")
            return 1
        files.append((p.name, p.read_bytes()))

    result = process_documents_sync(
        files=files,
        job_id="local-verify",
        dairy_id=1,
        milk_type="AUTO",
        method="FAT_LR",
    )

    summary = {
        "status": result.status,
        "method": result.method,
        "axis_x": result.axis_x,
        "source_pages": result.source_pages,
        "confidence_score": result.confidence_score,
        "warnings": result.warnings,
        "error_message": result.error_message,
        "sections": [
            {
                "milk_type": sec.milk_type,
                "banner_text": sec.banner_text,
                "fat_range": sec.fat_range.model_dump(),
                "x_values": sec.x_values,
                "row_count": len(sec.grid),
                "total_cells": sum(len(r) for r in sec.grid.values()),
                "flagged_count": len(sec.flagged_cells),
                "flagged_sample": [c.model_dump() for c in sec.flagged_cells[:10]],
                "first_row": next(iter(sec.grid.items()), None),
                "last_row": list(sec.grid.items())[-1] if sec.grid else None,
            }
            for sec in result.sections
        ],
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
