#!/usr/bin/env python3
"""Small localhost dashboard for a running iCourse local job.

It intentionally binds only to 127.0.0.1: the page exposes course metadata
and progress, so it must not be reachable from the network.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ORDER = ("38771", "27908", "39086", "37633", "40241")


PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>iCourse 本地运行进度</title><style>
:root{color-scheme:light dark;--bg:#f6f7fb;--card:#fff;--text:#1d2433;--muted:#657084;--line:#dfe4ec;--ok:#147a52;--run:#2563eb;--wait:#8a5a00;--bad:#b42318}
@media(prefers-color-scheme:dark){:root{--bg:#10131a;--card:#191e28;--text:#e8edf5;--muted:#aab3c3;--line:#303846;--ok:#53c78e;--run:#78aaff;--wait:#f3ba5e;--bad:#ff8d86}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,"Microsoft YaHei",sans-serif}main{max-width:1024px;margin:auto;padding:28px 18px 48px}h1{font-size:25px;margin:0 0 4px}.muted{color:var(--muted)}.top{display:flex;justify-content:space-between;gap:16px;align-items:start;flex-wrap:wrap}.badge{font-weight:650;padding:5px 10px;border-radius:999px;background:color-mix(in srgb,var(--run) 15%,transparent);color:var(--run)}.badge.done{background:color-mix(in srgb,var(--ok) 15%,transparent);color:var(--ok)}.badge.off{background:color-mix(in srgb,var(--bad) 15%,transparent);color:var(--bad)}.now,.course,.errors{background:var(--card);border:1px solid var(--line);border-radius:13px;padding:17px;margin-top:18px}.now h2,.errors h2{font-size:17px;margin:0 0 7px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px;margin-top:18px}.course h3{font-size:17px;margin:0 0 2px}.numbers{display:flex;justify-content:space-between;gap:10px;margin:13px 0 7px;font-variant-numeric:tabular-nums}.numbers strong{font-size:20px}.bar{height:9px;border-radius:99px;background:color-mix(in srgb,var(--muted) 18%,transparent);overflow:hidden}.bar i{display:block;height:100%;background:var(--ok);border-radius:inherit;transition:width .35s}.summary{font-size:13px;color:var(--muted)}.retry{color:var(--wait)}.err{padding:9px 0;border-top:1px solid var(--line)}.err:first-of-type{border-top:0}.err strong{color:var(--bad)}code{font:12px ui-monospace,Consolas,monospace;word-break:break-word}@media(max-width:560px){main{padding:20px 13px}h1{font-size:22px}}
</style></head><body><main>
<div class="top"><div><h1>iCourse 本地运行进度</h1><div class="muted" id="updated">正在读取…</div></div><div class="badge" id="state">检查中</div></div>
<section class="now"><h2>当前工作</h2><div id="current" class="muted">正在读取运行日志…</div></section>
<section class="grid" id="courses" aria-live="polite"></section>
<section class="errors"><h2>待重试历史记录</h2><div class="muted">这些记录不是本次运行是否停止的判断；成功重试后会自动恢复。</div><div id="errors"></div></section>
</main><script>
const escapeHtml=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function render(d){const state=document.querySelector('#state');state.textContent=d.running?'后台运行中':'后台进程未运行';state.className='badge '+(d.running?'':'off');document.querySelector('#updated').textContent='每 3 秒自动刷新 · 数据库更新：'+(d.database_updated||'暂无');document.querySelector('#current').innerHTML='<strong>'+escapeHtml(d.current.label||'等待下一项')+'</strong><br><span class="muted">'+escapeHtml(d.current.detail||'暂无最新进度行')+'</span>';
document.querySelector('#courses').innerHTML=d.courses.map(c=>{const p=c.total?Math.round(c.completed/c.total*100):0;return `<article class="course"><h3>${escapeHtml(c.title||c.course_id)}</h3><div class="muted">${escapeHtml(c.teacher||'教师信息暂无')} · 课程 ${escapeHtml(c.course_id)}</div><div class="numbers"><strong>${c.completed}/${c.total}</strong><span>${p}%</span></div><div class="bar" role="progressbar" aria-label="${escapeHtml(c.title||c.course_id)}" aria-valuenow="${p}" aria-valuemin="0" aria-valuemax="100"><i style="width:${p}%"></i></div><div class="summary">${c.pending} 节待处理 · <span class="retry">${c.retry} 节待重试</span></div></article>`}).join('');document.querySelector('#errors').innerHTML=d.errors.length?d.errors.map(e=>`<div class="err"><strong>${escapeHtml(e.title||e.sub_id)}</strong> · ${escapeHtml(e.stage||'未知阶段')}<br><code>${escapeHtml(e.message)}</code></div>`).join(''):'<div class="muted">当前没有待重试记录。</div>'}
async function refresh(){try{render(await (await fetch('/api/progress',{cache:'no-store'})).json())}catch(e){document.querySelector('#state').textContent='无法读取本机状态';document.querySelector('#state').className='badge off'}}refresh();setInterval(refresh,3000);
</script></body></html>"""


