"""Documentation checks for the compositor WP1 linear save/display boundary (pinned in plans/compositor-tests.md)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _has_all(text: str, tokens: list[str]) -> list[str]:
    lowered = text.lower()
    return [token for token in tokens if token.lower() not in lowered]


def _heading_section(text: str, contains: tuple[str, ...]) -> str:
    """The markdown section under the first heading containing every token in `contains`."""
    lines = text.splitlines()
    start = None
    level = None
    for index, line in enumerate(lines):
        match = re.match(r"^(#{1,6})\s+(.*)$", line)
        if start is None:
            if match and all(token in match.group(2).lower() for token in contains):
                start, level = index, len(match.group(1))
        elif match and len(match.group(1)) <= level:
            return "\n".join(lines[start:index])
    return "\n".join(lines[start:]) if start is not None else ""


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


def test_wp2_docs_define_alpha_contract_and_affected_families():
    docs = _read("docs/compositor.md")
    headings = re.findall(r"(?m)^#{1,6}\s+(.*)$", docs)
    assert any("alpha" in heading.lower() and "contract" in heading.lower() for heading in headings), \
        "docs/compositor.md has no alpha/image contract heading"
    section = _heading_section(docs, ("alpha", "contract"))
    assert section, "docs/compositor.md has no image/alpha contract section"
    lowered = section.lower()
    required = [
        "straight-alpha", "linear", "float32", "premultiplied", "epsilon", "1e-8", "porter-duff",
        "morphology", "rgba", "colour", "hidden rgb", "intentional", "filters", "resampling",
        "compositing", "keying", "matte", "coverage test", "classification guard", "wp4",
    ]
    missing = [token for token in required if token not in lowered]
    assert not missing, f"docs/compositor.md image/alpha contract is missing {missing}"
    assert "intentional appearance change" in lowered
    assert "wp4" in lowered and "colour" in lowered and "appearance" in lowered
    for stale in (
        r"morpholog\w*[^.]{0,70}\bchanges?\s+only\s+(?:the\s+)?alpha",
        r"morpholog\w*[^.]{0,70}\baffects?\s+only\s+(?:the\s+)?alpha",
        r"\bblending\s+is\s+alpha-only\b",
        r"\bblend\s+is\s+alpha-only\b",
    ):
        assert re.search(stale, lowered) is None, f"stale alpha claim in docs/compositor.md: {stale}"


def test_wp2_task_state_log_and_suite():
    state = _read("TASK_STATE.md")
    wp2_sections = [section for section in state.split("\n## ") if "wp2" in section.lower()]
    assert wp2_sections, "TASK_STATE.md has no WP2 section"
    section = "\n".join(wp2_sections)
    lowered = section.lower()
    for task in ("wp2-1", "wp2-2", "wp2-3", "wp2-4", "wp2-5", "wp2-6", "wp2-7", "wp2-8"):
        assert task in lowered, f"TASK_STATE.md WP2 log is missing {task}"
    assert "complete" in lowered
    assert "pytest" in lowered and "passed" in lowered
    assert "tests/test_compositor_alpha.py" in section
    assert "tests/test_compositor.py" in section and "tests/test_compositor_typed.py" in section
    assert "exit" in lowered
    assert "fringe" in lowered and "opaque" in lowered

    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "tests/test_compositor_alpha.py", "tests/test_compositor.py",
         "tests/test_compositor_typed.py"],
        cwd=ROOT, capture_output=True, text=True, check=False, env=env)
    assert completed.returncode == 0, completed.stdout + completed.stderr
