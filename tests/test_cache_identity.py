"""Contract tests for location-independent raw trace caching."""

import hashlib
import json
import os
import shutil
from pathlib import Path
from unittest.mock import Mock
from zipfile import BadZipFile, ZipFile

import pytest

from cs1302_code_visualizer import RenderingSession, TraceCacheIdentity, trace_generator
from cs1302_code_visualizer.cache_identity import _jdk_digest, _raise_walk_error


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    home = tmp_path / "jdk"
    for name in ("release", "bin/java", "bin/javac", "lib/modules", "lib/runtime", "conf/security"):
        path = home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
    jars = []
    for name in ("one", "two"):
        jar = tmp_path / f"{name}.jar"
        with ZipFile(jar, "w") as archive:
            archive.writestr("Example.class", name)
        jars.append(jar)
    generate = Mock(return_value='{"trace": []}')
    monkeypatch.setattr(trace_generator, "generate_trace", generate)
    monkeypatch.setattr(trace_generator, "ensure_code_tracer_installed", Mock())
    monkeypatch.setattr(
        trace_generator, "read_tracer_url_and_sum_from_toml", lambda: ("url", "pin")
    )
    return home, jars, generate


def policy():
    return TraceCacheIdentity(paths_unobservable=True)


def classpath(jars):
    return ["--class-path=" + os.pathsep.join(map(str, jars))]


def test_relocated_inputs_share_disk_cache_and_preserve_execution(tmp_path, inputs):
    home, jars, generate = inputs
    stdin = tmp_path / "stdin"
    stdin.write_text("hello")
    other = tmp_path / "relocated"
    other.mkdir()
    shutil.copytree(home, other / "jdk")
    copied = [Path(shutil.copyfile(jar, other / jar.name)) for jar in jars]
    copied_stdin = Path(shutil.copyfile(stdin, other / "input"))
    for jdk, cp, input_file in ((home, jars, stdin), (other / "jdk", copied, copied_stdin)):
        with RenderingSession(cache_dir=tmp_path / "cache", cache_identity=policy()) as session:
            assert (
                session.generate_trace(
                    jdk, "source", extra_tracer_args=classpath(cp), stdin_file=input_file
                )
                == '{"trace": []}'
            )
    assert generate.call_count == 1
    assert generate.call_args.args == (home, "source")
    assert generate.call_args.kwargs == {"extra_tracer_args": classpath(jars), "stdin_file": stdin}


def test_default_remains_path_sensitive(tmp_path, inputs):
    home, jars, generate = inputs
    other = tmp_path / "other"
    shutil.copytree(home, other)
    with RenderingSession(cache_traces=True) as session:
        session.generate_trace(home, "source", extra_tracer_args=classpath(jars))
        session.generate_trace(other, "source", extra_tracer_args=classpath(jars))
    assert generate.call_count == 2


@pytest.mark.parametrize(
    "relative", ["bin/java", "bin/javac", "lib/modules", "lib/runtime", "conf/security", "release"]
)
def test_changed_jdk_bytes_invalidate_memory_cache(inputs, relative):
    home, _, generate = inputs
    with RenderingSession(cache_traces=True, cache_identity=policy()) as session:
        session.generate_trace(home, "source")
        (home / relative).write_bytes(b"changed")
        session.generate_trace(home, "source")
    assert generate.call_count == 2


def test_classpath_order_and_content_invalidate(inputs):
    home, jars, generate = inputs
    with RenderingSession(cache_traces=True, cache_identity=policy()) as session:
        session.generate_trace(home, "source", extra_tracer_args=classpath(jars))
        session.generate_trace(home, "source", extra_tracer_args=classpath(list(reversed(jars))))
        with ZipFile(jars[0], "w") as archive:
            archive.writestr("Example.class", "changed")
        session.generate_trace(home, "source", extra_tracer_args=classpath(jars))
    assert generate.call_count == 3


