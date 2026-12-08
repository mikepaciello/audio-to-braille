"""Shared test setup: run from the project folder so imports work."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

# Never let tests reach real services, and ignore any local .env settings
# (python-dotenv never overrides a variable that is already set).
TEST_SETTINGS = {
    "ANTHROPIC_API_KEY": "test-key",
    "BRAILLE_CLAUDE_MODEL": "claude-haiku-5-5",
    "BRAILLE_CLAUDE_EFFORT": "low",
    "BRAILLE_CLAUDE_TIMEOUT_SECONDS": "60",
    "RECALL_API_KEY": "",
    "RECALL_REGION": "us-west-2",
    "RECALL_WORKSPACE_VERIFICATION_SECRET": "",
    "BASE_URL": "http://localhost:8000",
}
os.environ.update(TEST_SETTINGS)
