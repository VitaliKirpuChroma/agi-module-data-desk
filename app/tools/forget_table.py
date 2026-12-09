"""forget_table: drops tables from the workspace (only the workspace's copy; source files are untouched)."""

from kit import Result, Tool, array, obj, string


class ForgetTable(Tool):
    name = "forget_table"
    title = "Forget tables"
    description = ("Delete tables from the workspace to free space or start over. Only the workspace's copy goes; the "
                   "files they were loaded from are not touched. Gives back what was removed.")
    input_schema = obj({
        "tables": array("Names of the tables to delete.", string("A table name."), min_items=1),
    }, required=["tables"])
    destructive = True
    idempotent = True

    def __init__(self, desk):
        self.desk = desk

    def run(self, args, ctx):
        gone = self.desk.forget(args["tables"])
        left = len(self.desk.ws.table_names())
        return Result(f"Removed {', '.join(gone)} from the workspace. {left} table{'s' if left != 1 else ''} left.",
                      data={"removed": gone})
