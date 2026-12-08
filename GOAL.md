# Goal

Investigate why we are getting these warnings when running the test chat engine and fix it.

```
[ralph]   step 10: cd ralphman && python -m unittest tests.test_chat_engine -v 2>&1 | tail -25
[ralph]   step 10: run_command -> exit=0 2.06s
exit_code: 0
duration: 2.06s
output:
ResourceWarning: Enable tracemalloc to get the object allocation traceback

C:\Users\Brendon Page\AppData\Local\Python\pythoncore-3.15-64\Lib\pathlib\__init__.py:333: ResourceWarning: unclosed database in <sqlite3.Connection object at 0x0000020D878E8900>

  @property

ResourceWarning: Enable tracemalloc to get the object allocation traceback

C:\Users\Brendon Page\AppData\Local\Python\pythoncore-3.15-64\Lib\pathlib\__init__.py:333: ResourceWarning: unclosed database in <sqlite3.Connection object at 0x0000020D878E89E0>

  @property

ResourceWarning: Enable tracemalloc to get the object allocation traceback

C:\Users\Brendon Page\AppData\Local\Python\pythoncore-3.15-64\Lib\pathlib\__init__.py:333: ResourceWarning: unclosed database in <sqlite3.Connection object at 0x0000020D878E8AC0>

  @property

ResourceWarning: Enable tracemalloc to get the object allocation traceback

C:\Users\Brendon Page\AppData\Local\Python\pythoncore-3.15-64\Lib\pathlib\__init__.py:333: ResourceWarning: unclosed database in <sqlite3.Connection object at 0x0000020D878E8BA0>

  @property

ResourceWarning: Enable tracemalloc to get the object allocation traceback

C:\Users\Brendon Page\AppData\Local\Python\pythoncore-3.15-64\Lib\pathlib\__init__.py:333: ResourceWarning: unclosed database in <sqlite3.Connection object at 0x0000020D878E8C80>

  @property

ResourceWarning: Enable tracemalloc to get the object allocation traceback

C:\Users\Brendon Page\AppData\Local\Python\pythoncore-3.15-64\Lib\pathlib\__init__.py:333: ResourceWarning: unclosed database in <sqlite3.Connection object at 0x0000020D878E8D60>

  @property

ResourceWarning: Enable tracemalloc to get the object allocation traceback

ok



----------------------------------------------------------------------

Ran 13 tests in 1.799s
```

## Acceptance criteria

- Running the tests no longer gives unclosed database warnings.
