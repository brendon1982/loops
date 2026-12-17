"""Probe: wrap a Go method in the fixture with defer/recover."""
import shutil
import tempfile
from pathlib import Path

from tools.code import get_tree
from tools.code_wrap_node import code_wrap_node

tmp = tempfile.mkdtemp()
root = Path(tmp)
shutil.copyfile("tests/fixtures/code_tools/go_sample.go", root / "go_sample.go")
get_tree(root / "go_sample.go")
res = code_wrap_node(
    "go_sample.go", "method_declaration", "Greet", "try_except",
    root, except_clause="rec",
)
print(res)
print("-----")
src = (root / "go_sample.go").read_text(encoding="utf-8")
print(src[src.index("// FIXME"):src.index("func main")])
