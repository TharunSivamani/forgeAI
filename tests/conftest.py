"""
Pytest configuration and shared fixtures.
"""

import os
import tempfile
from pathlib import Path

import pytest


@pytest.fixture
def temp_workspace():
    """Create a temporary workspace directory for tests."""
    with tempfile.TemporaryDirectory(prefix="forge-test-") as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def sample_project(temp_workspace):
    """Create a sample project structure for testing."""
    # Create some sample files
    (temp_workspace / "README.md").write_text("# Test Project\n")
    (temp_workspace / "main.py").write_text("print('hello')\n")
    (temp_workspace / "src").mkdir()
    (temp_workspace / "src" / "app.py").write_text("# App code\n")
    return temp_workspace


# Keep tests out of the real ./data and ~/.forgeai (must run before app imports).
_TEST_HOME = tempfile.mkdtemp(prefix="forge-test-home-")
os.environ["FORGE_HOME"] = _TEST_HOME
os.environ["FORGEAI_CONFIG"] = _TEST_HOME
# Tool tests run real commands on this machine, as the CLI does.
os.environ["ALLOW_LOCAL_EXEC"] = "true"
# Tests must not call out to a real model provider at startup.
os.environ["MODEL_LIST_WARMUP"] = "false"
# Tests that are not about approvals must not stop to wait for one.
os.environ["APPROVAL_MODE"] = "auto"
