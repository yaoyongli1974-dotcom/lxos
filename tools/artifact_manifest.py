#!/usr/bin/env python3
"""Deterministic artifact path/identity closure for GitHub Actions evidence.

All uploaded evidence lives under ``build/``.  upload-artifact v4 strips that
common prefix, so a downloaded artifact root contains ``iso/...``,
``test/reports/...`` and ``release/...``.  This tool records (``create``) and
enforces (``verify``) the exact set of files that make up that artifact.

The index stores POSIX paths relative to ``build/`` and the identity of the
run that produced them.  Verification is fail-closed: identity mismatches,
duplicate entries, path traversal, symlinks, missing/changed files and
unexpected files all block success.  Only an overall PASS exits zero.  No
secret material is read or logged.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import stat
import sys
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from boot_status import FAIL, NOT_VERIFIED, PASS, Record, evaluate
from lxos_meta import MetadataError, iso_filename_for, resolve_single_iso

SCHEMA_VERSION = 1
LAYOUT = "build-prefix-stripped"
_CHUNK_SIZE = 1024 * 1024
_MAX_DETAIL_PATHS = 20
_HEX = frozenset("0123456789abcdef")

IDENTITY_FIELDS: tuple[str, ...] = (
    "artifact_name",
    "commit",
    "version",
    "architecture",
    "run_id",
    "run_attempt",
    "workflow",
    "build_id",
)


class ManifestError(ValueError):
    """Raised when an index cannot be created without ambiguity."""


@dataclass(frozen=True)
class Identity:
    """Identity of the single run that is allowed to own an artifact."""

    artifact_name: str
    commit: str
    version: str
    architecture: str
    run_id: str
    run_attempt: str
    workflow: str
    build_id: str

    def as_dict(self) -> dict[str, str]:
        """Return the identity fields in stable, index-friendly form."""
        return {field: _text(getattr(self, field)) for field in IDENTITY_FIELDS}


def canonical_hash(document: dict[str, Any]) -> str:
    """Hash a document canonically, excluding its own ``report_sha256``."""
    payload = {key: value for key, value in document.items() if key != "report_sha256"}
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
            "utf-8"
        )
    ).hexdigest()


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    return str(value)


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_regular(path: Path) -> bool:
    try:
        return stat.S_ISREG(path.stat(follow_symlinks=False).st_mode)
    except OSError:
        return False


def _relative_key(path: Path, build_dir: Path) -> str | None:
    """Return the POSIX path relative to ``build/``; None when outside it."""
    try:
        return path.relative_to(build_dir).as_posix()
    except ValueError:
        return None


def _valid_relative(path: str) -> bool:
    """Reject absolute, dotted, empty, backslash and duplicated-separator paths."""
    if not path or "\x00" in path or "\\" in path or path.startswith("/"):
        return False
    if "//" in path or path.endswith("/"):
        return False
    parts = PurePosixPath(path).parts
    return not PurePosixPath(path).is_absolute() and all(part not in {".", ".."} for part in parts)


def _has_symlink_component(path: Path, build_dir: Path) -> bool:
    """Detect a symlink anywhere between ``build/`` and ``path`` inclusive."""
    relative = _relative_key(path, build_dir)
    if relative is None:
        return True
    current = build_dir
    for part in PurePosixPath(relative).parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _summarise(paths: list[str]) -> str:
    shown = paths[:_MAX_DETAIL_PATHS]
    extra = len(paths) - len(shown)
    detail = ", ".join(shown) if shown else "none"
    return f"{detail} (+{extra} more)" if extra else detail


def _build_dir(root: Path) -> Path:
    """Resolve the build directory, refusing to follow a symlinked root."""
    resolved = Path(root).resolve()
    build_dir = resolved / "build"
    if build_dir.is_symlink() or not build_dir.is_dir():
        raise ManifestError("build directory is missing or is a symlink")
    return build_dir


def create_index(
    root: Path,
    identity: Identity,
    paths: list[str],
    output: Path,
) -> dict[str, Any]:
    """Create the artifact index from explicit globs under ``<root>/build``.

    Every glob must match at least one regular file.  Ambiguous input (a
    duplicate path, a symlink, a path escaping the build directory or an
    unreadable file) is an error: no index is written in that case.
    """
    build_dir = _build_dir(root)
    root_resolved = Path(root).resolve()
    output_path = output if output.is_absolute() else root_resolved / output
    output_key = _relative_key(output_path, build_dir)
    errors: list[str] = []
    files: dict[str, dict[str, Any]] = {}

    for raw in paths:
        pattern = Path(raw)
        if pattern.is_absolute() or ".." in pattern.parts:
            errors.append(f"glob escapes build directory: {raw}")
            continue
        try:
            matches = sorted(build_dir.glob(raw), key=lambda item: item.as_posix())
        except (ValueError, OSError) as exc:
            errors.append(f"invalid glob {raw!r}: {type(exc).__name__}")
            continue
        # A previous index is never part of its own file set.
        matches = [item for item in matches if _relative_key(item, build_dir) != output_key]
        if not matches:
            errors.append(f"no files match glob: {raw}")
        for match in matches:
            relative = _relative_key(match, build_dir)
            if relative is None or not _valid_relative(relative):
                errors.append(f"path escapes build directory: {raw}")
                continue
            if match.is_symlink() or _has_symlink_component(match, build_dir):
                errors.append(f"symlink path: {relative}")
                continue
            try:
                info = match.stat(follow_symlinks=False)
            except OSError:
                errors.append(f"unreadable file: {relative}")
                continue
            if not stat.S_ISREG(info.st_mode):
                errors.append(f"not a regular file: {relative}")
                continue
            try:
                digest = _sha256_file(match)
            except OSError:
                errors.append(f"unreadable file: {relative}")
                continue
            if relative in files:
                errors.append(f"duplicate path: {relative}")
                continue
            files[relative] = {"path": relative, "sha256": digest, "size": info.st_size}

    # ISO identity is authoritative: exactly one ISO, at the canonical name.
    # There is no fallback to any other ISO that happens to match a glob.
    try:
        authoritative_iso = iso_filename_for(identity.version, architecture=identity.architecture)
    except MetadataError as exc:
        raise ManifestError(f"cannot derive authoritative ISO name: {exc}") from exc
    authoritative_key = f"iso/{authoritative_iso}"
    iso_keys = sorted(key for key in files if key.lower().endswith(".iso"))
    if len(iso_keys) != 1 or iso_keys[0] != authoritative_key:
        errors.append(
            f"expected exactly one authoritative ISO {authoritative_key!r}, found {iso_keys}"
        )

    if errors:
        raise ManifestError("; ".join(errors[:_MAX_DETAIL_PATHS]))

    document: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "layout": LAYOUT,
        "generated_at_utc": _utc_now(),
        **identity.as_dict(),
        "files": [files[key] for key in sorted(files)],
    }
    document["report_sha256"] = canonical_hash(document)
    _write_json(output_path, document)
    return document


def _write_json(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(document, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, path)
    except OSError:
        Path(temporary).unlink(missing_ok=True)
        raise


def _index_entries(document: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """Return structurally valid file entries and the reasons for bad ones."""
    raw = document.get("files")
    if not isinstance(raw, list):
        return [], ["files is not a list"]
    entries: list[dict[str, Any]] = []
    errors: list[str] = []
    for position, item in enumerate(raw):
        if not isinstance(item, dict):
            errors.append(f"files[{position}] is not an object")
            continue
        path = item.get("path")
        digest = item.get("sha256")
        size = item.get("size")
        valid_hash = isinstance(digest, str) and len(digest) == 64 and set(digest) <= _HEX
        valid_size = isinstance(size, int) and not isinstance(size, bool) and size >= 0
        if not isinstance(path, str) or not _valid_relative(path):
            errors.append(f"files[{position}] has an invalid path")
            continue
        if not valid_hash:
            errors.append(f"files[{position}] has an invalid sha256")
            continue
        if not valid_size:
            errors.append(f"files[{position}] has an invalid size")
            continue
        entries.append({"path": path, "sha256": digest, "size": size})
    return entries, errors


def _unexpected_files(build_dir: Path, indexed: set[str], exempt: set[str]) -> list[str]:
    """List every regular file/symlink under build/ that the index omits."""
    found: list[str] = []
    for directory, dirnames, filenames in os.walk(build_dir, followlinks=False):
        base = Path(directory)
        kept: list[str] = []
        for name in dirnames:
            candidate = base / name
            relative = _relative_key(candidate, build_dir)
            if relative is None:
                continue
            if candidate.is_symlink():
                if relative not in indexed and relative not in exempt:
                    found.append(relative)
            else:
                kept.append(name)
        dirnames[:] = kept
        for name in filenames:
            candidate = base / name
            relative = _relative_key(candidate, build_dir)
            if relative is None or relative in indexed or relative in exempt:
                continue
            # Any file-like entry not named by the index breaks closure.
            found.append(relative)
    return sorted(set(found))


def _expected_iso_rel(build_dir: Path, requested: Path) -> str | None:
    """Normalise --expected-iso to a path relative to build/."""
    if requested.is_absolute():
        return _relative_key(requested, build_dir)
    parts = requested.parts
    if parts and parts[0] == "build":
        requested = Path(*parts[1:])
    candidate = requested.as_posix()
    return candidate if _valid_relative(candidate) else None


def _read_hash_document(path: Path) -> str:
    """Read iso_sha256 from a build-info JSON document (empty when absent)."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(document, dict):
        return ""
    return _text(document.get("iso_sha256"))


