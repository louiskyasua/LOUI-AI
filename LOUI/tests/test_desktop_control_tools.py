"""Tests for bounded desktop navigation and filename search."""

from pathlib import Path

from app.agent.desktop_control_tools import register_desktop_control_tools
from app.agent.tools import ToolRegistry


def test_find_files_returns_matching_file_within_depth(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "notes.txt").write_text("hello", encoding="utf-8")
    registry = ToolRegistry()
    register_desktop_control_tools(registry, tmp_path)
    spec = registry.get("find_computer_files")
    result = spec.handler({"path": str(tmp_path), "pattern": "*.txt", "max_depth": 2})
    assert "notes.txt" in result


def test_find_files_skips_protected_directories(tmp_path):
    protected = tmp_path / ".ssh"
    protected.mkdir()
    (protected / "id_rsa.txt").write_text("secret", encoding="utf-8")
    registry = ToolRegistry()
    register_desktop_control_tools(registry, tmp_path)
    result = registry.get("find_computer_files").handler(
        {"path": str(tmp_path), "pattern": "*.txt", "max_depth": 3}
    )
    assert "id_rsa.txt" not in result


def test_open_location_rejects_path_outside_home(tmp_path):
    registry = ToolRegistry()
    register_desktop_control_tools(registry, tmp_path / "home")
    outside = tmp_path / "outside.txt"
    outside.write_text("no", encoding="utf-8")
    spec = registry.get("open_computer_location")
    try:
        spec.handler({"path": str(outside)})
    except ValueError:
        pass
    else:
        raise AssertionError("outside path should be rejected")
