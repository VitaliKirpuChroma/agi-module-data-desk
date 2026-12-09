"""Data Desk's composition root: build(cfg) wires the workspace, the tools, the jobs and the page; run directly it serves them."""

from pathlib import Path

from kit import App, Config, HttpAgi, Jobs, ToolRegistry, serve

from app import routes
from app.desk import Desk
from app.sqlfuncs import FUNCTIONS_HELP
from app.tools import all_tools

INSTRUCTIONS = ("Data Desk keeps loaded files as SQLite tables. Load with load_file, look with list_tables and "
                "profile_table, answer with query_data (exact numbers; never guess from samples), then make_pivot, "
                "create_chart, clean_table or export_table. " + FUNCTIONS_HELP)


def build(cfg: Config, agi=None) -> App:
    jobs = Jobs(workers=2)
    desk = Desk(cfg, agi if agi is not None else HttpAgi(cfg.agi_url, cfg.key), jobs)
    app = App(cfg, ToolRegistry(all_tools(desk)), instructions=INSTRUCTIONS, jobs=jobs)
    app.page(Path(__file__).resolve().parent / "ui", subtitle="Load a file, ask in SQL, chart and export")
    routes.install(app, desk)
    app.desk = desk
    return app


if __name__ == "__main__":
    serve(build(Config.from_env()))
