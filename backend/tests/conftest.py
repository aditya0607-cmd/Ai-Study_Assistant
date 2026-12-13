import os
import tempfile
from pathlib import Path

# Must run before any `app` import: settings and the engine are process-wide.
TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="ai-study-test-"))
os.environ["DATABASE_URL"] = (
    f"sqlite+aiosqlite:///{(TEST_DATA_DIR / 'test.db').as_posix()}"
)
os.environ["STORAGE_DIR"] = str(TEST_DATA_DIR / "uploads")
os.environ["NVIDIA_API_KEY"] = ""
