"""Documentation checks for the compositor WP1 linear save/display boundary (pinned in plans/compositor-tests.md)."""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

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


def test_wp3_docs_document_domain_policies_and_dimension_nodes():
    docs = _read("docs/compositor.md")
    lowered = docs.lower()

    missing = _has_all(docs, ["inherit", "generator", "explicit", "combine", "data"])
    assert not missing, f"docs/compositor.md is missing domain policy names {missing}"
    assert "domainpolicy" in lowered or "domain_policies" in lowered
    assert "domain_input" in lowered and "primary input socket" in lowered
    assert "fit_aux_inputs" in lowered

    explicit = ["crop", "resize", "reformat", "rotate90", "tile", "border_extend"]
    missing = _has_all(docs, explicit)
    assert not missing, f"docs/compositor.md is missing explicit geometry kinds {missing}"
    assert "8192" in lowered and "max_image_dimension" in lowered
    for formula in ("(2*w*x)", "(w*x)", "x0 = min(w-1", "x1 = min(w"):
        assert formula in lowered, f"docs/compositor.md is missing explicit dimension formula {formula!r}"
    for default in ("width=1920", "height=1080", "x=2", "y=2", "left=right=top=bottom=16", "turns=0°"):
        assert default in lowered, f"docs/compositor.md is missing explicit geometry default {default!r}"

    # Generators always use source/reference resolution and do not inherit a resized canvas.
    assert "source/reference resolution" in lowered
    assert "generators do not inherit" in lowered
    assert "unrelated resize" in lowered

    # Combine table names every domain socket and the primary-socket rule.
    for socket in ("`bg`", "`b`", "`a`", "`image_a`", "`r`", "`h`", "`input`", "`input1`"):
        assert socket in lowered, f"docs/compositor.md combine table is missing {socket}"
    for kind in ("mix", "merge", "mask_combine", "z_combine", "combine_rgba", "combine_hsva",
                 "copy_alpha", "switch", "math"):
        assert f"`{kind}`" in lowered, f"docs/compositor.md combine table is missing {kind}"

    # The migration note calls out the intentional appearance / dimension change.
    assert "intentional dimension/appearance change" in lowered
    assert "old graphs" in lowered and "implicit stretching" in lowered
    assert "explicit `resize` or `reformat`" in lowered

    # Shape-failure reporting is documented via the WP3-7 diagnostic contract.
    for token in ("evaluationdiagnostic", "evaluationerror", "shape failure", "shape-failure",
                  "graphevaluator", "diagnostics"):
        assert token in lowered, f"docs/compositor.md is missing diagnostic token {token!r}"

    # No stale claim that arbitrary outputs are always stretched back to source resolution.
    for stale in (
        r"\boutputs?\s+(?:is|are)\s+always\s+(?:stretched|resized|rescaled)\s+to\s+(?:the\s+)?source",
        r"\bevaluation\s+(?:always\s+)?(?:stretches|resizes|rescales)\s+(?:every|all)\s+outputs?",
        r"\bevery\s+output\s+is\s+stretched\s+back\s+to\s+(?:the\s+)?source",
    ):
        assert re.search(stale, lowered) is None, f"stale dimension claim in docs/compositor.md: {stale}"


def test_wp3_task_state_log_and_verification_command():
    state = _read("TASK_STATE.md")
    sections = [section for section in state.split("\n## ")[1:]
                if "wp3" in section.splitlines()[0].lower()]
    assert sections, "TASK_STATE.md has no WP3 section heading"
    section = "\n".join(sections)
    title = sections[0].splitlines()[0].lower()
    lowered = section.lower()
    assert "complete" in title and "in progress" not in title
    for task in ("wp3-1", "wp3-2", "wp3-3", "wp3-4", "wp3-5", "wp3-6", "wp3-7", "wp3-8"):
        assert task in lowered, f"TASK_STATE.md WP3 log is missing {task}"
    assert "pytest" in lowered and "passed" in lowered
    assert "tests/test_compositor_domain.py" in section
    for suite in ("tests/test_compositor.py", "tests/test_compositor_alpha.py",
                  "tests/test_compositor_typed.py", "tests/test_compositor_docs.py"):
        assert suite in section, f"TASK_STATE.md WP3 verification is missing {suite}"
    assert "QT_QPA_PLATFORM=offscreen" in section
    assert "exit" in lowered and "domain" in lowered


def test_wp4_docs_describe_colour_frame_read_image_undo_and_diagnostics():
    docs = _read("docs/compositor.md")
    lowered = docs.lower()
    flat = " ".join(docs.split()).lower()

    # The migration/appearance section exists and the old dangling cross-reference is gone.
    headings = re.findall(r"(?m)^#{1,6}\s+(.*)$", docs)
    assert any("wp4" in heading.lower() and "migration" in heading.lower() for heading in headings), \
        "docs/compositor.md has no WP4 migration notes heading"
    assert "colour-and-appearance notes" not in lowered, \
        "docs/compositor.md still points at the removed WP4 colour-and-appearance notes"
    assert "see the wp4 changes and migration notes below" in flat, \
        "docs/compositor.md alpha section does not cross-reference the migration notes"

    # Colour linearisation with the #808080 example and both approximate linear values.
    for token in ("#808080", "0.216", "0.2159", "display-coded", "linearis",
                  "white and black endpoints are unchanged", "linearised at consumption"):
        assert token in flat, f"docs/compositor.md colour notes are missing {token!r}"

    # Read Image: relative resolution against the source directory, stored path unchanged, diagnostics.
    for phrase in ("read image", "relative paths resolve against the source image's directory",
                   "stored parameter is never rewritten",
                   "missing, unreadable or undecodable file records one structured `read_image` diagnostic"):
        assert phrase in flat, f"docs/compositor.md Read Image notes are missing {phrase!r}"

    # Time: key retained as offset with default 0, output frame + offset, frame control default 0.
    for phrase in ("context.frame + offset", "default 0", "frame_spin", "never persisted", "session state"):
        assert phrase in flat, f"docs/compositor.md Time/frame notes are missing {phrase!r}"

    # Source switch keeps the graph and clears undo/redo.
    for phrase in ("keeps the node setup but clears the history",
                   "switching the source clears undo/redo"):
        assert phrase in flat, f"docs/compositor.md undo notes are missing {phrase!r}"

    # Diagnostics UI groups are documented.
    for token in ("diagnostics", "validation", "properties", "status bar"):
        assert token in lowered, f"docs/compositor.md diagnostics UI notes are missing {token!r}"

    # No stale claims about a silent fallback or history surviving a source switch.
    assert "silent transparent fallback" not in flat
    assert "undo history stays" not in flat


def test_wp4_task_state_log_and_verification():
    state = _read("TASK_STATE.md")
    wp4_sections = [section for section in state.split("\n## ") if "wp4" in section.lower()]
    assert wp4_sections, "TASK_STATE.md has no WP4 section"
    section = "\n".join(wp4_sections)
    lowered = section.lower()

    # WP4 completion is logged with a verification command and result.
    assert "pytest" in lowered, "TASK_STATE.md WP4 log has no verification command"
    assert "passed" in lowered, "TASK_STATE.md WP4 log has no test result"
    assert "QT_QPA_PLATFORM=offscreen" in section
    assert "wp4-8" in lowered and "complete" in lowered

    # The colour, frame and undo decisions are recorded.
    for token in ("colour", "frame", "undo"):
        assert token in lowered, f"TASK_STATE.md WP4 log is missing the {token} decision"

    # Both pinned-test updates are explicitly recorded, original function names retained.
    assert "test_read_image_node_is_optional_and_degrades_to_transparent" in section
    assert "test_setting_a_new_source_keeps_the_graph_and_its_history" in section
    assert "test_switching_the_source_keeps_the_node_setup_and_stores_it_for_the_new_path" in section
    assert "names retained" in lowered or "original function name retained" in lowered

    # The pinned ledger (§1.5) carries the owning WP4-2 / WP4-6 rows for both updates.
    spec = _read("plans/compositor-tests.md")
    ledger = _heading_section(spec, ("1.5", "ledger"))
    assert ledger, "plans/compositor-tests.md has no §1.5 pinned-test ledger"
    ledger_lowered = ledger.lower()
    assert "test_read_image_node_is_optional_and_degrades_to_transparent" in ledger
    assert "wp4-2" in ledger_lowered
    assert "test_setting_a_new_source_keeps_the_graph_and_its_history" in ledger
    assert "test_switching_the_source_keeps_the_node_setup_and_stores_it_for_the_new_path" in ledger
    assert "wp4-6" in ledger_lowered


def test_wp5_docs_document_async_cache_switch_mute_and_no_proxy():
    from fractalchemy import config

    docs = _read("docs/compositor.md")
    lowered = docs.lower()
    flat = " ".join(docs.split()).lower()

    required = [
        "window-owned", "qthreadpool.globalinstance()", "generation", "stale", "snapshot evaluation",
        "evaluation lifecycle", "config.compositor_eval_ms", "debounce",
        "per node", "per input pull", "not inside c or scipy calls", "per socket", "not per socket",
        "kind", "params", "ordered input fingerprints", "source_token", "source shape", "frame",
        "domain", "muted", "version", "lru", "byte budget", "fingerprint invalidation",
        "reload token", "no qsettings cache keys",
        "lazy", "required_inputs(kind, params)", "input{index}", "no fallback", "validation",
        "spliceable", "bypass", "kind=\"muted\"", "warning", "safe defaults",
        "wait_for_evaluation", "evaluate_sync", "test seams", "no sleeps",
        "draft proxy preview is deferred", "no proxy path",
        "config.compositor_cache_bytes",
    ]
    missing = _has_all(docs, required)
    assert not missing, f"docs/compositor.md WP5 notes are missing {missing}"

    # Constants in the prose match the shipped configuration.
    assert str(config.COMPOSITOR_EVAL_MS) in docs
    assert f"{config.COMPOSITOR_EVAL_MS} ms" in docs
    assert str(config.COMPOSITOR_CACHE_BYTES) in docs
    assert "256 mib" in lowered or "256 mib" in flat
    assert "256 * 1024 * 1024" not in docs or str(config.COMPOSITOR_CACHE_BYTES) == str(256 * 1024 * 1024)

    # The docs describe the session cache as memory-only and the no-proxy policy explicitly.
    assert "no qsettings cache keys" in lowered
    assert "draft proxy preview is deferred" in flat
    assert "no proxy path" in lowered or "no proxy array" in lowered or "no proxy" in lowered


