# Integrating the renderer with Python

Use the renderer in course builds or other Python applications. For command-line use, see the [instructor guide](README.md); for changes to the renderer itself, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Install in your application

Use Python 3.13 or newer and the browser prerequisites in the [installation guide](README.md#install). Download a release wheel, then add it to your uv project, substituting its actual path:

```sh
uv add ./cs1302_code_visualizer-0.20.2-py3-none-any.whl
```

The following recipes run in order in one Python script, using `Main.java` from the instructor quickstart. Run the script with `uv run python your_script.py`.

## Render one image

```python
from pathlib import Path

from cs1302_code_visualizer import render_image, render_images, RenderingSession

java_source = Path("Main.java").read_text(encoding="utf-8")
image = render_image(java_source, timeout_secs=30)
Path("python-final.png").write_bytes(image)
```

`render_image` returns image bytes. It captures the state just before exit by default; use `breakpoint_line=4` to select a line, or `(4, 2)` to select an occurrence (occurrence numbers start at 1). It owns its browser and does not accept a session.

Pass `format="SVG"` to obtain UTF-8 SVG bytes with editable text and vector shapes:

```python
svg = render_image(java_source, format="SVG", dpi=2, timeout_secs=30)
Path("python-final.svg").write_bytes(svg)
```

The same format is supported by `render_images`, batch jobs, `generate_image`, and `generate_step_images`. For SVG, `dpi` scales display dimensions without changing the layout or `viewBox`. Fonts are not embedded; see the [SVG export contract](docs/cli.md#svg-exports) for font-substitution behavior.

## Select lines and repeated occurrences

```python
images = render_images(java_source, {3, 4}, timeout_secs=30)
for line, image in images.items():
    Path(f"python-line{line}.png").write_bytes(image)

occurrences = render_images(
    java_source, {4}, render_all_breakpoint_occurrences=True, timeout_secs=30
)
for line, frames in occurrences.items():
    for index, image in enumerate(frames):
        Path(f"python-line{line}-{index}.png").write_bytes(image)
```

Normally the result maps source lines to bytes and selects the last execution of each line. With `render_all_breakpoint_occurrences=True`, each value is a list of images in execution order. Do not assume every requested line appears: non-executable or unreached lines may not produce a snapshot.

## Configure layouts

```python
image = render_image(
    java_source,
    array_orientation="vertical",
    include_types=True,
    dpi=2,
    timeout_secs=30,
)
Path("python-layout.png").write_bytes(image)
```

Array settings also include `alternate_array_orientations` and `array_orientations={"42": "vertical"}`. Overrides use heap IDs from a trace, not Java variable names. They affect presentation and do not change trace-cache keys. See the [array guide](docs/array-orientation/README.md).

## Reuse browsers and cache traces

```python
with RenderingSession(max_browsers=2, cache_dir=Path(".cache/traces")) as session:
    images = render_images(java_source, {3, 4}, session=session, timeout_secs=30)
    larger = render_images(
        java_source, {3, 4}, dpi=2, session=session, timeout_secs=30
    )
    for line, image in larger.items():
        Path(f"python-large{line}.png").write_bytes(image)
```

A session reuses browsers. Trace caching is separate: omit `cache_dir` for no persistent cache; set `cache_traces=True` for memory-only caching. By default, every request executes Java again. Cache keys include execution arguments, JDK release identity, and tracer URL and checksum. Different breakpoint selections and occurrence settings remain distinct. Failed requests are not cached; damaged cache entries are regenerated.

### Share trace caches across input locations

The default cache binds literal JDK and argument paths. For controlled programs,
opt into a separate content identity policy:

```python
from cs1302_code_visualizer import RenderingSession, TraceCacheIdentity

with RenderingSession(
    cache_dir=Path(".cache/shared-traces"),
    cache_identity=TraceCacheIdentity(paths_unobservable=True),
) as session:
    trace = session.generate_trace(
        Path("/opt/jdk-25"),
        java_source,
        breakpoints={3, 4},
        extra_tracer_args=["--class-path=/opt/dependencies/example.jar"],
    )
```

`paths_unobservable=True` is a caller guarantee: the program's output and trace
must not depend on `java.home`, `java.class.path`, stack-trace filenames, or other
filesystem locations. External inputs and the host environment must also be
equivalent wherever the cache is shared. This policy does not normalize the Java
process's observable paths or make arbitrary programs safe to cache.

Execution still receives the original paths. Only cache identity changes:

- An explicit JDK home is required. Its complete file tree is hashed, including
  launchers, modules, native libraries, configuration, relative names, and file
  modes. The `release` file alone is insufficient. File symlinks bind their target
  bytes; directory symlinks, missing files, and unreadable inputs are rejected.
- Each `--class-path=...` argument binds the SHA-256 hashes of its JARs in order,
  using the host's classpath separator. Entries must be explicit standalone JAR
  files. Empty entries, wildcards, directories, and manifest `Class-Path`
  dependencies or JAR indexes are rejected. Other spellings (including split `--class-path`
  arguments) and unknown flags remain fully bound as literal arguments.
- Stdin files bind their bytes instead of their locations. Source, breakpoints,
  stdin strings, execution flags, session JVM flags, and the tracer pin remain
  part of the key.

Files are rehashed before every cache lookup, including memory-cache lookups.
This costs a full JDK read per request; the policy does not trust caller-supplied
hashes or file timestamps. Keep all inputs unchanged from identity calculation
through execution. Concurrent modification is outside this contract.

The policy applies to every cached trace in the session, including traces
requested through the rendering APIs. It does not enable caching by itself.
Schema 3 keys regenerate earlier raw records on first use; old records remain
eligible for normal pruning. Default and opted-in records never share a key.

A session leases browsers exclusively and keeps at most `max_browsers` alive across DPI settings. Reuse requires matching DPI, headless, and debug settings. Each render loads a fresh frontend document. Failed render or viewport reset discards the browser without retrying the request; the next request replaces it. The context manager closes browsers even after an exception. Sessions do not span processes or separate runs.

Persistent traces are not removed automatically:

```python
from cs1302_code_visualizer.session import prune_trace_cache

preview = prune_trace_cache(Path(".cache/traces"), max_age_days=30, dry_run=True)
print(preview)
```

Set `dry_run=False` to remove entries unused for the selected period, or delete the cache directory to force retracing. Counts include only successful removals (or candidates in dry-run mode); inaccessible entries are skipped.

## Render independent snapshots together

For existing JSON payloads that share rendering options, use
`generate_snapshot_images`:

```python
from pathlib import Path

from cs1302_code_visualizer import RenderingSession, generate_snapshot_images

payloads = [Path(name).read_text(encoding="utf-8") for name in ("first.json", "second.json")]
with RenderingSession(max_browsers=2) as session:
    images = generate_snapshot_images(payloads, format="SVG", theme="auto", session=session)
for index, image in enumerate(images):
    Path(f"snapshot-{index}.svg").write_bytes(image)
```

Each string is an independent payload and may contain a different program.
The result preserves input order, including repeated payloads. Empty input returns
an empty list without launching a browser. An error raises without returning a
partial list; callers may retry the individual payloads to isolate a failure.
All payloads in a call use the same options, including breakpoint selection and
`theme` (`light`, `dark`, `auto`, or omitted for adaptive output). Each image gets
its own tight crop. Declared-type columns reserve enough width for every requested
snapshot in the call. Changing input order does not change that budget; changing
batch membership can change column widths and framing.

The API keeps one browser lease and host document for the call. Subsequent payloads
load the unchanged renderer in fresh full-viewport frames, then discard those
frames. This preserves the font-loading timing and heap spacing of individual
images. Only the type-width budget is shared; diagram layout history is not.
`generate_step_images` remains the API for chronological steps of one trace.
Singleton inputs and the `json-pre` visualizer use the individual-image path.
For parallel builds, submit bounded groups through the same `RenderingSession`;
one group occupies one browser until its images are complete.

## Handle failures and program input

```python
from cs1302_code_visualizer import CodeVisError, CodeVisualizerError

try:
    image = render_image(java_source, stdin="sample input\n", timeout_secs=30)
except (CodeVisError, CodeVisualizerError, OSError, ValueError) as exc:
    print(f"Could not render program: {exc}")
else:
    Path("python-input.png").write_bytes(image)
```

Use `stdin` or `stdin_file` to supply input to the Java program. Set a trace timeout appropriate to your build. Errors can arise during dependency installation, tracing, rendering, or file output; inspect chained exceptions when diagnosing failures. The exception families differ between APIs, and browser/dependency failures can also surface their underlying exceptions. Let unexpected failures fail your build.

## Other public APIs

- `BatchRenderJob` and `render_batch_images`: render multiple jobs and yield image mappings in input order, optionally using a shared session.
- `generate_trace`: produce a trace for a selected JDK and source.
- `generate_image`, `generate_step_images`, and `generate_snapshot_images`: render existing trace JSON, optionally with a session.
- `render_html`: produce an HTML embed from a trace.

Tracing and breakpoint listing align each child process's `JAVA_HOME` and leading `PATH` entry with the selected JDK, including reusable batch tracers. An explicit JDK selection therefore takes precedence over a different inherited `JAVA_HOME`. These child settings leave the calling Python process's environment unchanged.

See the exported APIs and docstrings in [the package](cs1302_code_visualizer/__init__.py), [browser driver](cs1302_code_visualizer/browser_driver.py), and [session module](cs1302_code_visualizer/session.py) for signatures and return types. For example, `help(render_images)` shows the installed version's parameter documentation.

## Visualization themes

Image APIs (`render_image`, `render_images`, `BatchRenderJob`, `generate_image`, and `generate_step_images`) accept `theme="light"`, `"dark"`, or `"auto"`. For a fixed dark SVG:

```python
svg = render_image(java_source, format="SVG", theme="dark", timeout_secs=30)
Path("python-dark.svg").write_bytes(svg)
```

Omit `theme` (or pass `None`) for a light standalone SVG that follows an ancestor's `data-theme` when embedded inline. Explicit Auto follows the viewing system's preference independently of the host's manual choice. Raster output captures the rendering browser's theme at export time and cannot switch afterward. Themes affect presentation, not trace-cache keys.

For an interactive embed, first create `trace.json` with `generate_trace < Main.java > trace.json` and load a matching frontend bundle. Assuming your site serves this checkout's built `vis-module.bundle.js` at `/assets/vis-module.bundle.js`:

```python
from cs1302_code_visualizer import render_html

trace = Path("trace.json").read_text(encoding="utf-8")
html = render_html(trace, bundle_url="/assets/vis-module.bundle.js")
Path("memory-embed.html").write_text(html, encoding="utf-8")
```

Insert this snippet into your page and set an ancestor, such as the page's `body`, to `data-theme="light"`, `"dark"`, or `"auto"`. Omit `theme` in `render_html` to follow that attribute. Pass `theme="dark"` or `theme="auto"` to override it for that instance. Without `bundle_url`, the helper uses the installed package version's GitHub release bundle URL; that release asset must be available.

See the [theme guide](docs/themes.md) for a complete static HTML recipe, a three-frame visual comparison, CSS color overrides, print behavior, and the scope of the contrast checks. The [accessibility guide](docs/accessibility.md) maps features to WCAG 2.2 criterion levels and explains how to preserve SVG descriptions when embedding or converting exports.

## Recover partial batch traces

`BatchTracerClient.execute` and futures returned by `submit` continue to raise
`CodeVisTraceGeneratorError` for every non-completed job. A guest exception is
still a failure; callers must explicitly choose whether to display its partial trace.

```python
from cs1302_code_visualizer.batch_tracer import BatchTraceJob, BatchTracerClient
from cs1302_code_visualizer.errors import CodeVisTraceGeneratorError

with BatchTracerClient(workers=1) as client:
    try:
        trace = client.execute(BatchTraceJob(source=java_source))
    except CodeVisTraceGeneratorError as error:
        result = error.batch_result
        if result is None or result.get("stopReason") != "guest_exception":
            raise
        trace = error.partial_trace
        if trace is None:
            raise
        print(error.stderr)
        print(result.get("diagnostics", []))
        # Render trace while also displaying the failure metadata.
```

`batch_result` preserves all result fields, including `status`, `stopReason`,
`phase`, `complete`, `diagnostics`, `counters`, and `limits`. Its trace receives the
same heap normalization and enum filtering as successful traces. `partial_trace`
is that trace dictionary, or `None` when no trace object was returned. Non-batch
errors have neither a batch result nor a partial trace. Trace payloads are not
included in automatic exception notes.

For batch response errors, `stdout` and `stderr` are the captured guest streams.
Compiler and tracer diagnostics are retained in `batch_result` and exception notes;
they are no longer substituted for `stderr`. A diagnostic naming an exception
class is not a captured stack trace. The pinned tracer v3.2.2 captures uncaught
guest exceptions in stderr and attaches the final output to the terminal
`step_line` snapshot. That snapshot may repeat the preceding source location
while adding the exception output. Older tracers such as v3.1.2 may return empty
guest stderr even when `stopReason` is `guest_exception`.

Tracer v3.2.2 resolves generic method stack labels from source invocation bindings.
Explicit wider type arguments retain their declared types, and ambiguous or
unsupported inference keeps unresolved type variables. Regenerate cached traces
and images after updating the pin; the visualizer renders the supplied type labels.

## Readiness failure and recovery contract

The low-level `browser_driver.generate_image`, `generate_step_images`,
`generate_snapshot_images`, and `online_python_tutor_frontend` APIs accept an
optional `attempt` from `cs1302_code_visualizer.readiness.RenderAttempt`.
Supply a request/image identifier, source location, and attempt identifier from
one caller-owned budget. For a batch, the request identifier describes the batch;
the diagnostic payload SHA-256 distinguishes the failing resolved snapshot.
The hash covers the JSON actually submitted, including snapshot layout metadata.
These observational identities never change image/cache identities or labels.

Catch `readiness.ReadinessTimeout` for expiry of the readiness wait. A responsive
document has a four-second observation window. Completion of visualizer
construction renews that window once so the existing deferred connector redraw
can finish. An already-constructed document starts in its settling window;
duplicate milestones and unrelated DOM changes grant no additional time. Only
the final ready marker permits capture, and explicit frontend errors take priority.

The readiness command has an eight-second ceiling from waiter entry, enforced
by the document and a remote script watchdog. A caller's shorter script timeout
is preserved; the previous setting is restored afterward. Expiry of this specific
remote script command becomes `ReadinessTimeout` with its Selenium cause retained.
This is not a deadline for navigation, export, diagnostics, or cleanup. JavaScript
timers cannot interrupt blocked rendering, and a hung browser transport still
requires the caller's cancellation/ownership mechanism. Initial and replacement
documents use the same document-local contract. No constructor, redraw, layout,
or image-capture work is skipped.

`ReadinessTimeout` remains a Selenium `NoSuchElementException` for existing
callers. Catch `readiness.BrowserTransportError` for concrete Selenium
`InvalidSessionIdException` or `NoSuchWindowException`; its cause retains the
original error. Other WebDriver errors remain unclassified, including script,
configuration and unknown transport errors. Explicit frontend, layout and export
failures remain `ValueError`; malformed JSON, publication errors, programmer
errors and cancellation retain their original types. Diagnosis failure preserves
the original exception, so callers must not assume every failure is classified.

`readiness.render_diagnostic(exception)` returns immutable bounded evidence when
available. Marker and console values of `None` mean observation was unavailable;
`False`, an empty error string, and an empty console tuple mean observed absence.
Replacement preparation identifies the next resolved snapshot, but its markers
remain unknown until the driver enters that snapshot's document. Frame entry or
cleanup failures likewise leave markers unknown when their document ownership
is uncertain. More specific evidence captured inside the frame is retained.
Console messages describe the browser log, which can span documents; capture
retains the last eight severe records after filtering other severity levels.
Caller identifiers, error markers, and each of at most eight console messages are
limited to 512 characters. No payload, environment, or trace contents are dumped.
The browser session ID identifies the lease's browser across requests; the caller
attempt ID distinguishes individual borrows. Timings describe the failing scope,
including work before its error. More specific nested evidence is preserved.

There are no renderer retries. The downstream owner must count snapshot attempts
and individual fallback attempts against the same image budget, retain successful
siblings, retry only classified failures, and propagate cancellation immediately.
It can set `RenderAttempt(fresh_browser=True)` for recovery through an existing
`RenderingSession`. This avoids every idle lease, evicts only an idle browser if
capacity requires it, waits for active capacity, and never resets the pool or
closes unrelated active browsers. `session.browser(..., fresh=True)` exposes the
same primitive. Failed leases are discarded; session closure wakes waiters and
active browsers close on return. Retry frozen payloads through the render APIs;
this performs no tracing. Batch APIs return no partial list on failure. Render
APIs return bytes and leave atomic publication and aggregate failure reporting to
the caller. This prerequisite does not implement the Book's shared retry budget.
