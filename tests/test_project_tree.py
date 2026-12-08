"""The project tree the file explorer reads one folder at a time."""

import pytest
from fastapi.testclient import TestClient

from app.api.routes import project as project_routes
from app.core.config import settings
from app.main import app
from app.storage.db import storage

client = TestClient(app)


@pytest.fixture
def session_in(tmp_path):
    (tmp_path / "src" / "deep").mkdir(parents=True)
    (tmp_path / "src" / "app.py").write_text("print('hi')\n")
    (tmp_path / "src" / "deep" / "x.py").write_text("x = 1\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "README.md").write_text("# hi\n")
    (tmp_path / "a.txt").write_text("a\n")
    (tmp_path / ".env").write_text("SECRET=1\n")
    (tmp_path / "node_modules").mkdir()
    return storage.create_session(settings.DEFAULT_USER_ID, project_root=str(tmp_path))[
        "session_id"
    ]


def _tree(session_id, path=".", depth=0):
    return client.get(f"/sessions/{session_id}/project/tree", params={"path": path, "depth": depth})


def test_one_level_lists_folders_first_then_files(session_in):
    body = _tree(session_in).json()
    assert [(e["name"], e["type"]) for e in body["entries"]] == [
        ("docs", "dir"),
        ("src", "dir"),
        ("a.txt", "file"),
        ("README.md", "file"),
    ]
    assert body["truncated"] is False


def test_hidden_files_and_skipped_folders_are_left_out(session_in):
    names = {e["name"] for e in _tree(session_in).json()["entries"]}
    assert ".env" not in names and "node_modules" not in names


def test_opening_a_folder_lists_only_its_direct_children(session_in):
    entries = _tree(session_in, "src").json()["entries"]
    assert [e["path"] for e in entries] == ["src/deep", "src/app.py"]


def test_deeper_depth_includes_grandchildren(session_in):
    paths = [e["path"] for e in _tree(session_in, "src", depth=1).json()["entries"]]
    assert "src/deep/x.py" in paths


def test_a_huge_folder_is_cut_and_flagged(session_in, monkeypatch):
    monkeypatch.setattr(project_routes, "MAX_TREE_ENTRIES", 2)
    body = _tree(session_in).json()
    assert len(body["entries"]) == 2
    assert body["truncated"] is True


def test_paths_cannot_leave_the_project(session_in):
    assert _tree(session_in, "..").status_code == 400
    assert _tree(session_in, "../../etc").status_code == 400


def test_a_symlink_out_of_the_project_cannot_be_opened(session_in, tmp_path):
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("nope\n")
    (tmp_path / "link").symlink_to(outside, target_is_directory=True)
    assert _tree(session_in, "link").status_code == 400


def test_missing_folder_is_404(session_in):
    assert _tree(session_in, "nope").status_code == 404
