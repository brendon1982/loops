# Goal 72: Add shell grammar dependencies to requirements

Add `tree-sitter-bash` and `tree-sitter-powershell` to
`requirements.txt` so the shell intent parsing (goal 73) has its
grammars available.

## What to do

### 1. Update `requirements.txt`

Add these two lines (pinned, same style as existing entries):

```
tree-sitter-bash==0.25.1
tree-sitter-powershell==0.26.4
```

Keep `tree-sitter-go==0.25.0` (it's used by the Go language plugin
from goal 62).

### 2. Verify installation

Run `pip install -r requirements.txt` and verify all four tree-sitter
packages import cleanly:

```python
import tree_sitter
import tree_sitter_python
import tree_sitter_javascript
import tree_sitter_go
import tree_sitter_bash
import tree_sitter_powershell
```

### 3. Update README dependency section

If the README has a dependencies section, add the new packages.

## Constraints

- This is a trivial goal — do not over-engineer it.
- Do not change any code beyond `requirements.txt` and README.
- Run the full test suite before completing (to verify nothing
  breaks from the new dependencies).
- Commit only when the goal is fully achieved and verified.