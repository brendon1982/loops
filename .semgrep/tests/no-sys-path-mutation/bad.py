# Bad: a new sys.path mutation outside the sanctioned bootstrap must be
# caught (bad.py sits in the rule's include scope, outside every
# exclude; bootstrap.py itself is excluded as the sanctioned seam).
import sys

# ruleid: no-sys-path-mutation
sys.path.insert(0, "/nowhere")
