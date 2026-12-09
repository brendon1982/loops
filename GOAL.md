# Goal

I'm getting this error when launching ralphman web server
```
Traceback (most recent call last):
  File "C:\systems\loops\ralphman\chats.py", line 27, in <module>
    from ralphman.migrations import chat_migrations
ModuleNotFoundError: No module named 'ralphman'

During handling of the above exception, another exception occurred:

Traceback (most recent call last):
  File "C:\systems\loops\ralphman\server.py", line 28, in <module>
    import board_api
  File "C:\systems\loops\ralphman\board_api.py", line 20, in <module>
    import paths
  File "C:\systems\loops\ralphman\paths.py", line 15, in <module>
    from chats import ChatStore
  File "C:\systems\loops\ralphman\chats.py", line 29, in <module>
    import chat_migrations
ModuleNotFoundError: No module named 'chat_migrations'
```
Investigate and fix it.


## Definition of done

- Ralphman server launches
- All tests pass.
