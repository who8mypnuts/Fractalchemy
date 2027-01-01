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
