# code_outline demo

Outline of real repo files, produced by calling `tools.code_outline.code_outline` directly (the tool is not registered yet).

## ralphman/scheduler.py

```
class Scheduler (77-354)
method Scheduler::__init__ (90-107)
method Scheduler::is_running (112-115)
method Scheduler::current_card_id (118-121)
method Scheduler::start (123-131)
method Scheduler::stop (133-146)
method Scheduler::stop_current (148-160)
method Scheduler::recover (164-180)
method Scheduler::_run (184-192)
method Scheduler::_next_todo_card (194-217)
method Scheduler::_order_key (219-224)
method Scheduler::_eligible (226-236)
method Scheduler::_run_card (238-253)
method Scheduler::_run_in_worker (255-280)
method Scheduler::_run_in_worker::target (265-269)
method Scheduler::_apply_result (282-304)
method Scheduler::_notify_done (306-318)
method Scheduler::_notify_failed (320-328)
method Scheduler::_set_card_fields (332-354)
class _FailedResult (357-364)
method _FailedResult::__init__ (360-364)
```

## tools/code/ts_adapter.py

```
function _language_for_spec (37-44)
function _parser_for_path (47-51)
function parse_file (54-62)
function parse_source (65-81)
function query_nodes (84-95)
function node_text (98-100)
function node_range (103-114)
function node_kind (117-119)
function parse_errors (122-147)
class HandleResolutionError (155-169)
method HandleResolutionError::__init__ (164-169)
function _definition_name (172-177)
function _qualified_name (180-190)
function _iter_definitions (193-200)
function _all_handles (203-212)
function resolve_handle (215-255)
```

## tests/test_code_tools_outline.py

```
function outline (22-24)
class SampleOutlineTests (27-58)
method SampleOutlineTests::test_exact_entries_and_ranges (28-39)
method SampleOutlineTests::test_ranges_point_at_real_source_lines (41-53)
method SampleOutlineTests::test_decorated_function_not_double_counted (55-58)
class BrokenFileTests (61-71)
method BrokenFileTests::test_partial_outline_with_warning (62-71)
class ErrorBehaviorTests (74-103)
method ErrorBehaviorTests::test_unsupported_extension_is_actionable (75-82)
method ErrorBehaviorTests::test_missing_file (84-86)
method ErrorBehaviorTests::test_empty_path (88-90)
method ErrorBehaviorTests::test_path_escape_rejected (92-94)
method ErrorBehaviorTests::test_file_too_large_not_parsed (96-103)
class EntryCapTests (106-117)
method EntryCapTests::test_cap_truncates_and_reports_total (107-113)
method EntryCapTests::test_invalid_cap (115-117)
class PerformanceBudgetTests (120-157)
method PerformanceBudgetTests::test_500_line_file_under_budget (121-157)
```

## Notes on output quality

The outline is exactly what a small model needs before reading a file: one compact line per definition with a qualified name and a 1-based inclusive line range, so it can jump straight to the region of interest with `read_file` instead of pulling the whole file into context. Classes, methods, and top-level functions are distinguished by kind, decorated functions are unwrapped so the decorator line is not double-counted, and entries are sorted in source order. On these real files the output stays well under the 30-line budget for a ~500-line file, and the cached parse keeps repeated outlines of the same file far below the 50 ms budget. The main limitation is that signatures and docstrings are intentionally omitted -- if a name is ambiguous the model still needs one targeted `read_file` call, which is the intended trade-off.
