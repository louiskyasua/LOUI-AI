"""Tests for static desktop UI assets."""

from pathlib import Path
import xml.etree.ElementTree as ET


def test_floating_mascot_svg_is_valid_and_branded():
    asset = Path(__file__).parents[1] / "app" / "ui" / "assets" / "loui_mascot.svg"
    root = ET.parse(asset).getroot()

    assert root.tag.endswith("svg")
    labels = " ".join(node.text or "" for node in root.iter())
    assert "LOUI" in labels
    assert any((node.text or "") == "10" for node in root.iter())