@pytest.mark.parametrize(
    "change",
    [
        {"java_program": "changed"},
        {"breakpoints": {4}},
        {"stdin": "hello"},
        {"inline_strings": True},
        {"timeout_secs": 12},
        {"remove_main_args_parameter": False},
        {"accumulate_breakpoints": True},
        {"include_enum_static_fields": True},
        {"auto_detect": True},
        {"type_style": "qualified"},
        {"eval_enum_hash": False},
        {"all_breakpoints": True},
        {"extra_tracer_args": ["--unknown=/other/path"]},
        {"extra_tracer_args": ["--class-path", "/literal/path"]},
    ],
)
def test_other_execution_inputs_remain_bound(inputs, change):
    home, _, generate = inputs
    with RenderingSession(cache_traces=True, cache_identity=policy()) as session:
        values = {"java_home": home, "java_program": "source"}
        session.generate_trace(**values)
        session.generate_trace(**(values | change))
    assert generate.call_count == 2


def test_stdin_pin_and_jvm_flags_invalidate(tmp_path, inputs, monkeypatch):
    home, _, generate = inputs
    stdin = tmp_path / "stdin"
    stdin.write_text("first")
    for flags in ([], ["-Xmx128m"]):
        with RenderingSession(
            cache_dir=tmp_path / "cache", cache_identity=policy(), extra_jvm_args=flags
        ) as session:
            session.generate_trace(home, "source", stdin_file=stdin)
            stdin.write_text("second")
            session.generate_trace(home, "source", stdin_file=stdin)
            monkeypatch.setattr(
                trace_generator, "read_tracer_url_and_sum_from_toml", lambda: ("url", "new-pin")
            )
            session.generate_trace(home, "source", stdin_file=stdin)
    assert generate.call_count == 4


def test_schema_two_record_is_not_reused(tmp_path, inputs):
    home, _, generate = inputs
    from cs1302_code_visualizer.session import _TRACE_SIGNATURE

    bound = _TRACE_SIGNATURE.bind(home, "source")
    bound.apply_defaults()
    values = dict(bound.arguments)
    values.update(
        java_home=str(home),
        jdk_release="release",
        breakpoints=sorted(values["breakpoints"]),
        tracer=("url", "pin"),
        schema=2,
    )
    key = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
    trace = '{"old": true}'
    (tmp_path / f"{key}.json").write_text(
        json.dumps({
            "key": key,
            "trace": json.loads(trace),
            "sha256": hashlib.sha256(trace.encode()).hexdigest(),
        })
    )
    with RenderingSession(cache_dir=tmp_path) as session:
        assert session.generate_trace(home, "source") == '{"trace": []}'
    assert generate.call_count == 1


def test_contract_and_missing_home():
    with pytest.raises(ValueError, match="paths_unobservable"):
        TraceCacheIdentity(paths_unobservable=False)
    with pytest.raises(ValueError, match="explicit java_home"):
        policy().project({"java_home": None})


@pytest.mark.parametrize(
    "argument", ["--class-path=", "--class-path=*", "--class-path=/missing.jar"]
)
def test_invalid_classpaths_fail_before_execution(inputs, argument):
    home, _, generate = inputs
    with (
        RenderingSession(cache_traces=True, cache_identity=policy()) as session,
        pytest.raises(ValueError),
    ):
        session.generate_trace(home, "source", extra_tracer_args=[argument])
    generate.assert_not_called()


def test_manifest_dependency_invalid_archive_and_directory_rejected(inputs):
    home, jars, generate = inputs
    with ZipFile(jars[0], "w") as archive:
        archive.writestr(
            "META-INF/MANIFEST.MF", "Manifest-Version: 1.0\r\nClass-Path: dependency.jar\r\n"
        )
    with RenderingSession(cache_traces=True, cache_identity=policy()) as session:
        with pytest.raises(ValueError, match="manifest Class-Path"):
            session.generate_trace(home, "source", extra_tracer_args=classpath(jars))
        jars[0].write_text("not a jar")
        with pytest.raises(BadZipFile):
            session.generate_trace(home, "source", extra_tracer_args=classpath(jars))
        with pytest.raises(ValueError, match="regular file"):
            session.generate_trace(home, "source", extra_tracer_args=classpath([home]))
    generate.assert_not_called()


