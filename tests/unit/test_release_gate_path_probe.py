"""Tests for the dual-path cloud Release Gate probe (LXOS-011 TASK-4)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import release_gate_path_probe as probe

TOOL = Path(__file__).resolve().parents[2] / "tools" / "release_gate_path_probe.py"
SECRET = "super-secret-value-that-must-never-appear"


def _evidence(tmp_path: Path, *, with_repro: bool = True) -> Path:
    root = tmp_path / "evidence"
    (root / "iso").mkdir(parents=True)
    (root / "release").mkdir(parents=True)
    (root / "iso" / "lxos-0.2.0-dev-amd64.iso").write_bytes(b"ISO")
    index = {
        "schema_version": 1,
        "files": [{"path": "iso/lxos-0.2.0-dev-amd64.iso", "sha256": "a" * 64, "size": 3}],
    }
    (root / "release" / "artifact-index.json").write_text(json.dumps(index), encoding="utf-8")
    if with_repro:
        (root / "release" / "reproducibility.json").write_text(
            json.dumps({"verdict": "FUNCTIONALLY_REPRODUCIBLE"}), encoding="utf-8"
        )
    return root


def _stub(tmp_path: Path, *, a_rc: int = 1, b_rc: int = 0, leak: bool = False) -> Path:
    script = tmp_path / "fake_gate.py"
    tail = f"print({SECRET!r}, file=sys.stderr)\n" if leak else ""
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import json,sys\n"
        "args=sys.argv[1:]\n"
        f"A_RC={a_rc}\nB_RC={b_rc}\n"
        "out=args[args.index('--output')+1]\n"
        "if 'path-a' in out:\n"
        "    doc={'overall':'RELEASE_BLOCKED'}\n    rc=A_RC\n"
        "else:\n"
        "    doc={'overall':'RELEASE_READY'}\n    rc=B_RC\n"
        "doc['report_sha256']='0'*64\n"
        "open(out,'w').write(json.dumps(doc))\n" + tail + "sys.exit(rc)\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script


def test_both_paths_succeed(tmp_path: Path) -> None:
    document = probe.run_probe(
        _evidence(tmp_path), python=_stub(tmp_path), commit="a" * 40, workflow="ISO Build"
    )
    assert document["overall"] == probe.PASS
    assert document["path_a"]["exit_code"] != 0
    assert document["path_b"]["exit_code"] == 0


def test_path_a_must_block(tmp_path: Path) -> None:
    document = probe.run_probe(
        _evidence(tmp_path),
        python=_stub(tmp_path, a_rc=0),
        commit="a" * 40,
        workflow="ISO Build",
    )
    assert document["overall"] == probe.FAIL
    assert "path_a_blocked" in [c["name"] for c in document["checks"] if c["status"] == probe.FAIL]


def test_path_b_must_release(tmp_path: Path) -> None:
    document = probe.run_probe(
        _evidence(tmp_path),
        python=_stub(tmp_path, b_rc=1),
        commit="a" * 40,
        workflow="ISO Build",
    )
    assert document["overall"] == probe.FAIL


def test_missing_reproducibility_is_not_verified(tmp_path: Path) -> None:
    document = probe.run_probe(
        _evidence(tmp_path, with_repro=False),
        python=_stub(tmp_path),
        commit="a" * 40,
        workflow="ISO Build",
    )
    assert document["overall"] == probe.NOT_VERIFIED


def test_stderr_secret_is_never_copied_into_report(tmp_path: Path) -> None:
    document = probe.run_probe(
        _evidence(tmp_path),
        python=_stub(tmp_path, leak=True),
        commit="a" * 40,
        workflow="ISO Build",
    )
    assert SECRET not in json.dumps(document)


def test_report_hash_is_canonical(tmp_path: Path) -> None:
    document = probe.run_probe(
        _evidence(tmp_path), python=_stub(tmp_path), commit="a" * 40, workflow="ISO Build"
    )
    clone = dict(document)
    declared = str(clone.pop("report_sha256"))
    assert (
        hashlib.sha256(
            json.dumps(clone, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
        ).hexdigest()
        == declared
    )


def test_cli_exit_codes(tmp_path: Path) -> None:
    root = _evidence(tmp_path)
    output = tmp_path / "probe.json"
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--evidence-root",
            str(root),
            "--commit",
            "a" * 40,
            "--workflow",
            "ISO Build",
            "--python",
            str(_stub(tmp_path)),
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text())["overall"] == probe.PASS
