"""Documentation checks for the compositor WP1 linear save/display boundary (pinned in plans/compositor-tests.md)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _has_all(text: str, tokens: list[str]) -> list[str]:
    lowered = text.lower()
    return [token for token in tokens if token.lower() not in lowered]


def test_wp1_docs_describe_linear_exr_and_display_registry():
    docs = _read("docs/compositor.md")
    saving = docs.lower().split("## saving", 1)[1].split("\n## ", 1)[0] if "## saving" in docs.lower() else docs

    missing = _has_all(saving, [
        "scene-linear", "exr", "associated", "premultiplied", "hdr",
        "32-bit float", "16-bit half", "display-transform registry", "standard srgb",
        "recipe", "save_linear_image", "compositor/display_transform",
        "renderer output", "unchanged",
    ])
    assert not missing, f"docs/compositor.md Saving section is missing {missing}"

    preview_and_save = _has_all(saving, ["preview", "save"])
    assert not preview_and_save, f"docs/compositor.md Saving section is missing {preview_and_save}"
    assert "saved as display-referred 16-bit" not in docs.lower()


def test_wp1_task_state_has_wp1_log():
    state = _read("TASK_STATE.md")
    lowered = state.lower()
    assert "wp1" in lowered
    # A heading/section records WP1 completion and a test command / result.
    wp1_sections = [section for section in state.split("\n## ") if "wp1" in section.lower()]
    assert wp1_sections, "TASK_STATE.md has no WP1 section"
    section = "\n".join(wp1_sections).lower()
    assert "pytest" in section, "TASK_STATE.md WP1 log has no verification command"
    assert "passed" in section, "TASK_STATE.md WP1 log has no test result"
    # No claim that compositor EXR output is display-referred.
    collapsed = " ".join(state.split()).lower()
    assert "exr" in collapsed
    assert "saved as display-referred" not in collapsed
    assert "saving quantises to display-referred" not in collapsed
    for pattern in (r"\bexr\b[^.]{0,25}\b(is|are)\s+display-referred",
                    r"display-referred\s+(scene-linear\s+)?exr\b"):
        match = re.search(pattern, collapsed)
        assert match is None, f"TASK_STATE.md claims compositor EXR is display-referred: {match.group(0)!r}"
