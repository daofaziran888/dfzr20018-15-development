"""pytest 夹具：在导入 app 之前指定独立临时数据库与后端路径。"""
import os
import sys
import tempfile

_BACKEND = "/workspace/backend"
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

_DB_FD, _DB_PATH = tempfile.mkstemp(prefix="patrol-pytest-", suffix=".sqlite3")
os.close(_DB_FD)
os.environ["WORKBENCH_DB"] = _DB_PATH
