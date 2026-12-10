#!/usr/bin/env python3
"""Rebuild existing lecture summaries from stored transcripts and PPT OCR.

The script intentionally does not fetch iCourse again and never changes the
source transcript or PPT rows. It only replaces the generated Markdown
summary, so it is safe to run after a formatting-template upgrade.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def load_dotenv() -> None:
    path = ROOT / ".env"
    if not path.is_file():
        raise RuntimeError(".env is missing; cannot load the configured LLM provider.")
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Rebuild summaries from existing transcripts and PPT OCR."
    )
    parser.add_argument(
        "--course-ids", required=True,
        help="Comma-separated course IDs whose existing summaries should be rebuilt.",
    )
    parser.add_argument(
        "--limit", type=int, default=0,
        help="Optional maximum number of lectures (0 means all matching summaries).",
    )
    args = parser.parse_args()
    course_ids = [item.strip() for item in args.course_ids.split(",") if item.strip()]
    if not course_ids:
        raise ValueError("At least one course ID is required.")

    load_dotenv()
    from src.ai import bucketer
    from src.ai.summarizer import Summarizer
    from src.data.database import Database

    db = Database()
    placeholders = ",".join("?" for _ in course_ids)
    query = f"""SELECT l.sub_id, l.sub_title, l.transcript, c.title AS course_title
                   FROM lectures l JOIN courses c ON c.course_id = l.course_id
                  WHERE l.course_id IN ({placeholders})
                    AND l.transcript IS NOT NULL AND l.transcript != ''
                    AND l.summary IS NOT NULL AND l.summary != ''
                    AND (l.summary_model IS NULL OR l.summary_model NOT LIKE '%web-notes-v1%')
                  ORDER BY l.course_id, l.date, l.sub_id"""
    rows = db.conn.execute(query, course_ids).fetchall()
    if args.limit:
        rows = rows[:args.limit]
    if not rows:
        print("No existing summaries matched the requested courses.")
        return 0

    print(f"Rebuilding {len(rows)} existing web notes…", flush=True)
    summarizer = Summarizer()
    for index, row in enumerate(rows, start=1):
        sub_id = str(row["sub_id"])
        pages = db.get_done_ppt_pages(sub_id)
        content, mode = bucketer.assemble(row["transcript"], None, pages)
        title = f"{row['course_title']} · {row['sub_title']}"
        print(f"[{index}/{len(rows)}] {title} ({mode})", flush=True)
        summary, model = summarizer.summarize(title, content)
        db.update_summary(sub_id, summary, f"{model}; web-notes-v1")
        db.mark_processed(sub_id)
        db.clear_error(sub_id)
    print("Finished rebuilding web notes.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
