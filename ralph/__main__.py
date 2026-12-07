"""Allow ``python -m ralph`` to run the loop."""

from .main import main

if __name__ == "__main__":
    raise SystemExit(main())
