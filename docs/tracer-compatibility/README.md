# Tracer compatibility examples

## Tracer 5.0 migration

[Tracer 5.0.0](https://github.com/cs1302uga/cs1302-tracer/releases/tag/v5.0.0)
adds invocation identities and changes preparation-error and source-discovery
semantics while retaining result-envelope schema version 1.

Modern frames now use `callId` for identity. The visualizer preserves that ID
across source-line changes and distinguishes recursive and repeated calls at
the same stack depth. Saved modern traces without `callId` retain the legacy
fallback; regenerate them to obtain invocation identities. Python Tutor traces
already carry their own `frame_id` and `unique_hash` values. The trace cache key
includes the tracer URL and checksum, so this upgrade invalidates older cached
results automatically.

Zero is a valid `callId`; the adapter checks for absence instead of truthiness.
Identities are local to one trace and can repeat in subsequent batch jobs.
Numeric identities range from `0` through `2147483647`, inclusive, and are exactly
representable in JavaScript. The pinned
[tracer 5.0.1](https://github.com/cs1302uga/cs1302-tracer/releases/tag/v5.0.1)
rejects a new invocation when that range is exhausted, preserving existing live
IDs instead of wrapping to positional fallbacks as 5.0.0 could. Failure uses the
existing `tracer_error` handling; this guard does not make the identity range
unlimited or repair saved traces affected by older overflow. Ordinary IDs, JSON
field types, and rendering keys are unchanged. See the
[upstream identity contract](https://cs1302uga.github.io/cs1302-tracer/docs/5.0.1/reference/output/#frame-invocation-identity).

The ordinary visualizer CLI reads Java files as source text and submits that
text to the tracer on stdin. It retains this behavior: neighboring source files
do not silently override explicit binary dependencies. When using the Python
API's `extra_tracer_args` to request tracer `--input` file mode, or generating
multi-file galleries, v5 can discover neighboring sources. Discovered source
now wins over a matching class-path binary even when the binary is newer.
Keep conflicting source outside discovery roots if the binary must win.

Class-path preparation failures now use `class_path_error`, with structured
`classPathError` details; Java compilation failures retain `compile_error`.
Source-analysis deadline expiry uses `source_analysis_timeout`, while runtime
deadline expiry retains `timeout`. Batch errors preserve these fields in
`CodeVisTraceGeneratorError.batch_result`; one-shot errors preserve the tracer's
stdout and stderr. Callers that inspect stop reasons should recognize the new
values. Additive fields such as `args` do not add a new visualizer CLI option.

The v5 regression tests exercise both output formats and reused batch workers,
real-browser playback, conflicting source/binary selection, and error metadata.
The existing date/time, collection, source-metadata, and static-field tests
remain part of the compatibility suite.

## Date/time and set inspection

[Main.java](Main.java) demonstrates the date/time and set inspection supplied by
[tracer 4.3.0](https://github.com/cs1302uga/cs1302-tracer/releases/tag/v4.3.0).
The regression tests use this same source with both trace formats and consecutive
jobs in one reusable batch worker.

`meeting` refers to a `LocalDateTime` whose `date` and `time` fields refer to the
same objects as the two local variables. `original` retains the first `Duration`
when `elapsed` is reassigned. A duration of negative one nanosecond stores
`seconds = -1` and `nanos = 999999999`; the later value stores `seconds = 1` and
the same nanosecond component. These are stored components, without calls to
date/time getters. The additional fields and reachable objects consume tracing
heap and element budgets; unknown date/time layouts can remain opaque.

`backing`, `view`, and `second` refer to three distinct set objects. `alias` and
`view` refer to one wrapper. All three sets contain the same `item` reference and
`null` in insertion order, then acquire the final string when `backing` changes.
The wrapper prevents changes through its own interface; it remains a live view
of the mutable backing set. `item.value` also changes through the shared object.
Python Tutor represents these collections with `SET`; modern traces retain the
existing `kind: "array"` representation and their actual collection type labels.

After [contributor setup](../../CONTRIBUTING.md), generate a chronological modern
trace and render its final captured state from the repository root:

```sh
mkdir -p .scratch/tracer-compatibility
uv run generate_trace --format=modern -a < docs/tracer-compatibility/Main.java > .scratch/tracer-compatibility/modern.json
uv run generate_visualization --output .scratch/tracer-compatibility/modern.png < .scratch/tracer-compatibility/modern.json
uv run code-visualizer docs/tracer-compatibility/Main.java --format SVG --output .scratch/tracer-compatibility/example.svg
```

Change `--format=modern` to `--format=pytutor` to compare trace formats, or add
`--all-steps` to `generate_visualization` to inspect successive states. The
unified `code-visualizer` command traces the source and writes its final state
directly as SVG. Generated traces and exports belong under `.scratch/`.

Trusted collection inspection invokes `toArray()`. A guest exception or a null
result falls back to object fields; field-only and multithread inspection retain
raw fields. Input observation is paused during collection accessor calls, so
input consumed there can be absent from the logical input cursor, including
after later observed reads. Reader observation resumes when the accessor
finishes. See the [continuing compatibility exceptions](../known-exceptions.md)
and the [tagged upstream compatibility notes](https://github.com/cs1302uga/cs1302-tracer/blob/v4.3.0/CHANGELOG.md#unreleased).

## Declaring-class static fields

[StaticFields.java](StaticFields.java) exercises the static-field behavior in
[tracer 4.4.0](https://github.com/cs1302uga/cs1302-tracer/releases/tag/v4.4.0).
Each static field appears once under its declaring submitted class. Classes are
ordered by binary name and fields retain class-file declaration order, so
`StaticFields.zebra` precedes `StaticFields.alpha`. `StaticFields.hidden` and `ZBase.hidden` remain distinct;
`ZBase.inherited` and `ZBase.shared` do not acquire duplicate `StaticFields` entries.
The inherited implementation statics from `ArrayList` are absent.

The regression tests exercise both trace formats, SVG labels and reference
metadata, and consecutive jobs with different static values in one batch worker.
Existing trace files remain renderable, but regenerate them to adopt the corrected
static ownership and ordering. Removing implementation-only statics can also
remove objects reachable only through those fields and redundant exit snapshots.
