"""Config example, scaffold and request ids stay in step with the code."""

import importlib.util
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.cli.new_tool import create_tool
from app.core.config import Settings
from app.main import app

ROOT = Path(__file__).resolve().parent.parent


def test_env_example_lists_every_setting():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    listed = set(re.findall(r"^# ([A-Z][A-Z0-9_]+)=", text, re.MULTILINE))
    assert listed == set(Settings.model_fields)


async def test_scaffolded_tool_runs(tmp_path):
    folder = create_tool("demo_thing", tools_dir=tmp_path)
    spec = importlib.util.spec_from_file_location("demo_tool", folder / "tool.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (await module.DemoThingTool().execute("hi")).output == "hi"
    with pytest.raises(FileExistsError):
        create_tool("demo_thing", tools_dir=tmp_path)


@pytest.mark.parametrize("name", ["../x", "Bad", "1st", "a-b"])
def test_scaffold_rejects_bad_names(tmp_path, name):
    with pytest.raises(ValueError):
        create_tool(name, tools_dir=tmp_path)


def test_responses_carry_a_request_id():
    assert len(TestClient(app).get("/health").headers["x-request-id"]) == 8
