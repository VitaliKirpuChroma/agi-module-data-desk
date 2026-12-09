"""The tools Data Desk gives the agent, each in its own file."""

from .clean_table import CleanTable
from .create_chart import CreateChart
from .export_table import ExportTable
from .forget_table import ForgetTable
from .list_tables import ListTables
from .load_file import LoadFile
from .make_pivot import MakePivot
from .profile_table import ProfileTable
from .query_data import QueryData


def all_tools(desk):
    return [LoadFile(desk), ListTables(desk), ProfileTable(desk), QueryData(desk), MakePivot(desk),
            CleanTable(desk), CreateChart(desk), ExportTable(desk), ForgetTable(desk)]
