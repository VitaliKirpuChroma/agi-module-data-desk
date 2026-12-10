"""The page's JSON routes: tables, a page of rows sorted any way, profiles, queries, charts, uploads and loads (as jobs the page watches), exports and forgetting a table."""

import re
from pathlib import Path

from kit import HttpError, Request, Response, ToolError

from . import profile as P, query
from .tools.common import loaded_text


def _clean(value):
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    return value


def install(app, desk) -> None:
    ws = desk.ws
    last: dict = {}  # the page's last query and chart, so a reload (or a new window) shows them again

    def tables(req: Request):
        return {"tables": ws.tables(), "settings": {"max_rows": desk.max_rows, "seconds": desk.seconds}}

    def rows(req: Request):
        got = desk.rows_page(req.arg("table"), req.int_arg("offset", 0, 0), req.int_arg("limit", 100, 1, 1000),
                             req.arg("sort"), req.arg("desc") in ("1", "true"))
        got["rows"] = [[_clean(v) for v in r] for r in got["rows"]]
        return got

    def profile(req: Request):
        return P.profile(ws, ws.resolve(req.arg("table")), seconds=max(60.0, desk.seconds))

    def run_query(req: Request):
        body = req.json() or {}
        limit = max(1, min(1000, int(body.get("limit") or 200)))
        got = query.run(ws, str(body.get("sql") or ""), limit=limit, offset=max(0, int(body.get("offset") or 0)),
                        seconds=desk.seconds, cancelled=req.cancelled)
        if str(body.get("table") or "") and not got.offset:
            if last.get("sql") != str(body.get("sql")):
                last.pop("chart", None)
            last.update(table=str(body.get("table")), sql=str(body.get("sql")))
        return {"columns": got.columns, "rows": [[_clean(v) for v in r] for r in got.rows], "total": got.total,
                "offset": got.offset, "seconds": got.seconds}

    def chart(req: Request):
        b = req.json() or {}
        y = b.get("y") or []
        made = desk.chart(str(b.get("kind") or "bar"), str(b.get("table") or ""), str(b.get("sql") or ""),
                        str(b.get("x") or ""), [y] if isinstance(y, str) else list(y), str(b.get("aggregate") or ""),
                        str(b.get("title") or ""), int(b.get("bins") or 20))
        if b.get("sql") and b.get("sql") == last.get("sql"):
            last["chart"] = dict(made, sql=last["sql"])
        return made

    def last_query(req: Request):
        if last.get("table") and last["table"] not in ws.table_names():
            last.clear()
        if last.get("chart") and not (desk.charts_dir() / last["chart"]["name"]).is_file():
            last.pop("chart")
        return last

    def chart_file(req: Request):
        name = req.params["name"]
        if not re.fullmatch(r"[A-Za-z0-9._-]+\.svg", name):
            raise HttpError(404, "no such chart")
        path = desk.charts_dir() / name
        if not path.is_file():
            raise HttpError(404, "no such chart")
        r = Response.file(path)
        r.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'"
        return r

    def start_load(path: Path, title: str, table: str = ""):
        def work(ctx):
            loaded = desk.load(path, ctx, table)
            return "\n".join(loaded_text(i) for i in loaded)
        job = desk.jobs.start("load", title, work)
        return {"job": job.id}

    def upload(req: Request):
        raw = Path(req.arg("name") or "upload.csv").name
        name = re.sub(r"[^\w.\- ]+", "_", raw).strip() or "upload.csv"
        if not req.body:
            raise HttpError(400, "the file is empty")
        folder = desk.uploads_dir()
        path = folder / name
        n = 2
        while path.exists():
            path = folder / f"{Path(name).stem}-{n}{Path(name).suffix}"
            n += 1
        path.write_bytes(req.body)
        return start_load(path, f"Load {raw}", re.sub(r"[^\w]+", "_", Path(raw).stem))

    def load(req: Request):
        body = req.json() or {}
        path = str(body.get("path") or "").strip().strip('"')
        if not path:
            raise HttpError(400, "give a path")
        if not Path(path).expanduser().exists():
            raise HttpError(404, f"there is no file or folder {path}")
        return start_load(Path(path), f"Load {Path(path).name}")

    def export(req: Request):
        b = req.json() or {}
        fmt = str(b.get("format") or "xlsx").lower()
        if fmt not in ("csv", "xlsx", "json"):
            raise HttpError(400, "format is csv, xlsx or json")
        table, sql = str(b.get("table") or ""), str(b.get("sql") or "")
        desk.source_sql(table, sql)
        job = desk.jobs.start("export", f"Export {table or 'query'} to {fmt}",
                              lambda ctx: desk.export(ctx, fmt, table, sql)["path"])
        return {"job": job.id}

    def forget(req: Request):
        b = req.json() or {}
        return {"removed": desk.forget([str(b.get("table") or "")])}

    app.route("GET", "api/tables", tables)
    app.route("GET", "api/rows", rows)
    app.route("GET", "api/profile", profile)
    app.route("POST", "api/query", run_query)
    app.route("POST", "api/chart", chart)
    app.route("GET", "api/last", last_query)
    app.route("GET", "api/charts/{name}", chart_file)
    app.route("POST", "api/upload", upload)
    app.route("POST", "api/load", load)
    app.route("POST", "api/export", export)
    app.route("POST", "api/forget", forget)