def test_wp5_task_state_log_and_verification_command():
    state = _read("TASK_STATE.md")
    sections = [section for section in state.split("\n## ")[1:]
                if "wp5" in section.splitlines()[0].lower()]
    assert sections, "TASK_STATE.md has no WP5 section heading"
    section = "\n".join(sections)
    title = sections[0].splitlines()[0].lower()
    lowered = section.lower()
    assert "complete" in title and "in progress" not in title
    for task in ("wp5-1", "wp5-2", "wp5-3", "wp5-4", "wp5-5", "wp5-6", "wp5-7"):
        assert task in lowered, f"TASK_STATE.md WP5 log is missing {task}"
    assert "pytest" in lowered and "passed" in lowered
    assert "QT_QPA_PLATFORM=offscreen" in section
    for suite in ("tests/test_compositor_async.py", "tests/test_compositor_window.py",
                  "tests/test_compositor_typed.py", "tests/test_compositor.py"):
        assert suite in section, f"TASK_STATE.md WP5 verification is missing {suite}"
    for token in ("worker", "cache", "switch", "mute", "teardown guard",
                  "cooperative cancellation", "no sleeps"):
        assert token in lowered, f"TASK_STATE.md WP5 log is missing the {token!r} decision"
    assert "exit" in lowered


def test_wp6_docs_document_schema_v3_metadata_matrix_and_effects():
    from fractalchemy.compositor.effects import builtin_effects

    docs = _read("docs/compositor.md")
    lowered = docs.lower()
    flat = " ".join(docs.split()).lower()

    # Schema v3: exact top-level and node keys, the title key with its legacy alias, and both readers.
    assert "schema version 3" in flat
    assert "top level `version` (3), `counter`, `title`, `nodes` and `links`" in flat
    assert "each node `id`, `kind`, `x`, `y`, `params`, `title` and `muted`" in flat
    assert "title_override" in flat and "on-disk `title`" in flat
    assert "from_dict" in flat and "parse_graph_strict" in flat
    assert "tolerant reader" in flat and "strict reader" in flat

    # QSettings keys are documented and unchanged by graph files / effects.
    assert "compositor/graphs" in flat and "compositor/presets" in flat
    assert "presets and the preset store are untouched" in flat

    # The .fcomp.json envelope: exact format marker and integer version 3.
    assert ".fcomp.json" in flat
    assert "fractalchemy-compositor-graph" in flat
    assert "`version` is integer `3`" in flat

    # Embedded-graph metadata matrix: exactly PNG / EXR / SVG with the pinned keys.
    assert "png `text` keyword `fractalchemy_graph`" in flat
    assert "exr attribute `fractalchemy:graph`" in flat
    assert "<!--fractalchemy_graph" in flat
    assert "after the recipe comment" in flat
    assert "recipe-only formats (tiff, jpeg, webp, avif, heif, jxl, bmp) never carry or return it" in flat
    assert "read only the first comment/chunk" in flat

    # Effect fragment format: .fxe.json, the format marker, version 1, virtual I/O, fresh ids, one undo step.
    assert ".fxe.json" in flat
    assert "fractalchemy-compositor-effect" in flat
    assert "`version` is integer `1`" in flat
    assert "__effect_input__" in flat and "__effect_output__" in flat
    assert "fresh ids" in flat and "one undo step" in flat
    assert "exactly one external incoming and one external outgoing boundary link" in flat

    # Built-ins: package data, loaded/validated, never written; the table lists every name and title.
    assert "builtin_effects()" in flat
    assert "fresh validated copies" in flat
    assert "never writing files" in flat and "loading never writes files" in flat
    for fragment in builtin_effects():
        assert fragment.validate() == []
        assert fragment.name.lower() in lowered, f"docs miss built-in name {fragment.name!r}"
        assert fragment.title.lower() in lowered, f"docs miss built-in title {fragment.title!r}"

    # Recovery is explicit-only, and Save Selection as Effect ships (WP7-8).
    assert "recovery is explicit-only" in flat
    assert "never reads embedded graphs or auto-recovers" in flat
    assert "save selection as effect" in flat and "virtual" in flat and "warns once with the reason" in flat

    # No claim that a recipe-only format embeds graph JSON.
    for fmt in ("tiff", "jpeg", "webp", "avif", "heif", "jxl", "bmp"):
        claim = re.search(rf"\b{fmt}\b[^.]*\bembed[^.]*\bgraph\b", flat)
        assert claim is None, f"docs/compositor.md claims {fmt} embeds graph JSON: {claim.group(0)!r}"


def test_wp6_task_state_log_and_docs_builtin_names_synchronised():
    from fractalchemy.compositor.effects import builtin_effects

    state = _read("TASK_STATE.md")
    sections = [section for section in state.split("\n## ")[1:]
                if "wp6" in section.splitlines()[0].lower()]
    assert sections, "TASK_STATE.md has no WP6 section heading"
    section = "\n".join(sections)
    title = sections[0].splitlines()[0].lower()
    assert "complete" in title and "in progress" not in title
    lowered = section.lower()
    for task in ("wp6-1", "wp6-2", "wp6-3", "wp6-4", "wp6-5", "wp6-6", "wp6-7", "wp6-8"):
        assert task in lowered, f"TASK_STATE.md WP6 log is missing {task}"
    assert "pytest" in lowered and "passed" in lowered
    assert "QT_QPA_PLATFORM=offscreen" in section
    assert "exit" in lowered
    for suite in ("tests/test_compositor_io.py", "tests/test_compositor_effects.py",
                  "tests/test_compositor_window.py", "tests/test_compositor.py",
                  "tests/test_compositor_typed.py", "tests/test_final_render.py"):
        assert suite in section, f"TASK_STATE.md WP6 verification is missing {suite}"

    # The docs list every built-in name/title returned by builtin_effects(), and every built-in validates.
    docs = " ".join(_read("docs/compositor.md").split()).lower()
    for fragment in builtin_effects():
        assert fragment.name.lower() in docs, f"docs miss built-in name {fragment.name!r}"
        assert fragment.title.lower() in docs, f"docs miss built-in title {fragment.title!r}"
        assert fragment.validate() == [], f"built-in {fragment.name!r} does not validate"
    assert "fresh validated copies" in docs

    # The docs never claim a recipe-only format embeds graph JSON.
    for fmt in ("tiff", "jpeg", "webp", "avif", "heif", "jxl", "bmp"):
        claim = re.search(rf"\b{fmt}\b[^.]*\bembed[^.]*\bgraph\b", docs)
        assert claim is None, f"docs/compositor.md claims {fmt} embeds graph JSON: {claim.group(0)!r}"


def test_wp7_docs_document_inspect_display_shortcuts_and_editor_rules():
    docs = _read("docs/compositor.md")
    flat = " ".join(docs.split()).lower()

    # Display transform: the shared toolbar combo, the registry key, the only initial transform, and
    # preview/LDR-only effect — changing it never re-evaluates the graph and never touches EXR.
    assert "compositor/display_transform" in flat
    assert "display_transform_combo" in flat
    assert "standard srgb" in flat
    assert "ldr saves go through the **display-transform registry**" in flat
    assert "no display coding" in flat                                   # EXR stays scene-linear
    assert "without re-evaluating the graph" in flat

    # Inspect viewer: A/B semantics, independent fits, channel views, checker, readout formula and
    # precision, the window action, and the explicit no-evaluation statement (no stale claim that
    # inspecting evaluates the graph).
    assert "view ▸ inspect viewer" in flat
    assert "side **a** is the raw loaded source image" in flat
    assert "side **b** the active output's raw composite" in flat
    assert "each fitted independently" in flat and "fit or 100%, with pan" in flat
    assert "checkerboard" in flat
    assert "rgb/r/g/b/a/luma" in flat
    assert "pixel_readout" in flat and "readout_text" in flat
    assert "0.2126·r + 0.7152·g + 0.0722·b" in flat
    assert "full float precision" in flat
    assert "never runs a second evaluation" in flat

    # Editor conveniences: multi-selection ordering/undo/protected rules, the mute shortcut, the
    # canvas-focused copy/paste formats, and the Save Selection as Effect boundary contract.
    assert "the primary is always the last of `selected_ids`" in flat
    assert "duplicate copies only the primary node" in flat
    assert "skipping the protected nodes" in flat
    assert "one undo step" in flat
    assert "the input and output nodes cannot be muted" in flat
    assert "warning diagnostic" in flat
    assert "with the canvas focused" in flat
    assert "application/x-fractalchemy-compositor-nodes+json" in flat
    assert "fractalchemy_compositor_nodes:v1" in flat
    assert "only the links between them" in flat
    assert "fresh ids" in flat and "32 px" in flat
    assert "reporting skipped protected nodes" in flat
    assert "save selection as effect" in flat
    assert "exactly one incoming and one outgoing boundary link" in flat
    assert ".fxe.json" in flat

    # The shortcut list matches the actual bindings, with the platform Ctrl/Cmd note.
    assert "### shortcuts" in flat
    for token in ("`shift`+`a`", "`ctrl`+`z` / `ctrl`+`shift`+`z`", "`ctrl`+`r`",
                  "`ctrl`+`s` / `ctrl`+`shift`+`s`", "`delete` / `backspace`", "`m`", "`ctrl`+`d`",
                  "`ctrl`+`c` / `ctrl`+`v`", "`esc`", "`ctrl`+right-drag"):
        assert token in flat, f"docs/compositor.md shortcut list is missing {token!r}"
    assert "no window-level copy/paste/mute shortcuts" in flat
    assert "macos" in flat and "⌘" in flat and "control key (`⌃`)" in flat