def test_plain_manifest_and_empty_args(inputs):
    home, jars, _ = inputs
    with ZipFile(jars[0], "w") as archive:
        archive.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\r\n")
    assert policy().project({"java_home": home, "extra_tracer_args": classpath(jars)})
    assert policy().project({"java_home": home, "extra_tracer_args": []})["extra_tracer_args"] == []


def test_jdk_symlinks_and_missing_files(inputs):
    home, _, _ = inputs
    (home / "linked-runtime").symlink_to(home / "lib/runtime")
    first = _jdk_digest(home)
    (home / "lib/runtime").write_text("new")
    assert first != _jdk_digest(home)
    (home / "linked-dir").symlink_to(home / "lib", target_is_directory=True)
    with pytest.raises(ValueError, match="directory symlinks"):
        _jdk_digest(home)
    (home / "bin/java").unlink()
    with pytest.raises(ValueError, match="regular file"):
        _jdk_digest(home)


def test_walk_errors_are_not_ignored():
    with pytest.raises(PermissionError):
        _raise_walk_error(PermissionError("denied"))


def test_windows_launcher_names(inputs, monkeypatch):
    from types import SimpleNamespace

    from cs1302_code_visualizer import cache_identity

    home, _, _ = inputs
    for name in ("java", "javac"):
        (home / "bin" / name).rename(home / "bin" / f"{name}.exe")
    monkeypatch.setattr(cache_identity, "os", SimpleNamespace(name="nt", walk=os.walk))
    assert _jdk_digest(home)


def test_identity_does_not_enable_caching(inputs):
    home, _, generate = inputs
    with RenderingSession(cache_identity=policy()) as session:
        session.generate_trace(home, "source")
        session.generate_trace(home, "source")
    assert generate.call_count == 2


@pytest.mark.parametrize(
    "name, content",
    [
        ("meta-inf/manifest.mf", "Manifest-Version: 1.0\rClass-\r Path: other.jar\r"),
        ("META-INF/INDEX.LIST", "JarIndex-Version: 1.0\n\nother.jar\n"),
    ],
)
def test_implicit_jar_dependencies_cannot_bypass_validation(inputs, name, content):
    home, jars, _ = inputs
    with ZipFile(jars[0], "w") as archive:
        archive.writestr(name, content)
    with pytest.raises(ValueError, match="unsupported"):
        policy().project({"java_home": home, "extra_tracer_args": classpath(jars)})


def test_batch_jdk_replacement_uses_fresh_process_and_safe_disk_record(inputs, tmp_path, monkeypatch):
    from cs1302_code_visualizer import session as session_module

    home, _, _ = inputs
    executions = []

    def oneshot(*args, **kwargs):
        executions.append("fresh")
        return '{"jdk": "new"}'

    monkeypatch.setattr(trace_generator, "generate_trace", oneshot)
    client = Mock()
    client.execute.return_value = {"jdk": "old"}
    factory = Mock(return_value=client)
    monkeypatch.setattr(session_module, "BatchTracerClient", factory)
    cache = tmp_path / "cache"
    with RenderingSession(cache_dir=cache, cache_identity=policy()) as session:
        assert json.loads(session.generate_trace(home, "source")) == {"jdk": "old"}
        session.generate_trace(home, "other source")
        assert client.execute.call_count == 2
        (home / "lib/modules").write_bytes(b"replacement runtime")
        assert json.loads(session.generate_trace(home, "source")) == {"jdk": "new"}
        assert client.execute.call_count == 2
    with RenderingSession(cache_dir=cache, cache_identity=policy()) as session:
        assert json.loads(session.generate_trace(home, "source")) == {"jdk": "new"}
    assert executions == ["fresh"]
    factory.assert_called_once()
