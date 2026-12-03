"""Explicit cache identity policy for controlled, path-independent Java programs."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zipfile import ZipFile


def _file_digest(path: Path) -> str:
    """Hash a regular file, refusing special files before opening them."""
    if not path.is_file():
        raise ValueError(f"Cache identity requires a regular file: {path}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _jdk_digest(home: Path) -> str:
    """Hash the complete tree, including native libraries and configuration."""
    for name in ("release", "bin/java", "bin/javac", "lib/modules"):
        # Windows launchers have an executable suffix.
        path = home / name
        if os.name == "nt" and name.startswith("bin/"):
            path = path.with_suffix(".exe")
        if not path.is_file():
            raise ValueError(f"Cache identity requires a regular file: {path}")
    entries = []
    for directory, dirs, files in os.walk(home, followlinks=False, onerror=_raise_walk_error):
        for name in sorted(dirs + files):
            path = Path(directory) / name
            relative = path.relative_to(home).as_posix()
            if path.is_dir():
                if path.is_symlink():
                    raise ValueError(f"JDK directory symlinks are unsupported: {path}")
                entries.append((relative, "directory"))
            else:
                entries.append((relative, stat.S_IMODE(path.stat().st_mode), _file_digest(path)))
    return hashlib.sha256(json.dumps(sorted(entries)).encode()).hexdigest()


def _raise_walk_error(error: OSError) -> None:
    """Do not silently omit unreadable JDK directories."""
    raise error


def _jar_digest(path: Path) -> str:
    """Hash a standalone JAR, rejecting implicit manifest dependencies."""
    digest = _file_digest(path)
    with ZipFile(path) as jar:
        for name in jar.namelist():
            if name.upper() == "META-INF/INDEX.LIST":
                raise ValueError(f"JAR indexes are unsupported: {path}")
            if name.upper() == "META-INF/MANIFEST.MF":
                manifest = jar.read(name).replace(b"\r\n", b"\n").replace(b"\r", b"\n")
                manifest = manifest.replace(b"\n ", b"")
                if any(line.lower().startswith(b"class-path:") for line in manifest.splitlines()):
                    raise ValueError(f"JAR manifest Class-Path is unsupported: {path}")
    return digest


@dataclass(frozen=True, kw_only=True)
class TraceCacheIdentity:
    """Opt into content identities under an explicit caller contract.

    The caller guarantees that programs cannot observe input locations and that
    JDKs, standalone JARs and stdin files stay unchanged during each request.
    Other external inputs and the host environment must be equivalent wherever
    the cache is shared. This policy does not make arbitrary Java programs pure.

    Only ``--class-path=<ordered JAR paths>`` is normalized. Other arguments
    remain literal. Files are rehashed on every lookup; no supplied digest is
    trusted. JDK directory symlinks and JAR manifest Class-Path are rejected.

    Args:
        paths_unobservable: Must be True to acknowledge the caller contract.
    """

    paths_unobservable: bool

    def __post_init__(self) -> None:
        """Require an explicit acknowledgement of the path-observability contract."""
        if self.paths_unobservable is not True:
            raise ValueError("Location-independent cache identity requires paths_unobservable=True")

    def project(self, execution_inputs: dict[str, Any]) -> dict[str, Any]:
        """Return cache inputs without modifying the arguments used for execution.

        Args:
            execution_inputs: Bound trace-generator arguments with defaults applied.

        Returns:
            A separate mapping with verified content identities.

        Raises:
            ValueError: If an input is missing or unsupported.
            OSError: If an input cannot be read.
            zipfile.BadZipFile: If a classpath entry is not a JAR archive.
        """
        values = dict(execution_inputs)
        if values["java_home"] is None:
            raise ValueError("Location-independent identity requires an explicit java_home")
        values["java_home"] = {"jdk_tree_sha256": _jdk_digest(Path(values["java_home"]))}
        args = values.get("extra_tracer_args")
        if args is not None:
            projected: list[Any] = []
            for arg in args:
                if arg.startswith("--class-path="):
                    paths = arg.removeprefix("--class-path=").split(os.pathsep)
                    if any(not path or "*" in path for path in paths):
                        raise ValueError("Classpath identity requires explicit nonempty JAR paths")
                    projected.append({"class_path_sha256": [_jar_digest(Path(p)) for p in paths]})
                else:
                    projected.append(arg)
            values["extra_tracer_args"] = projected
        stdin_file = values.get("stdin_file")
        if stdin_file is not None:
            values["stdin_file"] = {"sha256": _file_digest(Path(stdin_file))}
        return values