def test_wp7_task_state_log_and_verification_command():
    state = _read("TASK_STATE.md")
    sections = [section for section in state.split("\n## ")[1:]
                if "wp7" in section.splitlines()[0].lower()]
    assert sections, "TASK_STATE.md has no WP7 section heading"
    section = "\n".join(sections)
    title = sections[0].splitlines()[0].lower()
    lowered = section.lower()
    assert "complete" in title and "in progress" not in title
    for task in ("wp7-1", "wp7-2", "wp7-3", "wp7-4", "wp7-5", "wp7-6", "wp7-7", "wp7-8", "wp7-9"):
        assert task in lowered, f"TASK_STATE.md WP7 log is missing {task}"
    assert "pytest" in lowered and "passed" in lowered
    assert "QT_QPA_PLATFORM=offscreen" in section
    for suite in ("tests/test_compositor_inspect.py", "tests/test_compositor_editor.py",
                  "tests/test_compositor_window.py", "tests/test_compositor_effects.py",
                  "tests/test_compositor.py", "tests/test_compositor_docs.py"):
        assert suite in section, f"TASK_STATE.md WP7 verification is missing {suite}"
    # The controls/shortcuts decisions and the teardown thread/timer guard are recorded.
    for token in ("canvas has focus", "no window-level copy/paste/mute shortcuts", "platform",
                  "teardown", "thread", "timer"):
        assert token in lowered, f"TASK_STATE.md WP7 log is missing the {token!r} decision"


# --- WP8-1: verification-fixture and guard audits ---------------------------------------------------------------------
_WP8_COMMAND = ("QT_QPA_PLATFORM=offscreen pytest -q tests/test_compositor.py tests/test_compositor_typed.py "
                "tests/test_compositor_window.py tests/test_compositor_domain.py tests/test_compositor_alpha.py "
                "tests/test_compositor_colour.py tests/test_compositor_async.py tests/test_compositor_io.py "
                "tests/test_compositor_effects.py tests/test_compositor_inspect.py tests/test_compositor_editor.py "
                "tests/test_compositor_docs.py tests/test_final_render.py")


def test_offscreen_setup_single_place_and_no_duplicate_fixtures():
    """Offscreen setup lives only in conftest (before the first import) and no test module redefines qapp."""
    # Obfuscated literals: this file is one of the scanned targets.
    marker = 'os.environ.setdefault("QT_QPA_' + 'PLATFORM", "offscreen")'
    qapp_def = "def " + "qapp("
    conftest = _read("tests/conftest.py")
    assert marker in conftest
    assert conftest.index(marker) < conftest.index("from fractalchemy")    # offscreen before anything imports Qt
    assert '@pytest.fixture(scope="session")\n' + qapp_def + "):" in conftest   # the session-scoped qapp is retained

    targets = sorted((ROOT / "tests").glob("test_compositor*.py")) + [ROOT / "tests" / "test_final_render.py"]
    for path in targets:
        text = path.read_text(encoding="utf-8")
        assert marker.split(",")[0] not in text, f"{path.name} repeats the offscreen setup"
        assert qapp_def not in text, f"{path.name} redefines the qapp fixture"


def test_compositor_tests_use_deterministic_wait_seam_no_sleeps():
    """No sleeps, qWait, wall-clock helpers or benchmark harnesses; every wait passes an explicit timeout."""
    sleep_call = "time." + "sleep("
    async_sleep = "asyncio." + "sleep("
    qwait = "QTest." + "qWait"
    evaluate_now = "_evaluate" + "_now"
    timer_stop = "_timer.stop(); _eval" + "uate()"
    benchmark_plugin = "pytest" + "-benchmark"
    mark_benchmark = "@pytest.mark." + "benchmark"

    targets = sorted((ROOT / "tests").glob("test_compositor*.py")) + [ROOT / "tests" / "test_final_render.py"]
    for path in targets:
        text = path.read_text(encoding="utf-8")
        for forbidden in (sleep_call, async_sleep, qwait, evaluate_now, timer_stop, benchmark_plugin, mark_benchmark):
            assert forbidden not in text, f"{path.name} contains the forbidden {forbidden!r}"
        for arg in re.findall(r"wait_for_evaluation\(([^)]*)\)", text):
            stripped = arg.strip()
            assert re.fullmatch(r"\d+(?:\.\d+)?", stripped), \
                f"{path.name}: wait_for_evaluation was called with {arg!r}, not an explicit positive timeout"
    assert not (ROOT / "benchmarks").exists()                           # no benchmark harness in the repository


def test_no_new_pytest_markers_unregistered_or_documented():
    """Every marker used by the compositor suites is registered in pytest.ini, and the docs carry the command."""
    registered = {"skip", "skipif", "parametrize", "xfail", "filterwarnings"}
    pytest_ini = _read("pytest.ini")
    for line in pytest_ini.splitlines():
        match = re.match(r"\s+([a-z_]+):", line)
        if match:
            registered.add(match.group(1))
    assert {"quit_prompt", "slow"} <= registered                        # the pre-existing markers stay registered

    used: set[str] = set()
    targets = sorted((ROOT / "tests").glob("test_compositor*.py")) + [ROOT / "tests" / "test_final_render.py"]
    for path in targets:
        used |= set(re.findall(r"@pytest\.mark\.(\w+)", path.read_text(encoding="utf-8")))
    assert used <= registered, f"unregistered markers: {sorted(used - registered)}"
    for forbidden in ("compositor_slow", "compositor_gui", "benchmark"):
        assert forbidden not in used and forbidden not in pytest_ini.lower()

    docs = " ".join(_read("docs/compositor.md").split())
    assert " ".join(_WP8_COMMAND.split()) in docs                       # the exact offscreen command is documented


def test_stable_call_count_cache_reuse_lazy_switch_evidence():
    """The WP5 call-count evidence tests carry no wall-clock timing of any kind."""
    import ast

    source = _read("tests/test_compositor_async.py")
    tree = ast.parse(source)
    functions = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    forbidden = ["time." + "sleep(", "time.monotonic", "time.perf_counter", "QTest." + "qWait", "benchmark"]
    for name in ("test_shared_upstream_computed_at_most_once_across_viewers",
                 "test_cache_reuses_unaffected_branch_across_jobs",
                 "test_lazy_switch_evaluates_only_selected_branch"):
        node = functions.get(name)
        assert node is not None, f"the {name!r} evidence test is missing"
        body = ast.get_source_segment(source, node)
        for token in forbidden:
            assert token not in body, f"{name} uses the wall-clock token {token!r}"


# --- WP8-2: the final README / docs consistency pass -------------------------------------------------------------------
def _markdown_headings(path: Path) -> list[str]:
    """The heading texts of a markdown file (fenced code blocks skipped)."""
    headings: list[str] = []
    fence = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            fence = not fence
            continue
        match = re.match(r"^#{1,6}\s+(.*)$", line) if not fence else None
        if match:
            headings.append(match.group(1))
    return headings


