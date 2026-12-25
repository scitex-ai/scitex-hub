"""Repository-root pytest configuration.

Only collection scope lives here; fixtures belong in tests/conftest.py.

collect_ignore is relative to THIS file, so it excludes exactly the
repository-root directories below and nothing under tests/. These names used
to sit in pyproject's norecursedirs, whose patterns match a directory's
basename at any depth, which also skipped tests/scripts/ and
tests/deployment/ in every run, required CI included.
"""

collect_ignore = ["data", "docs", "scripts", "static", "deployment"]
