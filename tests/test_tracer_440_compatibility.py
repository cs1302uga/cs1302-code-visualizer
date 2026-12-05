"""Real-JAR regressions for declaring-class statics in tracer 4.4."""

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from cs1302_code_visualizer.batch_tracer import BatchTraceJob, BatchTracerClient
from cs1302_code_visualizer.browser_driver import generate_image
from cs1302_code_visualizer.trace_generator import (
    ensure_code_tracer_installed,
    ensure_jdk_installed,
    generate_trace,
)

SOURCE = (
    Path(__file__).resolve().parents[1] / "docs/tracer-compatibility/StaticFields.java"
).read_text()
NAMES = [
    "StaticFields.zebra",
    "StaticFields.alpha",
    "StaticFields.hidden",
    "ZBase.shared",
    "ZBase.inherited",
    "ZBase.hidden",
]


@pytest.fixture(scope="module")
def java_home():
    ensure_code_tracer_installed()
    return ensure_jdk_installed()


def assert_statics(trace, trace_format, zebra=31):
    steps = trace["steps" if trace_format == "modern" else "trace"]
    assert steps
    for step in steps:
        names = (
            [field["name"] for field in step["statics"]]
            if trace_format == "modern"
            else step["ordered_globals"]
        )
        # Initialization may capture a subset, but never aliases, JDK fields,
        # duplicates, or a different ordering of the submitted declarations.
        assert names == [name for name in NAMES if name in names]
    final = steps[-1]
    values = (
        {field["name"]: field["value"] for field in final["statics"]}
        if trace_format == "modern"
        else final["globals"]
    )
    assert list(values) == NAMES
    assert {name: value for name, value in values.items() if name != "ZBase.shared"} == {
        "StaticFields.zebra": zebra,
        "StaticFields.alpha": 32,
        "StaticFields.hidden": 33,
        "ZBase.inherited": 41,
        "ZBase.hidden": 42,
    }
    shared = values["ZBase.shared"]
    shared_id = str(shared["ref"] if trace_format == "modern" else shared[1])
    assert shared_id in final["heap"]
    assert final["stdout"] == f"{zebra + 148}\n"
    # ArrayList implementation-only static arrays must not enter the heap.
    heap_types = [
        value["type"] if trace_format == "modern" else final["heap_attrs"][key].get("type")
        for key, value in final["heap"].items()
    ]
    assert "Object[]" not in heap_types
    return final, shared_id


@pytest.mark.parametrize("trace_format", ["pytutor", "modern"])
def test_declaring_class_statics_reach_svg(java_home, trace_format, rendering_session):
    trace = json.loads(
        generate_trace(
            java_home,
            SOURCE,
            all_breakpoints=True,
            extra_tracer_args=[f"--format={trace_format}"],
        )
    )
    final, shared_id = assert_statics(trace, trace_format)
    snapshot = {**trace, "steps" if trace_format == "modern" else "trace": [final]}
    svg = generate_image(json.dumps(snapshot), format="SVG", session=rendering_session)
    root = ET.fromstring(svg)
    text = " ".join(root.itertext())
    for name in NAMES:
        assert name in text
    assert "StaticFields.inherited" not in text
    assert "StaticFields.shared" not in text
    assert "EMPTY_ELEMENTDATA" not in text
    metadata = root.find("{http://www.w3.org/2000/svg}metadata")
    assert metadata is not None
    sections = json.loads(metadata.text)["sections"]
    assert (
        sum(section["heading"].startswith(f"Heap object {shared_id}:") for section in sections) == 1
    )
    assert f"reference to object {shared_id}" in str(sections)


@pytest.mark.parametrize("trace_format", ["pytutor", "modern"])
def test_reused_batch_worker_keeps_statics_job_local(java_home, trace_format):
    with BatchTracerClient(java_home=java_home, workers=1) as client:
        for zebra in (31, 71):
            source = SOURCE.replace("zebra = 31", f"zebra = {zebra}")
            trace = client.submit(BatchTraceJob(source=source, format=trace_format)).result(
                timeout=60
            )
            assert_statics(trace, trace_format, zebra)