def _github_slug(heading: str) -> str:
    """The GitHub-style anchor slug of a heading (formatting removed, lowercased, punctuation gone, spaces → -)."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)
    text = re.sub(r"[`*]", "", text).lower()
    text = re.sub(r"[^\w\s-]", "", text)
    return text.replace(" ", "-")


def test_final_docs_cover_controls_nodes_storage_formats_and_limitations():
    docs = _read("docs/compositor.md")
    flat = " ".join(docs.split()).lower()

    # The overview names the headline features.
    for token in ("inspect viewer", "muted", "effects", "asynchronous"):
        assert token in flat, f"the docs overview is missing {token!r}"

    # Node and pipeline coverage.
    for token in ("context.frame + offset", "offset", "relative paths resolve against the source image's directory",
                  "diagnostic", "scene-linear", "display-transform", "linearised at consumption", "domain",
                  "mute", "builtin_effects", "inspect viewer", "frame control", "display_transform_combo"):
        assert token in flat, f"the docs are missing the coverage token {token!r}"

    # The storage keys, exactly.
    for key in ("compositor/graphs", "compositor/presets", "compositor/display_transform", "compositor/geometry"):
        assert f"`{key}`" in docs, f"the docs miss the storage key {key!r}"

    # The format support matrix and the recipe-only list.
    for token in ("fractalchemy_graph", "fractalchemy:graph", "<!--fractalchemy_graph",
                  "tiff", "jpeg", "webp", "avif", "heif", "jxl", "bmp"):
        assert token in flat, f"the format matrix is missing {token!r}"

    # The Known limitations section collects the deferred items.
    assert "## known limitations" in flat
    for token in ("no draft proxy preview", "cancellation granularity", "one-in/one-out", "protected nodes",
                  "not inside C or SciPy calls"):
        assert token.lower() in flat, f"the limitations are missing {token!r}"

    # The shortcut table and the offscreen test command (pinned above for WP7/WP8-1).
    assert "### shortcuts" in flat and "QT_QPA_PLATFORM=offscreen pytest -q".lower() in flat

    # No stale claims: EXR stays scene-linear, Read Image never fails silently, a source switch clears the undo
    # history, and context.frame adds the Time Offset.
    assert "display-referred exr" not in flat
    assert "rather than silently falling back" in flat and "vanishes without a word" in flat
    assert "clears the history" in flat and "switching the source clears undo/redo" in flat
    assert "context.frame + offset" in flat and "never rewritten" in flat


def test_readme_points_to_updated_compositor_docs_and_mentions_key_features():
    readme = _read("README.md")
    section = _heading_section(readme, ("compositor window",))
    assert section, "README.md has no Compositor window section"
    lowered = section.lower()

    link = re.search(r"\]\((docs/compositor\.md[^)]*)\)", section)
    assert link, "the README compositor section does not link to docs/compositor.md"
    assert (ROOT / "docs" / "compositor.md").exists()                 # the link target exists
    for token in ("linear EXR", "display transform", "inspect viewer", "effects", "mute", "async"):
        assert token.lower() in lowered, f"the README compositor section is missing {token!r}"

    # No stale claims from the docs list leak into the section.
    assert "display-referred exr" not in lowered
    assert "scene-linear" in lowered                                  # EXR stays scene-linear
    assert "clears the undo/redo history" in lowered                  # a source switch does not retain undo


def test_docs_internal_links_and_anchors_valid():
    """Every relative link in the README and the compositor docs resolves, anchors included."""
    link_pattern = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
    slug_cache: dict[Path, set[str]] = {}
    broken: list[str] = []
    for name in ("README.md", "docs/compositor.md"):
        path = ROOT / name
        text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.S)
        for target in link_pattern.findall(text):
            if target.startswith(("http://", "https://", "mailto:", "/")):
                continue                                              # external or site-absolute links are skipped
            relative, _, fragment = target.partition("#")
            resolved = (path.parent / relative) if relative else path
            if relative and not resolved.exists():
                broken.append(f"{name}: {target} (missing file)")
                continue
            if fragment:
                if resolved not in slug_cache:
                    slug_cache[resolved] = {_github_slug(heading) for heading in _markdown_headings(resolved)}
                if fragment not in slug_cache[resolved]:
                    broken.append(f"{name}: {target} (missing anchor)")
    assert not broken, "broken documentation links: " + "; ".join(broken)


def test_docs_symbols_keys_match_code_constants():
    """The documented keys and identifiers match the implementation exactly (no typo keys)."""
    from fractalchemy.compositor import clipboard, effects, io as io_module
    from fractalchemy.render import png_tiff
    from fractalchemy.ui.compositor import window as window_module

    docs = _read("docs/compositor.md")
    for actual, documented in ((io_module.GRAPHS_KEY, "compositor/graphs"),
                               (io_module.PRESETS_KEY, "compositor/presets"),
                               (io_module.DISPLAY_TRANSFORM_KEY, "compositor/display_transform"),
                               (window_module.GEOMETRY_KEY, "compositor/geometry"),
                               (png_tiff.PARAMETERS_KEY, "flame")):
        assert actual == documented, f"the code key {actual!r} differs from the documented {documented!r}"
        assert f"`{documented}`" in docs, f"the docs miss the exact key `{documented}`"

    flat = " ".join(docs.split())
    assert clipboard.MIME_TYPE in docs and clipboard.TEXT_PREFIX.strip() in docs
    assert effects.EFFECT_FORMAT in docs and "`version` is integer `1`" in flat
    assert effects.EFFECT_FORMAT in flat and '"fractalchemy-compositor-graph"' in docs
    assert "`fractalchemy_graph`" in docs and "`fractalchemy:graph`" in docs
    assert "<!--fractalchemy_graph" in docs


# --- WP8-3: migration/appearance notes and the pinned-test update ledger -----------------------------------------------
_WP8_COMPOSITOR_TEST_FILES = (
    "tests/test_compositor.py",
    "tests/test_compositor_typed.py",
    "tests/test_compositor_window.py",
    "tests/test_compositor_domain.py",
    "tests/test_compositor_alpha.py",
    "tests/test_compositor_colour.py",
    "tests/test_compositor_async.py",
    "tests/test_compositor_io.py",
    "tests/test_compositor_effects.py",
    "tests/test_compositor_inspect.py",
    "tests/test_compositor_editor.py",
    "tests/test_compositor_docs.py",
    "tests/test_final_render.py",
)
_WP8_CANONICAL_COMMAND = (
    "QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q "
    "tests/test_compositor.py tests/test_compositor_alpha.py tests/test_compositor_colour.py "
    "tests/test_compositor_typed.py tests/test_compositor_window.py tests/test_final_render.py "
    "tests/test_compositor_docs.py tests/test_compositor_domain.py tests/test_compositor_async.py "
    "tests/test_compositor_io.py tests/test_compositor_effects.py tests/test_compositor_inspect.py "
    "tests/test_compositor_editor.py"
)


def _function_source(path_relative: str, name: str) -> str:
    """The source of one function in a test module ('' when absent)."""
    text = _read(path_relative)
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(text, node) or ""
    return ""


def test_wp8_migration_appearance_section_has_all_required_notes_and_exact_values():
    docs = _read("docs/compositor.md")
    headings = _markdown_headings(ROOT / "docs" / "compositor.md")
    matches = [heading for heading in headings if "migration" in heading.lower() and "appearance" in heading.lower()]
    assert matches, "docs/compositor.md has no 'Migration and intentional appearance changes' heading"
    assert "migration and intentional appearance changes" in matches[0].lower()

    section = _heading_section(docs, ("migration", "appearance"))
    assert section, "the migration/appearance section is empty"
    plain = re.sub(r"[`*]", "", " ".join(section.split())).lower()

    required = {
        "(a) alpha": ("alpha-correct", "filters", "resampling", "compositing", "six-mode porter-duff",
                      "15 blend modes", "premultiplied rgba", "morphology", "intentional appearance correction",
                      "hidden rgb", "1e-8", "alpha_epsilon", "opaque grading and compositing outputs are numerically unchanged"),
        "(b) colour": ("#808080", "0.2159", "0.216", "0.2158605", "#ffffff", "#000000",
                       "white and black endpoints are unchanged", "color_space", "explicit",
                       "decode_colour_param", "never inserted automatically"),
        "(c) exr/display": ("scene-linear", "hdr", "save_linear_image", "associated", "premultiplied",
                            "depth 16 is half", "float16", "float32", "defaults to 32-bit float",
                            "explicit 16-bit pick preserved", "display-transform registry", "standard srgb",
                            "compositor/display_transform"),
        "(d) time/frame": ("old default 1 is gone", "default offset is 0", "context.frame + offset",
                           "never rewritten", "frame key", "frame control defaults to 0", "session state"),
        "(e) source switch": ("source switch keeps the graph", "clears undo/redo", "prior edits cannot be undone",
                              "same-path refresh keeps the history"),
        "(f) read image": ("relative paths resolve against the source image's directory", "never rewritten",
                           "stored unchanged", "read_image", "diagnostic", "transparent output"),
        "(g) schema/files": ("schema version 3", "counter", "title", "nodes", "links", "tolerant reader",
                             "strict reader", "parse_graph_strict", "compositor/graphs", "compositor/presets",
                             "compositor/display_transform", "compositor/geometry", "render-window handoffs",
                             ".fcomp.json", ".fxe.json", "fractalchemy_graph", "fractalchemy:graph",
                             "<!--fractalchemy_graph", "recipe-only", "no proxy path",
                             "draft proxy preview is deferred"),
        "(h) renderer unchanged": ("save_image", "saveoptions()", "depth 8", "quality 95", "flame",
                                   "graph_json", "outputpanel", "display-referred 16-bit", "unchanged"),
    }
    for label, tokens in required.items():
        missing = [token for token in tokens if token.lower() not in plain]
        assert not missing, f"the migration/appearance section {label} is missing {missing}"

    readme = _read("README.md")
    anchor = _github_slug(matches[0])
    assert f"docs/compositor.md#{anchor}" in readme, "README does not link the migration/appearance section"
    state = _read("TASK_STATE.md")
    assert matches[0].lower() in " ".join(state.split()).lower(), "TASK_STATE does not reference the section"

    combined = " ".join((docs + " " + state).split()).lower()
    for stale in ("display-referred exr", "saved as display-referred", "switching the source keeps the undo history",
                  "time emits a fixed default 1", "color_space is inserted automatically",
                  "morphology is alpha-only"):
        assert stale not in combined, f"stale opposite claim found: {stale!r}"


def test_wp8_pinned_test_ledger_audited_updated_and_documented():
    docs = _read("docs/compositor.md")
    state = _read("TASK_STATE.md")
    ledger = _heading_section(docs, ("pinned-test", "ledger"))
    assert ledger, "docs/compositor.md has no pinned-test update ledger"
    assert "pinned" in ledger.lower() and "ledger" in ledger.lower()

    pinned_rows = [
        ("test_display_conversion_uses_the_srgb_curve", "WP1-1"),
        ("test_setting_a_new_source_keeps_the_graph_and_its_history", "WP4-6"),
        ("test_read_image_node_is_optional_and_degrades_to_transparent", "WP4-2"),
        ("test_serialisation_keeps_every_socket_and_round_trips", "WP6-1"),
        ("save_composite", "WP1-4"),
        ("test_saving_writes_png_and_exr_with_the_recipe", "WP1-4"),
        ("test_the_save_dialog_builds_and_exposes_its_choices", "WP1-4"),
        ("test_switching_the_source_keeps_the_node_setup_and_stores_it_for_the_new_path", "WP4-6"),
        ("Switch validation expectations", "WP5-3"),
        ("test_validation_accepts_unselected_unwired_switch_sockets_and_reports_selected", "WP5-3"),
        ("test_lazy_switch_evaluates_only_selected_branch", "WP5-3"),
        ("_evaluate" + "_now", "WP5-5"),
        ("No original Time-default test", "WP4-4"),
        ("test_time_default_params_and_label_are_offset_zero", "WP4-4"),
    ]
    ledger_lines = ledger.splitlines()
    for name, owning_wp in pinned_rows:
        matching = [line for line in ledger_lines if name in line and owning_wp in line]
        assert matching, f"the pinned ledger does not list {name!r} with owning task {owning_wp}"
    assert "docs/compositor.md" in ledger or "tests/test_compositor" in ledger
    assert "pinned-test update ledger" in state.lower(), "TASK_STATE does not reference the pinned ledger"

    # 1. The display conversion pinned test is unchanged and keeps its exact numbers.
    display_src = _function_source("tests/test_compositor.py", "test_display_conversion_uses_the_srgb_curve")
    assert display_src
    for value in ("0.7354", "48192", "65535"):
        assert value in display_src, f"test_display_conversion_uses_the_srgb_curve lost its {value} assertion"

    # 2. Source-switch tests retain the graph and clear history (no old history-retention assertion).
    core_switch = _function_source("tests/test_compositor.py", "test_setting_a_new_source_keeps_the_graph_and_its_history")
    assert "in document.graph.nodes" in core_switch and "ledger" in core_switch.lower()
    assert re.search(r"not\s+document\.can_undo", core_switch)
    assert re.search(r"not\s+document\.can_redo", core_switch)
    assert not re.search(r"assert\s+document\.can_undo\b", core_switch)
    window_switch = _function_source(
        "tests/test_compositor_window.py",
        "test_switching_the_source_keeps_the_node_setup_and_stores_it_for_the_new_path",
    )
    assert "in window.document.graph.nodes" in window_switch and "ledger" in window_switch.lower()
    assert re.search(r"not\s+window\.document\.can_undo", window_switch)
    assert re.search(r"not\s+window\.document\.can_redo", window_switch)
    assert not re.search(r"assert\s+window\.document\.can_undo\b", window_switch)

    # 3. Read Image optional test emits a diagnostic and keeps the transparent shape/alpha assertions.
    read_image_src = _function_source(
        "tests/test_compositor_typed.py", "test_read_image_node_is_optional_and_degrades_to_transparent"
    )
    assert "EvaluationDiagnostic" in read_image_src and "diagnostics" in read_image_src
    assert "shape == (12, 16, 4)" in read_image_src and 'kind == "read_image"' in read_image_src
    assert "out[..., 3]" in read_image_src or "alpha" in read_image_src.lower()

    # 4. Schema serialisation asserts v3 only; no old v2 expectation remains in the file.
    typed_text = _read("tests/test_compositor_typed.py")
    schema_src = _function_source("tests/test_compositor_typed.py", "test_serialisation_keeps_every_socket_and_round_trips")
    assert 'data["version"] == 3' in schema_src
    assert 'data["version"] == 2' not in typed_text

    # 5. save_composite monkeypatch lambdas accept six arguments / *args; no 5-arg lambda.
    window_text = _read("tests/test_compositor_window.py")
    window_tree = ast.parse(window_text)
    save_lambdas: list[ast.arguments] = []
    for node in ast.walk(window_tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "setattr") or len(node.args) < 3:
            continue
        target = node.args[1]
        if not (isinstance(target, ast.Constant) and target.value == "save_composite"):
            continue
        replacement = node.args[2]
        if isinstance(replacement, ast.Lambda):
            save_lambdas.append(replacement.args)
    assert save_lambdas, "no save_composite monkeypatch lambdas were found"
    for args in save_lambdas:
        positional = len(args.posonlyargs) + len(args.args)
        if args.vararg is None:
            assert positional >= 6, f"save_composite lambda accepts only {positional} positional arguments"
    for name in ("test_the_save_dialog_builds_and_exposes_its_choices",
                 "test_compositor_save_dialog_defaults_exr_to_32_and_preserves_explicit_16",
                 "test_saving_writes_png_and_exr_with_the_recipe",
                 "test_window_saves_hdr_exr_with_recipe_and_selected_depth",
                 "test_window_saves_ldr_png_display_referred_with_recipe"):
        assert _function_source("tests/test_compositor_window.py", name), f"{name} is missing"
    dialog_src = _function_source("tests/test_compositor_window.py",
                                  "test_the_save_dialog_builds_and_exposes_its_choices")
    assert "currentData() == 32" in dialog_src
    explicit_src = _function_source(
        "tests/test_compositor_window.py",
        "test_compositor_save_dialog_defaults_exr_to_32_and_preserves_explicit_16",
    )
    assert "findData(16)" in explicit_src and "currentData() == 16" in explicit_src
    saving_src = _function_source("tests/test_compositor_window.py", "test_saving_writes_png_and_exr_with_the_recipe")
    assert "fractalchemy:colorspace" in saving_src and "scene-linear" in saving_src
    ldr_src = _function_source("tests/test_compositor_window.py",
                               "test_window_saves_ldr_png_display_referred_with_recipe")
    assert "32896" in ldr_src and "read_png16" in ldr_src

    # 6. Switch validation tests: unselected sockets optional, selected missing problem, lazy call counts,
    #    and no old all-sockets-required expectation.
    switch_src = _function_source(
        "tests/test_compositor_typed.py",
        "test_validation_accepts_unselected_unwired_switch_sockets_and_reports_selected",
    )
    assert "graph.validate() == []" in switch_src and '"input1" in problems[0]' in switch_src
    async_text = _read("tests/test_compositor_async.py")
    assert "def test_lazy_switch_evaluates_only_selected_branch(" in async_text
    assert "def test_switch_missing_selected_socket_no_fallback_strict_and_isolated(" in async_text
    lazy_src = _function_source("tests/test_compositor_async.py", "test_lazy_switch_evaluates_only_selected_branch")
    assert "Counter(calls)" in lazy_src and 'calls.count("exposure") == 0' in lazy_src
    assert "required_inputs(kind) == (\"input1\",)" in typed_text
    all_test_text = "\n".join(_read(path) for path in _WP8_COMPOSITOR_TEST_FILES)
    assert not re.search(r"required_inputs\([^)]*switch[^)]*\)\s*==\s*\([^)]*input2", all_test_text)
    assert not re.search(r"required_inputs\([^)]*switch[^)]*\).*input1.*input2.*input3", all_test_text)

    # 7. No direct removed-wait-helper calls remain; the window tests use the deterministic seam.
    removed_wait = "_evaluate" + "_now"
    direct_timer = "_timer.stop(); _eval" + "uate()"
    for relative in _WP8_COMPOSITOR_TEST_FILES:
        text = _read(relative)
        assert removed_wait not in text, f"{relative} still references the removed wait helper"
        assert direct_timer not in text, f"{relative} still stops the timer and evaluates directly"
    assert "wait_for_evaluation" in window_text and "evaluate_sync" in window_text

    # 8. Time default tests: offset default 0, frame + offset, retained saved frame key.
    time_src = _function_source("tests/test_compositor.py", "test_time_default_params_and_label_are_offset_zero")
    assert ('default_params("time") == {"frame": 0}' in time_src
            or 'default_params("time")["frame"] == 0' in time_src)
    assert 'spec.name == "frame"' in time_src and 'spec.label == "Offset"' in time_src
    assert "spec.default == 0" in time_src
    emit_src = _function_source("tests/test_compositor.py", "test_time_emits_context_frame_plus_stored_offset")
    assert "frame=10" in emit_src and "15.0" in emit_src
    assert _function_source("tests/test_compositor_typed.py", "test_saved_v1_v2_graph_frame_key_is_offset")


def test_wp8_tests_cover_pinned_and_migration_contracts_at_collection_time():
    required_by_file = {
        "tests/test_compositor.py": (
            "test_display_conversion_uses_the_srgb_curve",
            "test_setting_a_new_source_keeps_the_graph_and_its_history",
            "test_time_default_params_and_label_are_offset_zero",
            "test_time_emits_context_frame_plus_stored_offset",
            "test_set_source_path_keeps_graph_and_clears_undo_redo_and_notifies",
        ),
        "tests/test_compositor_colour.py": (
            "test_srgb_transfer_endpoints_and_midpoint",
            "test_srgb_roundtrip_tolerance",
            "test_decode_colour_param_linearises_rgb_and_preserves_alpha",
            "test_to_display_uint16_clips_hdr_and_negative_values",
            "test_to_display_rgba8_matches_uint16_floor",
            "test_colour_module_has_single_transfer_owner",
            "test_color_space_is_explicit_and_does_not_double_decode_colour_params",
            "test_registry_default_ids_labels_and_unknown_fallback",
        ),
        "tests/test_compositor_alpha.py": (
            "test_alpha_epsilon_constant_and_premultiply_roundtrip",
            "test_unpremultiply_alpha_edge_matrix",
            "test_blur_hidden_bright_pixel_does_not_bleed",
            "test_morphology_operates_on_premultiplied_rgba",
            "test_every_blend_mode_matches_straight_alpha_reference",
            "test_blend_edge_values_use_pinned_guards",
            "test_porter_duff_six_modes_match_reference_table",
            "test_every_node_kind_has_alpha_classification",
            "test_no_duplicate_premultiply_formulas_outside_helpers",
        ),
        "tests/test_compositor_typed.py": (
            "test_read_image_node_is_optional_and_degrades_to_transparent",
            "test_read_image_relative_path_resolves_against_source_directory",
            "test_read_image_missing_corrupt_and_unreadable_files_record_diagnostics",
            "test_validation_accepts_unselected_unwired_switch_sockets_and_reports_selected",
            "test_required_inputs_matrix_for_switch_and_regular_nodes",
            "test_serialisation_keeps_every_socket_and_round_trips",
            "test_schema_v3_exact_shape_keys_and_full_roundtrip",
            "test_parse_graph_strict_accepts_valid_v3_and_returns_independent_graph",
            "test_parse_graph_strict_rejects_each_malformed_shape_without_partial_graph",
            "test_saved_v1_v2_graph_frame_key_is_offset",
        ),
        "tests/test_compositor_domain.py": (
            "test_domain_policy_pinned_families",
            "test_to_image_keeps_its_own_shape_without_fit",
            "test_explicit_geometry_rejects_invalid_dimensions_before_allocating",
            "test_every_generator_uses_context_dimensions",
            "test_switch_output_follows_selected_socket_shape",
            "test_combine_missing_domain_socket_falls_back_to_context_with_diagnostic",
            "test_evaluate_and_evaluate_all_preserve_explicit_dimensions",
            "test_multiple_viewers_may_have_different_dimensions",
            "test_diagnostics_module_is_qt_free_single_model",
            "test_isolated_evaluation_records_diagnostic_and_keeps_other_viewers",
        ),
        "tests/test_compositor_async.py": (
            "test_lazy_switch_evaluates_only_selected_branch",
            "test_switch_missing_selected_socket_no_fallback_strict_and_isolated",
            "test_worker_pool_is_window_owned_single_thread_and_not_global",
            "test_slow_job_does_not_block_event_loop_and_newest_result_wins",
            "test_worker_executes_job_off_gui_thread_and_touches_no_widgets",
            "test_source_reload_invalidates_input_and_dependents",
            "test_window_reuses_cached_unaffected_branch_across_edits",
            "test_graph_replacing_actions_advance_generation_and_clear_cache_or_invalidate",
            "test_muted_spliceable_node_bypasses_processor_without_warning",
            "test_muted_non_spliceable_warns_and_returns_safe_typed_defaults_isolated",
            "test_muted_state_in_validation_cache_fingerprint_and_roundtrip",
            "test_deterministic_seam_updates_all_pinned_callers_without_sleep",
            "test_hide_parented_window_cleans_timers_workers_cache",
        ),
        "tests/test_compositor_io.py": (
            "test_recipe_only_formats_return_none_and_keep_recipe",
            "test_export_graph_writes_deterministic_v3_envelope_and_import_roundtrips",
            "test_import_graph_rejects_malformed_wrong_format_version_and_invalid_graph",
        ),
        "tests/test_compositor_effects.py": (
            "test_effect_fragment_to_from_dict_and_validation_roundtrip",
            "test_extract_effect_two_node_and_multi_input_selection",
            "test_apply_effect_to_graph_fresh_ids_positions_links_and_independence",
            "test_builtin_effects_are_deterministic_nonempty_and_fully_populated",
            "test_builtin_loader_reads_package_data_not_cwd_and_corrupt_directory_fails_loudly",
        ),
        "tests/test_compositor_window.py": (
            "test_switching_the_source_keeps_the_node_setup_and_stores_it_for_the_new_path",
            "test_window_source_switch_keeps_setup_disables_undo_and_cannot_restore_old_edits",
            "test_saving_writes_png_and_exr_with_the_recipe",
            "test_the_save_dialog_builds_and_exposes_its_choices",
            "test_save_composite_exr_writes_scene_linear_hdr_with_recipe",
            "test_compositor_save_dialog_defaults_exr_to_32_and_preserves_explicit_16",
            "test_renderer_output_panel_exr_default_stays_16",
            "test_window_write_forwards_sixth_display_transform_argument",
            "test_save_composite_embeds_graph_json_for_compositor_saves",
            "test_window_import_replaces_graph_one_undo_step_persists_and_refreshes",
            "test_window_export_writes_current_graph_extension_and_handles_errors",
            "test_window_recover_recovers_png_exr_svg_as_one_undo_step_and_persists",
            "test_mute_shortcut_action_context_one_undo_and_protected_status",
            "test_window_mute_action_persists_evaluates_bypass_warning_and_undo",
        ),
        "tests/test_compositor_inspect.py": (
            "test_display_transform_selector_populated_from_registry_and_reflects_setting",
            "test_inspect_action_opens_viewer_with_source_and_active_output_raw",
            "test_readout_linear_hdr_display_transform_and_luma",
            "test_inspect_interactions_never_evaluate_start_timers_or_edit_graph",
            "test_transform_change_updates_open_inspect_viewer_no_eval",
        ),
        "tests/test_compositor_editor.py": (
            "test_select_ctrl_shift_blank_click_and_primary_order",
            "test_document_move_nodes_batch_one_undo_noop_unknown_and_nonfinite",
            "test_multi_drag_moves_all_selected_same_delta_one_undo_redo",
            "test_multi_delete_one_undo_skips_protected_and_cleans_links",
            "test_duplicate_selected_primary_only_and_single_node_api_preserved",
            "test_set_muted_many_one_undo_noop_order_and_protected",
            "test_painter_state_muted_collapsed_selectable_draggable_and_theme_safe",
            "test_selection_payload_roundtrip_internal_links_external_drop_and_deep_copy",
            "test_parse_selection_payload_rejects_malformed_protected_cycle_and_bad_links",
            "test_document_paste_nodes_fresh_ids_deep_copy_links_and_one_undo",
            "test_save_selection_effect_action_availability_cancel_and_wp6_assertion_update",
            "test_save_multi_node_selection_writes_valid_fxe_and_reapply_one_undo",
            "test_save_single_node_selection_valid_effect",
            "test_save_selection_invalid_boundary_protected_or_disconnected_no_mutation",
            "test_saved_effect_selection_applies_and_selects_inserted_ids_and_undo",
        ),
        "tests/test_compositor_docs.py": (
            "test_wp8_migration_appearance_section_has_all_required_notes_and_exact_values",
            "test_wp8_pinned_test_ledger_audited_updated_and_documented",
            "test_wp8_tests_cover_pinned_and_migration_contracts_at_collection_time",
            "test_wp8_task_state_records_migration_ledger_and_wp8_exit",
        ),
        "tests/test_final_render.py": (
            "test_exr_is_linear_premultiplied_and_carries_metadata",
            "test_every_available_format_writes_and_png16_is_exact",
        ),
    }
    environment = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    result = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", *required_by_file],
                            cwd=ROOT, capture_output=True, text=True, timeout=120, env=environment)
    assert result.returncode == 0, f"collection failed:\n{result.stdout}\n{result.stderr}"
    collected: set[tuple[str, str]] = set()
    for line in result.stdout.splitlines():
        match = re.match(r"(tests/[\w/]+\.py)::([\w]+)", line.strip())
        if match:
            collected.add((match.group(1), match.group(2)))
    missing = [(path, name) for path, names in required_by_file.items() for name in names
               if (path, name) not in collected]
    assert not missing, f"required compositor tests were not collected: {missing}"
    removed_wait = "_evaluate" + "_now"
    assert removed_wait not in result.stdout, "a collected node id still contains the removed wait helper"
    assert ("tests/test_compositor.py", "test_setting_a_new_source_keeps_the_graph_and_its_history") in collected
    assert ("tests/test_compositor_typed.py", "test_read_image_node_is_optional_and_degrades_to_transparent") in collected


def test_wp8_task_state_records_migration_ledger_and_wp8_exit():
    state = _read("TASK_STATE.md")
    start = state.find("* **WP8-3")
    assert start != -1, "TASK_STATE has no WP8-3 entry"
    entry = state[start:]
    lowered = entry.lower()

    assert "migration" in lowered and "ledger" in lowered
    assert "migration and intentional appearance changes" in lowered
    assert "pinned-test update ledger" in lowered
    assert "d1" in lowered and "d8" in lowered and "wp1" in lowered and "exit" in lowered
    assert "no proxy path" in lowered
    assert "no stale" in lowered or "stale opposite claims" in lowered

    command = " ".join(_WP8_CANONICAL_COMMAND.split())
    assert command in " ".join(entry.split()), "TASK_STATE WP8-3 entry does not record the exact test command"
    assert "passed" in lowered and "skipped" in lowered
    assert "WP8-3 is complete" in state
    assert "wp8-3 is next" not in state.lower()

    docs = _read("docs/compositor.md")
    flat = " ".join(docs.split()).lower()
    for token in ("no proxy path", "context.frame + offset", "1e-8", "#808080", "≈0.2159",
                  "16 is half", "clear", "schema version 3"):
        assert token in flat, f"docs values/thresholds are missing {token!r}"


# --- WP8-4: final programme status and the historical plan note -------------------------------------------------------
_EXTERNAL_PLAN = Path("/home/stan/.opencode/plan/compositor-improvements-plan.md")
_PLAN_TITLE = "Fractalchemy Compositor — Correctness, Performance, and Workflow Plan"
_REPO_PLAN = "plans/compositor-improvements-plan.md"


def _programme_status_section() -> str:
    state = _read("TASK_STATE.md")
    section = _heading_section(state, ("compositor", "programme", "final", "status"))
    assert section, "TASK_STATE.md has no final compositor programme status section"
    return section


def test_task_state_final_compositor_programme_status_links_and_evidence():
    section = _programme_status_section()
    plain = " ".join(section.split())
    lowered = plain.lower()

    # Final status: every work package complete and verified.
    assert "wp1–wp8 are completed and verified" in lowered
    assert "59/59" in section
    for number in range(1, 9):
        assert f"wp{number}" in lowered, f"the final programme status does not name WP{number}"
    assert "branch `compositor`" in section

    # Links/references to the docs sections, with anchors that actually exist.
    docs_headings = _markdown_headings(ROOT / "docs" / "compositor.md")
    slugs = {_github_slug(heading) for heading in docs_headings}
    for anchor in ("the-window", "migration-and-intentional-appearance-changes", "pinned-test-update-ledger",
                   "known-limitations", "verification"):
        assert f"docs/compositor.md#{anchor}" in section, f"final status does not link docs section #{anchor}"
        assert anchor in slugs, f"the docs section anchor #{anchor} does not exist"
    for token in ("migration", "async", "inspect", "muted", "pinned-test update ledger", "verification evidence"):
        assert token in lowered, f"final status is missing the reference token {token!r}"

    # Exact offscreen command and a result summary.
    command = " ".join(_WP8_CANONICAL_COMMAND.split())
    assert command in plain, "final status does not record the exact offscreen compositor command"
    assert re.search(r"\d+ passed, \d+ skipped", section), "final status does not record a passed/skipped summary"
    assert "ruff check ." in section and "all checks passed" in lowered

    # Notable decisions / deviations / feasibility follow-ups.
    for token in ("no proxy path", "built-in effects", "packaging manifest", "vector/scalar", "prefix differences",
                  "clipboard mime", "application/x-fractalchemy-compositor-nodes+json",
                  "fractalchemy_compositor_nodes:v1", "cancellation", "one image in / one image out",
                  "renderer callers were left untouched"):
        assert token.lower() in lowered, f"final status is missing the decision/follow-up {token!r}"

    # Historical plan reference note.
    assert _PLAN_TITLE.lower() in lowered
    assert "/home/stan/.opencode/plan/compositor-improvements-plan.md" in section
    assert _REPO_PLAN in section
    assert "historical / implemented" in lowered
    assert "recorded in repo-versioned `task_state.md`" in lowered
    assert "does not require an uncommitted external markdown file" in lowered

    # No stale pending/unimplemented status claims for WP1–WP8.
    for stale in ("pending", "unimplemented", "not implemented", "in progress", "is next"):
        assert stale not in lowered, f"final programme status still contains stale status wording {stale!r}"


def test_task_state_records_historical_plan_note():
    state = _read("TASK_STATE.md")
    flattened = " ".join(state.split())
    lowered = flattened.lower()
    assert _PLAN_TITLE in state, "TASK_STATE does not name the original plan title"
    assert "/home/stan/.opencode/plan/compositor-improvements-plan.md" in state, \
        "TASK_STATE does not name the original plan path"
    assert _REPO_PLAN in state, "TASK_STATE does not reference the repo-versioned plan"
    assert "historical / implemented" in lowered
    assert "recorded in repo-versioned `task_state.md`" in lowered
    assert "does not require an uncommitted external markdown file" in lowered
    assert "does not have to be committed or present" in lowered
    plan = _read(_REPO_PLAN)
    status_lines = [line for line in plan.splitlines()[:12] if line.lower().startswith("status:")]
    assert status_lines, "the repo plan has no status line"
    status = status_lines[0].lower()
    assert "historical" in status and "implemented" in status, \
        "the repo-versioned plan status line is not marked historical / implemented"


def test_original_plan_marked_historical_without_content_rewrite_if_accessible():
    if not _EXTERNAL_PLAN.exists():
        pytest.skip("external plan not present")
    text = _EXTERNAL_PLAN.read_text(encoding="utf-8")
    status_lines = [line for line in text.splitlines()[:12] if line.lower().startswith("status:")]
    assert status_lines, "the external plan has no status line"
    status = status_lines[0].lower()
    assert "historical" in status and "implemented" in status, \
        "the external plan status line is not marked historical / implemented"
    # Original plan content is preserved (sections, decisions and work packages not deleted or rewritten).
    for token in ("# Fractalchemy Compositor", "## 1. Goals", "## 2. Non-goals", "## 3. Architectural decisions",
                  "## 4. Work packages and exit criteria", "## 5. Sequencing and compatibility",
                  "## 6. Test strategy", "## 7. Deferred follow-ons", "revised v2 after codebase critique"):
        assert token in text, f"the external plan lost original content {token!r}"
    for number in range(1, 9):
        assert f"### D{number} " in text, f"the external plan lost decision D{number}"
        assert f"### WP{number} " in text, f"the external plan lost work package WP{number}"


def test_task_state_does_not_claim_uncommitted_external_markdown_required():
    state = _read("TASK_STATE.md")
    flattened = " ".join(state.split())
    lowered = flattened.lower()
    assert "historical / implemented" in lowered
    assert "the historical marker is recorded in repo-versioned" in lowered
    assert "does not require an uncommitted external markdown file" in lowered
    assert "does not have to be committed or present" in lowered
    for claim in ("external plan must be committed", "commit the external plan",
                  "external markdown file must be committed", "external plan is required"):
        assert claim not in lowered, f"TASK_STATE claims the external plan is required: {claim!r}"


# --- WP8-5: final exit-criteria, code-quality and regression audit -------------------------------------------------
_PINNED_PUBLIC_SYMBOLS = {
    "colour": ("linear_to_srgb", "srgb_to_linear", "decode_colour_param", "display_transform_ids",
               "display_transform_label", "apply_display_transform", "to_display_uint16", "to_display_rgba8"),
    "alpha": ("ALPHA_EPSILON", "premultiply", "unpremultiply", "safe_alpha", "run_premultiplied",
              "sample_premultiplied", "shift_premultiplied"),
    "nodes": ("DomainPolicy", "DOMAIN_POLICIES", "domain_policy", "resolve_domain", "required_inputs",
              "is_spliceable", "ALPHA_CLASSIFICATIONS", "alpha_category", "alpha_coverage_problems"),
    "diagnostics": ("EvaluationDiagnostic", "EvaluationError"),
    "cache": ("EVALUATION_VERSION", "NodeCache", "CacheStats", "fingerprint_node"),
    "evaluate": ("EvaluationResult", "EvaluationCancelled", "evaluate_job"),
    "graph": ("parse_graph_strict",),
    "effects": ("EffectFragment", "extract_effect", "apply_effect_to_graph", "builtin_effects",
                "load_effect_file", "save_effect_file", "ensure_effect_extension"),
    "io": ("GRAPH_FORMAT", "GRAPH_FORMAT_VERSION", "export_graph", "import_graph", "read_embedded_graph"),
    "clipboard": ("MIME_TYPE", "TEXT_PREFIX", "selection_payload", "serialize_payload",
                  "parse_selection_payload"),
}


def test_exit_correctness_audit_helpers_and_no_duplicate_colour_or_coercion_helpers():
    import importlib

    # Shared colour ownership: nodes delegates to colour.decode_colour_param; evaluate only re-exports.
    nodes_text = _read("fractalchemy/compositor/nodes.py")
    nodes_tree = ast.parse(nodes_text)
    function_names = {node.name for node in ast.walk(nodes_tree) if isinstance(node, ast.FunctionDef)}
    assert "_linear_to_srgb" not in function_names and "_srgb_to_linear" not in function_names
    assert not {"linear_to_srgb", "srgb_to_linear", "decode_colour_param"} & function_names
    colour = next(node for node in ast.walk(nodes_tree)
                  if isinstance(node, ast.FunctionDef) and node.name == "_colour")
    assert any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
               and node.func.id == "decode_colour_param" for node in ast.walk(colour))
    assert "_colour(" in nodes_text and "decode_colour_param" in nodes_text

    evaluate_text = _read("fractalchemy/compositor/evaluate.py")
    evaluate_tree = ast.parse(evaluate_text)
    evaluate_defs = {node.name for node in ast.walk(evaluate_tree) if isinstance(node, ast.FunctionDef)}
    assert not {"linear_to_srgb", "srgb_to_linear", "decode_colour_param", "_linear_to_srgb",
                "_srgb_to_linear", "to_display_uint16", "to_display_rgba8"} & evaluate_defs
    colour_module = importlib.import_module("fractalchemy.compositor.colour")
    evaluate_module = importlib.import_module("fractalchemy.compositor.evaluate")
    for name in ("linear_to_srgb", "to_display_uint16", "to_display_rgba8"):
        assert getattr(evaluate_module, name) is getattr(colour_module, name)

    # The renderer's own EXR transfer stays local for renderer compatibility.
    exr_text = _read("fractalchemy/render/exr.py")
    exr_tree = ast.parse(exr_text)
    exr_defs = {node.name: node for node in ast.walk(exr_tree) if isinstance(node, ast.FunctionDef)}
    assert "srgb_to_linear" in exr_defs and "0.04045" in ast.get_source_segment(exr_text, exr_defs["srgb_to_linear"])
    assert '"srgb_to_linear"' in exr_text

    # Output shape validation never coerces: to_image keeps its own shape unless fit=True; process_node keeps output.
    nodes_tree = ast.parse(nodes_text)
    to_image = next(node for node in nodes_tree.body
                    if isinstance(node, ast.FunctionDef) and node.name == "to_image")
    kwarg_names = [arg.arg for arg in to_image.args.kwonlyargs]
    fit_index = kwarg_names.index("fit")
    fit_default = to_image.args.kw_defaults[fit_index]
    assert isinstance(fit_default, ast.Constant) and fit_default.value is False
    resample_guarded: list[bool] = []

    def _visit(node, guarded: bool = False):
        if isinstance(node, ast.If):
            guarded = guarded or any(isinstance(item, ast.Name) and item.id == "fit"
                                     for item in ast.walk(node.test))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_resample_image":
            resample_guarded.append(guarded)
        for child in ast.iter_child_nodes(node):
            _visit(child, guarded)

    _visit(to_image)
    assert resample_guarded and all(resample_guarded)
    process_node = next(node for node in nodes_tree.body
                        if isinstance(node, ast.FunctionDef) and node.name == "process_node")
    coerced_calls = {node.func.id for node in ast.walk(process_node)
                     if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert not {"to_image", "to_mask", "to_scalar", "_fit_channels", "_resample_image", "_fit_shape",
                "_conversion_target"} & coerced_calls
    returns = [node for node in process_node.body if isinstance(node, ast.Return)]
    assert returns and isinstance(returns[-1].value, ast.Name) and returns[-1].value.id == "outputs"

    viewer_image_source = _function_source("fractalchemy/compositor/evaluate.py", "viewer_image")
    assert "_viewer_rgba" in viewer_image_source and "to_image(" not in viewer_image_source
    assert "to_image(" not in evaluate_text.split("def viewer_image", 1)[1].split("    def ", 1)[0]

    # Exactly one EvaluationDiagnostic class model, owned by diagnostics.py.
    diagnostic_classes = []
    for path in sorted((ROOT / "fractalchemy" / "compositor").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if any(isinstance(node, ast.ClassDef) and node.name == "EvaluationDiagnostic" for node in ast.walk(tree)):
            diagnostic_classes.append(path.name)
    assert diagnostic_classes == ["diagnostics.py"]
    for directory in (ROOT / "fractalchemy" / "compositor", ROOT / "fractalchemy" / "ui" / "compositor"):
        for path in sorted(directory.rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Name):
                        assert node.func.id not in ("print", "breakpoint"), f"{path}: debug call {node.func.id}"
                    if isinstance(node.func, ast.Attribute) and node.func.attr == "set_trace":
                        raise AssertionError(f"{path}: pdb.set_trace call")
            assert "pdb.set_trace" not in text and "print(" not in text and "breakpoint(" not in text, \
                f"{path}: debug leftover"

    # No duplicate evaluate/alpha/colour helper definitions outside their owning modules.
    owners = {
        "linear_to_srgb": "colour.py", "srgb_to_linear": "colour.py", "decode_colour_param": "colour.py",
        "premultiply": "alpha.py", "unpremultiply": "alpha.py", "safe_alpha": "alpha.py",
        "run_premultiplied": "alpha.py", "run_gaussian": "alpha.py", "sample_plane": "alpha.py",
        "sample_premultiplied": "alpha.py", "shift_plane": "alpha.py", "shift_premultiplied": "alpha.py",
        "evaluate": "evaluate.py", "evaluate_all": "evaluate.py", "evaluate_job": "evaluate.py",
    }
    for directory in (ROOT / "fractalchemy" / "compositor", ROOT / "fractalchemy" / "ui" / "compositor"):
        for path in sorted(directory.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name in owners:
                    assert directory.name == "ui" or path.name == owners[node.name], \
                        f"duplicate helper {node.name} in {path}"

    # Every pinned §1.3 public symbol is imported and listed in fractalchemy.compositor.__all__, with submodule identity.
    package = importlib.import_module("fractalchemy.compositor")
    for module_name, symbols in _PINNED_PUBLIC_SYMBOLS.items():
        module = importlib.import_module(f"fractalchemy.compositor.{module_name}")
        for symbol in symbols:
            assert hasattr(package, symbol), f"fractalchemy.compositor does not export {symbol}"
            assert symbol in package.__all__, f"fractalchemy.compositor.__all__ misses {symbol}"
            assert getattr(package, symbol) is getattr(module, symbol), \
                f"{symbol} does not match fractalchemy.compositor.{module_name}.{symbol}"
    assert not any(name.startswith("old_") for name in package.__all__)


def test_all_exit_criteria_evidence_and_decisions_d1_d8_recorded():
    state = _read("TASK_STATE.md")
    section = _heading_section(state, ("wp8-5", "exit-criteria"))
    assert section, "TASK_STATE.md has no WP8-5 final exit-criteria section"
    plain = " ".join(section.split())
    lowered = plain.lower()

    # Every decision D1–D8 and every WP1–WP8 exit is recorded.
    for number in range(1, 9):
        assert re.search(rf"\bD{number}\b", section), f"final checklist misses decision D{number}"
        assert re.search(rf"\bWP{number}\b", section), f"final checklist misses work package WP{number}"
    decision_tokens = (
        "straight-alpha", "premultiplied", "1e-8", "alpha contract", "inherit", "generator", "explicit",
        "combine", "domain", "save_linear_image", "scene-linear", "display-transform registry", "32", "16",
        "#808080", "decode_colour_param", "linearised", "snapshot", "generation", "lazy", "mute", "cache",
        "no proxy", "schema v3", ".fcomp.json", ".fxe.json", "embedded", "inspect viewer", "copy/paste",
        "multi-selection", "no second evaluation", "never trigger evaluation", "read image", "time", "offset",
        "frame", "source switch", "clears", "keyboard", "shortcuts", "async", "export/import", "effects",
        "inspect/editor",
    )
    missing = [token for token in decision_tokens if token not in lowered]
    assert not missing, f"final exit-criteria checklist misses {missing}"

    # Docs match implemented controls, keys, formats and limitations.
    docs = _read("docs/compositor.md")
    docs_flat = " ".join(docs.split()).lower()
    for key in ("compositor/graphs", "compositor/presets", "compositor/display_transform", "compositor/geometry"):
        assert f"`{key}`" in docs and key in lowered
    for token in ("fractalchemy_graph", "fractalchemy:graph", "<!--fractalchemy_graph", "tiff", "jpeg", "webp",
                  "avif", "heif", "jxl", "bmp", "no proxy path", "linear exr", "display-transform registry",
                  "alpha contract", "known limitations", "no draft proxy preview", "cancellation granularity",
                  "one-in/one-out", "protected nodes"):
        assert token in docs_flat, f"docs/compositor.md misses the audited token {token!r}"
    assert "display-referred exr" not in docs_flat
    assert "### shortcuts" in docs_flat

    # Writer/renderer normal path unchanged; cache bounds/generation/no second evaluation evidence; no blockers.
    for token in ("writer", "renderer", "unchanged", "renderer callers were left untouched",
                  "test_final_render.py::test_exr_is_linear_premultiplied_and_carries_metadata",
                  "test_final_render.py::test_every_available_format_writes_and_png16_is_exact",
                  "test_final_render.py::test_save_image_defaults_and_exr_behaviour_unchanged",
                  "test_cache_put_get_lru_byte_bound_and_copy_isolation",
                  "test_generation_advance_sets_cancel_and_cancelled_job_does_not_apply",
                  "test_inspect_interactions_never_evaluate_start_timers_or_edit_graph",
                  "test_transform_change_updates_open_inspect_viewer_no_eval",
                  "cache byte bound", "generation cancellation", "no second evaluation",
                  "unresolved blockers: none"):
        assert token in lowered, f"final exit-criteria checklist misses evidence {token!r}"
    for suite in ("tests/test_compositor_async.py", "tests/test_compositor_inspect.py",
                  "tests/test_compositor_window.py", "tests/test_compositor_docs.py"):
        assert suite in section
    assert re.search(r"\d+ passed, \d+ skipped", section), "final checklist records no test result"
    assert "ruff check ." in section and "all checks passed" in lowered

    command = " ".join(_WP8_CANONICAL_COMMAND.split())
    assert command in plain, "final checklist does not record the exact offscreen compositor command"
    docs_command = " ".join(_WP8_COMMAND.split())
    assert docs_command in " ".join(docs.split()), "docs Verification section lost the exact offscreen command"
    assert "no unresolved blockers" in lowered or "unresolved blockers: none" in lowered
    assert state.index("## Compositor WP8-5") > state.index("## Compositor programme — final status")


def test_final_exit_verification_command_and_writer_regressions(qapp, tmp_path):
    import inspect

    from fractalchemy.render.final_settings import FinalRenderSettings
    from fractalchemy.render.output import SaveOptions, save_image
    from fractalchemy.ui.render_output_panel import OutputPanel

    state = _read("TASK_STATE.md")
    section = _heading_section(state, ("wp8-5", "exit-criteria"))
    assert section, "TASK_STATE.md has no WP8-5 final exit-criteria section"
    command = " ".join(_WP8_CANONICAL_COMMAND.split())
    assert command in " ".join(section.split())
    for module in _WP8_COMPOSITOR_TEST_FILES:
        assert module in section, f"final verification command/evidence misses {module}"
    assert "tests/test_final_render.py" in section and "writer" in section.lower() and "render" in section.lower()

    options = SaveOptions()
    assert (options.depth, options.transparent, options.quality, options.lossless, options.parameters,
            options.attributes, options.parameters_key, options.graph_json) == (
        8, False, 95, False, "", {}, "flame", "")
    assert list(inspect.signature(save_image).parameters) == ["image", "path", "fmt", "options"]
    defaults = FinalRenderSettings()
    assert (defaults.depth, defaults.output_format, defaults.transparent, defaults.lossy_quality,
            defaults.lossless, defaults.embed_parameters, defaults.save_incomplete,
            defaults.details_format) == (8, "png", False, 95, False, True, True, "md")

    panel = OutputPanel()
    try:
        panel.set_path(str(tmp_path / "renderer.exr"))
        assert panel.depth.currentData() == 16                       # renderer dialog default stays half/16
        assert panel.read(FinalRenderSettings()).depth == 16
    finally:
        panel.deleteLater()

    final_render = _read("tests/test_final_render.py")
    required = (
        "test_exr_is_linear_premultiplied_and_carries_metadata",
        "test_every_available_format_writes_and_png16_is_exact",
        "test_save_image_defaults_and_exr_behaviour_unchanged",
    )
    for name in required:
        assert f"def {name}(" in final_render, f"writer regression test {name} is missing"
    environment = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", *[f"tests/test_final_render.py::{name}" for name in required]],
        cwd=ROOT, capture_output=True, text=True, timeout=180, env=environment)
    assert result.returncode == 0, f"writer regressions failed:\n{result.stdout}\n{result.stderr}"
    assert "3 passed" in result.stdout or "2 passed, 1 skipped" in result.stdout   # OpenEXR is optional