def _read_sidecar(path: Path) -> str:
    """Read the first SHA256 token of a sha256sum-style sidecar."""
    try:
        tokens = path.read_text(encoding="utf-8", errors="replace").split()
    except OSError:
        return ""
    return tokens[0] if tokens else ""


def _check_expected_iso(
    root: Path,
    build_dir: Path,
    entries: list[dict[str, Any]],
    identity: Identity,
    expected_iso: Path | str | None,
    add: Callable[[str, str, str], None],
) -> None:
    """Cross-check the authoritative ISO identity across index, disk and evidence.

    The ISO name is derived from the run identity, never from a glob match.
    An explicit ``--expected-iso`` is accepted only when it normalises to that
    exact name inside ``build/iso/``; there is no fallback to another file.
    """
    try:
        authoritative = iso_filename_for(identity.version, architecture=identity.architecture)
    except MetadataError as exc:
        add("expected_iso", FAIL, f"cannot derive authoritative ISO name: {exc}")
        return
    authoritative_rel = f"iso/{authoritative}"

    requested = Path(expected_iso) if expected_iso is not None else build_dir / authoritative_rel
    iso_path_arg = requested
    declared_name = ""
    if requested.name.endswith(".sha256"):
        iso_path_arg = requested.with_name(requested.name[: -len(".sha256")])
    elif requested.suffix.lower() == ".json":
        if not requested.is_symlink() and _is_regular(requested):
            try:
                info = json.loads(requested.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                info = {}
            if isinstance(info, dict):
                declared_name = _text(info.get("iso_filename"))
        iso_path_arg = requested.with_name(declared_name) if declared_name else requested

    # A bare filename was historically accepted; resolve it to build/iso/.
    if iso_path_arg.parent == Path("."):
        iso_path_arg = build_dir / "iso" / iso_path_arg.name

    normalised = _expected_iso_rel(build_dir, iso_path_arg)
    if normalised is None:
        add("expected_iso", FAIL, "expected ISO path is outside the build directory")
        return
    if normalised != authoritative_rel or (declared_name and declared_name != authoritative):
        add(
            "expected_iso",
            FAIL,
            f"expected ISO {normalised!r} does not match authoritative name {authoritative_rel!r}",
        )
        return

    iso_entries = [
        entry for entry in entries if PurePosixPath(entry["path"]).name.lower().endswith(".iso")
    ]
    if len(iso_entries) != 1:
        add(
            "expected_iso",
            FAIL,
            f"expected exactly one indexed ISO, found {len(iso_entries)}",
        )
        return
    target = iso_entries[0]
    if target["path"] != authoritative_rel:
        add(
            "expected_iso",
            FAIL,
            f"indexed ISO {target['path']!r} does not match authoritative name "
            f"{authoritative_rel!r}",
        )
        return
    indexed_hash = _text(target["sha256"]).lower()

    # Strict on-disk resolution: no symlinks, no duplicates, no other name.
    try:
        iso_file = resolve_single_iso(
            root,
            explicit_name=authoritative,
            iso_dir=build_dir / "iso",
            version=identity.version,
            architecture=identity.architecture,
        )
    except (MetadataError, OSError, ValueError) as exc:
        add("expected_iso", FAIL, f"authoritative ISO cannot be resolved: {exc}")
        return

    evidence: dict[str, str] = {}
    with contextlib.suppress(OSError):
        evidence["iso_file"] = _sha256_file(iso_file).lower()
    sidecar = Path(str(iso_file) + ".sha256")
    if sidecar.is_symlink():
        add("expected_iso", FAIL, "ISO sidecar is a symlink")
        return
    if _is_regular(sidecar):
        sidecar_hash = _read_sidecar(sidecar).lower()
        if not sidecar_hash:
            add("expected_iso", FAIL, "ISO sidecar has no SHA256")
            return
        evidence["iso_sidecar"] = sidecar_hash

    for info_path in (
        iso_file.parent / "build-info.json",
        build_dir / "iso" / "build-info.json",
    ):
        if info_path.suffix.lower() != ".json" or info_path.is_symlink():
            continue
        if not _is_regular(info_path):
            continue
        info_hash = _read_hash_document(info_path).lower()
        if info_hash:
            evidence[f"build_info:{_relative_key(info_path, build_dir) or info_path.name}"] = (
                info_hash
            )
        try:
            info_doc = json.loads(info_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            info_doc = {}
        if isinstance(info_doc, dict):
            info_name = _text(info_doc.get("iso_filename"))
            if info_name and info_name != authoritative:
                add(
                    "expected_iso",
                    FAIL,
                    f"build-info ISO name {info_name!r} does not match {authoritative!r}",
                )
                return

    if not evidence:
        add("expected_iso", FAIL, "no ISO file hash available")
    elif all(value == indexed_hash for value in evidence.values()):
        add("expected_iso", PASS, f"ISO hash agrees with {len(evidence)} evidence source(s)")
    else:
        mismatched = sorted(key for key, value in evidence.items() if value != indexed_hash)
        add("expected_iso", FAIL, f"ISO hash disagrees with: {_summarise(mismatched)}")


def verify_index(
    root: Path,
    index: Path,
    identity: Identity,
    *,
    expected_iso: Path | str | None = None,
    output: Path | None = None,
) -> dict[str, Any]:
    """Verify an index against an expected identity and the real build tree.

    Never raises for a failed check: a canonical non-PASS report is returned
    so that the caller can publish an auditable failure.
    """
    root_resolved = Path(root).resolve()
    build_dir = root_resolved / "build"
    index_path = Path(index) if Path(index).is_absolute() else root_resolved / Path(index)
    checks: list[Record] = []

    def add(name: str, status: str, detail: str) -> None:
        checks.append(Record(name=name, status=status, detail=detail))

    if build_dir.is_symlink() or not build_dir.is_dir():
        add("build_dir", FAIL, "build directory is missing or is a symlink")
    else:
        add("build_dir", PASS, "build directory is real and readable")

    document: dict[str, Any] = {}
    try:
        if index_path.is_symlink():
            raise ManifestError("index is a symlink")
        loaded = json.loads(index_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ManifestError("index is not a JSON object")
        document = loaded
        add("index_readable", PASS, "index parsed")
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        add("index_readable", FAIL, f"index is missing or unreadable ({type(exc).__name__})")

    if document:
        if document.get("schema_version") == SCHEMA_VERSION and not isinstance(
            document.get("schema_version"), bool
        ):
            add("index_schema", PASS, f"schema_version={SCHEMA_VERSION}")
        else:
            add("index_schema", FAIL, "unsupported schema_version")
        if _text(document.get("layout")) == LAYOUT:
            add("index_layout", PASS, f"layout={LAYOUT}")
        else:
            add("index_layout", FAIL, "layout is not build-prefix-stripped")
        if _text(document.get("generated_at_utc")):
            add("index_generated_at", PASS, "generation timestamp present")
        else:
            add("index_generated_at", FAIL, "generation timestamp missing")

        expected = identity.as_dict()
        for field in IDENTITY_FIELDS:
            actual = _text(document.get(field))
            if not actual:
                add(f"identity_{field}", FAIL, f"{field} is missing or empty")
            elif actual != expected[field]:
                add(f"identity_{field}", FAIL, f"{field} does not match expected identity")
            else:
                add(f"identity_{field}", PASS, f"{field} matches expected identity")

        entries, shape_errors = _index_entries(document)
        if shape_errors:
            add("index_files_valid", FAIL, _summarise(shape_errors))
        else:
            add("index_files_valid", PASS, f"{len(entries)} well-formed file entry/entries")

        all_paths = [
            _text(item["path"])
            for item in document.get("files", [])
            if isinstance(item, dict) and isinstance(item.get("path"), str)
        ]
        duplicates = sorted({path for path in all_paths if all_paths.count(path) > 1})
        if duplicates:
            add("duplicate_paths", FAIL, _summarise(duplicates))
        else:
            add("duplicate_paths", PASS, "no duplicate paths in index")

        unsafe = sorted({path for path in all_paths if not _valid_relative(path)})
        if unsafe:
            add("path_traversal", FAIL, _summarise(unsafe))
        else:
            add("path_traversal", PASS, "all indexed paths are build-relative POSIX paths")

        missing: list[str] = []
        non_regular: list[str] = []
        symlinks: list[str] = []
        escapes: list[str] = []
        hash_mismatches: list[str] = []
        size_mismatches: list[str] = []
        for entry in entries:
            relative = entry["path"]
            candidate = build_dir / relative
            if candidate.is_symlink() or _has_symlink_component(candidate, build_dir):
                symlinks.append(relative)
                continue
            try:
                resolved = candidate.resolve(strict=False)
            except OSError:
                escapes.append(relative)
                continue
            if not resolved.is_relative_to(build_dir):
                escapes.append(relative)
                continue
            if not candidate.exists():
                missing.append(relative)
                continue
            if not _is_regular(candidate):
                non_regular.append(relative)
                continue
            try:
                digest = _sha256_file(candidate)
                size = candidate.stat(follow_symlinks=False).st_size
            except OSError:
                non_regular.append(relative)
                continue
            if digest.lower() != _text(entry["sha256"]).lower():
                hash_mismatches.append(relative)
            if size != entry["size"]:
                size_mismatches.append(relative)

        for name, problems, ok_detail in (
            ("files_present", missing, "every indexed file exists"),
            ("files_regular", non_regular, "every indexed file is a regular file"),
            ("files_symlink_free", symlinks, "no indexed path is a symlink"),
            ("files_inside_build", escapes, "every indexed path stays under build/"),
            ("files_sha256", hash_mismatches, "every indexed SHA256 matches the file"),
            ("files_size", size_mismatches, "every indexed size matches the file"),
        ):
            status = FAIL if problems else PASS
            detail = _summarise(sorted(problems)) if problems else ok_detail
            add(name, status, detail)

        exempt: set[str] = set()
        for candidate in (index_path, output):
            if candidate is None:
                continue
            relative = _relative_key(candidate, build_dir)
            if relative is not None:
                exempt.add(relative)
        unexpected = _unexpected_files(build_dir, set(all_paths), exempt)
        if unexpected:
            add("unexpected_files", FAIL, _summarise(unexpected))
        else:
            add("unexpected_files", PASS, "no unindexed regular files under build/")

        _check_expected_iso(root_resolved, build_dir, entries, identity, expected_iso, add)

    required = [record.name for record in checks]
    overall = evaluate(checks, required)
    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "layout": LAYOUT,
        "generated_at_utc": _utc_now(),
        "index": _relative_key(index_path, root_resolved) or str(index_path),
        "checks": [asdict(record) for record in checks],
        "blocked": [record.name for record in checks if record.status == FAIL],
        "unverified": [record.name for record in checks if record.status == NOT_VERIFIED],
        "overall": overall,
    }
    report.update(identity.as_dict())
    report["report_sha256"] = canonical_hash(report)
    return report


def _identity_from_args(args: argparse.Namespace) -> Identity:
    return Identity(
        artifact_name=args.artifact_name,
        commit=args.commit,
        version=args.version,
        architecture=args.architecture,
        run_id=args.run_id,
        run_attempt=args.run_attempt,
        workflow=args.workflow,
        build_id=args.build_id,
    )


def _add_identity_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--artifact-name", required=True, metavar="NAME")
    parser.add_argument("--commit", required=True, metavar="SHA")
    parser.add_argument("--version", required=True, metavar="V")
    parser.add_argument("--architecture", required=True, metavar="ARCH")
    parser.add_argument("--run-id", required=True, metavar="ID")
    parser.add_argument("--run-attempt", required=True, metavar="N")
    parser.add_argument("--workflow", required=True, metavar="W")
    parser.add_argument("--build-id", required=True, metavar="ID")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    create_parser = commands.add_parser("create", help="create build/relative artifact index")
    create_parser.add_argument("--root", type=Path, required=True, metavar="PATH")
    _add_identity_arguments(create_parser)
    create_parser.add_argument(
        "--path",
        action="append",
        required=True,
        metavar="GLOB",
        help="glob under build/ (repeatable)",
    )
    create_parser.add_argument("--output", type=Path, required=True, metavar="PATH")

    verify_parser = commands.add_parser("verify", help="verify a downloaded artifact index")
    verify_parser.add_argument("--root", type=Path, required=True, metavar="PATH")
    verify_parser.add_argument("--index", type=Path, required=True, metavar="PATH")
    _add_identity_arguments(verify_parser)
    verify_parser.add_argument("--expected-iso", type=Path, default=None, metavar="PATH")
    verify_parser.add_argument("--output", type=Path, default=None, metavar="PATH")

    args = parser.parse_args(argv)
    identity = _identity_from_args(args)

    if args.command == "create":
        try:
            document = create_index(args.root, identity, args.path, args.output)
        except (ManifestError, OSError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        print(f"Wrote {args.output} ({len(document['files'])} indexed files)")
        return 0

    report = verify_index(
        args.root,
        args.index,
        identity,
        expected_iso=args.expected_iso,
        output=args.output,
    )
    rendered = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    print(rendered)
    if args.output is not None:
        try:
            _write_json(args.output, report)
        except OSError as exc:
            print(f"ERROR: report write failed: {type(exc).__name__}", file=sys.stderr)
            return 1
    return 0 if report["overall"] == PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
