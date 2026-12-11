"""Real-JAR regressions for tracer 5.0 invocation and compilation semantics."""

import json
import os
import subprocess
from collections import defaultdict

import pytest

from cs1302_code_visualizer import browser_driver, cli, trace_generator
from cs1302_code_visualizer.batch_tracer import BatchTraceJob, BatchTracerClient
from cs1302_code_visualizer.errors import CodeVisTraceGeneratorError

SOURCE = """public class Driver {
    public static void main(String[] args) {
        visit(2);
        visit(1);
    }
    static void visit(int n) {
        int x = n;
        if (n > 0) visit(n - 1);
        System.out.println(x);
    }
}
"""


@pytest.fixture(scope="module")
def java_home():
    trace_generator.ensure_code_tracer_installed()
    return trace_generator.ensure_jdk_installed()


def assert_invocations(trace, trace_format):
    modern = trace_format == "modern"
    steps = trace["steps" if modern else "trace"]
    lines = defaultdict(set)
    identities = defaultdict(set)
    stacks = []
    for step in steps:
        frames = step["callStack" if modern else "stack_to_render"]
        ids = [frame["callId" if modern else "frame_id"] for frame in frames]
        assert len(ids) == len(set(ids))
        stacks.append(ids)
        for frame, invocation in zip(frames, ids, strict=True):
            lines[invocation].add(frame["line"] if modern else frame["func_name"])
            if not modern:
                identities[invocation].add(frame["unique_hash"])
    assert len(lines) == 6  # main and five visits, including repeated depths.
    assert all(len(visited) > 1 for visited in lines.values())
    assert max(map(len, stacks)) == 4  # main, visit(2), visit(1), visit(0).
    assert all(len(keys) == 1 for keys in identities.values())
    assert steps[-1]["stdout"] == "0\n1\n2\n0\n1\n"


@pytest.mark.parametrize("trace_format", ["pytutor", "modern"])
def test_invocation_identity_in_one_shot_and_reused_batch(java_home, trace_format):
    trace = json.loads(
        trace_generator.generate_trace(
            java_home,
            SOURCE,
            all_breakpoints=True,
            extra_tracer_args=[f"--format={trace_format}"],
        )
    )
    assert_invocations(trace, trace_format)
    with BatchTracerClient(java_home=java_home, workers=1) as client:
        for _ in range(2):
            trace = client.execute(
                BatchTraceJob(source=SOURCE, format=trace_format), timeout_secs=60
            )
            assert_invocations(trace, trace_format)


def test_modern_real_trace_keeps_live_frame_dom_during_playback(java_home, rendering_session):
    trace = json.loads(
        trace_generator.generate_trace(
            java_home,
            SOURCE,
            all_breakpoints=True,
            extra_tracer_args=["--format=modern"],
        )
    )
    # The first visit appears at both its declaration and recursive-call lines.
    first = next(i for i, step in enumerate(trace["steps"]) if len(step["callStack"]) == 2)
    next_step = first + 1
    invocation = trace["steps"][first]["callStack"][-1]["callId"]
    with browser_driver.online_python_tutor_frontend(
        json.dumps(trace),
        session=rendering_session,
    ) as frontend:
        result = frontend["driver"].execute_script(
            """
            const viz = window.optFrontend, [first, next, id] = arguments;
            viz.renderStep(first);
            const selector = `[data-frame_id="${id}"]`;
            const frame = viz.domRoot[0].querySelector(selector);
            const originalHeader = frame.querySelector('.stackFrameHeader').textContent;
            viz.renderStep(next);
            const same = viz.domRoot[0].querySelector(selector) === frame;
            const changed = frame.querySelector('.stackFrameHeader').textContent !== originalHeader;
            viz.renderStep(first);
            return {same, changed, restored: frame.querySelector('.stackFrameHeader').textContent === originalHeader};
        """,
            first,
            next_step,
            invocation,
        )
        assert result == {"same": True, "changed": True, "restored": True}


def test_cli_retains_binary_selection_while_explicit_tracer_file_prefers_source(
    java_home,
    tmp_path,
    monkeypatch,
):
    main = tmp_path / "Main.java"
    main.write_text(
        "public class Main { public static void main(String[] args) {\n"
        "System.out.println(Helper.value());\n} }\n",
        encoding="utf-8",
    )
    helper = tmp_path / "Helper.java"
    helper.write_text(
        "public class Helper { public static int value() { return 11; } }\n", encoding="utf-8"
    )
    classes = tmp_path / "classes"
    classes.mkdir()
    subprocess.run(
        [str(java_home / "bin/javac"), "-d", str(classes), str(helper)],
        capture_output=True,
        text=True,
        check=True,
    )
    helper.write_text(helper.read_text().replace("11", "22"), encoding="utf-8")
    # Make the conflicting source older than the binary to prove v5 precedence.
    os.utime(helper, (1_000_000_000, 1_000_000_000))
    captured = []

    def capture(trace, **kwargs):
        captured.append(json.loads(trace))
        return b"rendered"

    monkeypatch.setattr(browser_driver, "generate_image", capture)
    cli.main([str(main), "--class-path", str(classes), "--output", str(tmp_path / "out.png")])
    assert captured[0]["trace"][-1]["stdout"] == "11\n"
    explicit = json.loads(
        trace_generator.generate_trace(
            java_home,
            "",
            all_breakpoints=True,
            extra_tracer_args=["--input", str(main), "--class-path", str(classes)],
        )
    )
    assert explicit["trace"][-1]["stdout"] == "22\n"


@pytest.mark.parametrize("invalid_archive", [False, True], ids=["missing", "invalid-jar"])
def test_class_path_error_preserves_structured_diagnostics(java_home, tmp_path, invalid_archive):
    entry = tmp_path / "dependency.jar"
    if invalid_archive:
        entry.write_text("not a jar", encoding="utf-8")
    with pytest.raises(CodeVisTraceGeneratorError) as caught:
        trace_generator.generate_trace(
            java_home,
            SOURCE,
            extra_tracer_args=["--class-path", str(entry), "--result-envelope"],
        )
    result = json.loads(caught.value.stdout)
    assert result["status"] == "failed"
    assert result["stopReason"] == "class_path_error"
    assert result["classPathError"]["entry"] == str(entry)
    assert result["classPathError"]["path"] == str(entry)
    assert result["classPathError"]["reason"] == (
        "invalid_archive" if invalid_archive else "not_found"
    )
