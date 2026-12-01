"""Every test run keeps the app's data in a scratch folder of its own, never the live store.

The runner reads ``SHARED_MEMORIES_DATA_DIR`` once, when it is imported, and test modules import it as they are
collected, so the variable is set here, before any of them.
"""

import os
import shutil
import tempfile
from pathlib import Path

import pytest

_SCRATCH_DATA = Path(tempfile.mkdtemp(prefix="shared-memories-test-"))
os.environ["SHARED_MEMORIES_DATA_DIR"] = str(_SCRATCH_DATA)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    shutil.rmtree(_SCRATCH_DATA, ignore_errors=True)