def process_running(pid: int | None) -> bool:
    if not pid:
        return False
    # os.kill(pid, 0) can report PermissionError on Windows even for a live
    # process owned by the same interactive session. tasklist is reliable here.
    result = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
        capture_output=True, text=True, check=False,
    )
    return str(pid) in result.stdout


def tail(path: Path, limit: int = 16000) -> str:
    if not path.is_file():
        return ""
    with path.open("rb") as stream:
        stream.seek(0, os.SEEK_END)
        stream.seek(max(0, stream.tell() - limit))
        # PowerShell's redirected output is encoded with the local Windows
        # code page (GB18030 on this machine), not necessarily UTF-8.
        return stream.read().decode("gb18030", errors="replace")


def current_from_log(path: Path) -> dict[str, str]:
    text = tail(path)
    if not text:
        return {"label": "尚未写入运行日志", "detail": "等待任务启动"}
    label = ""
    for line in text.splitlines():
        if line.lstrip().startswith("-- ["):
            label = line.strip().lstrip("- ")
    progress = ""
    for line in reversed(text.splitlines()):
        if "[Transcriber] Progress:" in line or "[Time] Generating summary" in line or "[Time] Start:" in line:
            progress = line.strip()
            break
    return {"label": label or "正在准备下一节课程", "detail": progress or "正在加载课程数据"}


def snapshot(db_path: Path, order: tuple[str, ...], log_path: Path, pid: int | None) -> dict:
    courses: list[dict] = []
    errors: list[dict] = []
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=1)
        conn.row_factory = sqlite3.Row
        marks = ",".join("?" for _ in order)
        rows = conn.execute(
            f"""SELECT c.course_id, c.title, c.teacher, COUNT(l.sub_id) AS total,
                       SUM(CASE WHEN l.transcript IS NOT NULL AND l.summary IS NOT NULL THEN 1 ELSE 0 END) AS completed,
                       SUM(CASE WHEN l.error_msg IS NOT NULL AND (l.transcript IS NULL OR l.summary IS NULL) THEN 1 ELSE 0 END) AS retry
                  FROM courses c LEFT JOIN lectures l ON c.course_id = l.course_id
                 WHERE c.course_id IN ({marks}) GROUP BY c.course_id, c.title, c.teacher""",
            order,
        ).fetchall()
        by_id = {row["course_id"]: row for row in rows}
        for course_id in order:
            row = by_id.get(course_id)
            if row is None:
                courses.append({"course_id": course_id, "title": "等待课程信息", "teacher": "", "total": 0, "completed": 0, "retry": 0, "pending": 0})
                continue
            total, completed, retry = int(row["total"] or 0), int(row["completed"] or 0), int(row["retry"] or 0)
            courses.append({"course_id": course_id, "title": row["title"], "teacher": row["teacher"], "total": total, "completed": completed, "retry": retry, "pending": max(0, total - completed)})
        for row in conn.execute(
            f"""SELECT l.sub_id, l.sub_title, l.error_stage, l.error_msg
                  FROM lectures l WHERE l.course_id IN ({marks}) AND l.error_msg IS NOT NULL
                   AND (l.transcript IS NULL OR l.summary IS NULL)
                 ORDER BY l.course_id, l.date LIMIT 12""", order,
        ):
            errors.append({"sub_id": row["sub_id"], "title": row["sub_title"], "stage": row["error_stage"], "message": (row["error_msg"] or "").splitlines()[0]})
        conn.close()
    except sqlite3.Error as exc:
        errors.append({"sub_id": "database", "title": "数据库暂时繁忙", "stage": "读取", "message": str(exc)})
    modified = ""
    # SQLite WAL writes usually change -wal while leaving the main DB's
    # timestamp untouched until checkpoint; report whichever file is newest.
    timestamps = [path.stat().st_mtime for path in (db_path, db_path.with_name(db_path.name + "-wal")) if path.is_file()]
    if timestamps:
        modified = __import__("datetime").datetime.fromtimestamp(max(timestamps)).strftime("%Y-%m-%d %H:%M:%S")
    return {"running": process_running(pid), "database_updated": modified, "current": current_from_log(log_path), "courses": courses, "errors": errors}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--pid", type=int)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--course-ids", default=",".join(DEFAULT_ORDER))
    args = parser.parse_args()
    course_order = tuple(part.strip() for part in args.course_ids.split(",") if part.strip())
    db_path = ROOT / "data" / "icourse.db"

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path == "/api/progress":
                payload = json.dumps(snapshot(db_path, course_order, args.log, args.pid), ensure_ascii=False).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            elif path in ("/", "/index.html"):
                payload = PAGE.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

        def log_message(self, *_args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Progress dashboard: http://127.0.0.1:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
