"""M5 step 14 — bin/reconcile-skills.py.

A single Python file (stdlib-only) that an admin runs via Ansible / MDM
script-run. Reconciles a local skills dir against /api/skills/manifest.

Tests stand up a real http.server with canned responses + run the script
as a subprocess (the script SHOULD also be importable for unit tests of
its argparse boundary).

Antis (asserted here):
- Stdlib-only: no `requests` / `httpx` / `aiohttp` / `cfo_web.*` imports.
- Single file: lives at `bin/reconcile-skills.py`, not under `bin/reconcile/`.
"""

import ast
import hashlib
import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "bin" / "reconcile-skills.py"


def test_script_is_single_file_under_bin():
    """Anti: bin/reconcile/ package would block MDM script-run workflows."""
    assert SCRIPT_PATH.exists(), "bin/reconcile-skills.py must exist"
    pkg_dir = REPO_ROOT / "bin" / "reconcile"
    assert not pkg_dir.exists(), (
        "bin/reconcile/ package forbidden — MDM workflows ship a single file"
    )


def test_script_imports_are_stdlib_only():
    """Anti: requests / httpx / aiohttp / cfo_web etc. are not allowed."""
    text = SCRIPT_PATH.read_text()
    tree = ast.parse(text)
    forbidden = {
        "requests",
        "httpx",
        "aiohttp",
        "yaml",
        "boto3",
        "pydantic",
        "fastapi",
    }
    used: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for n in node.names:
                used.add(n.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                used.add(node.module.split(".")[0])
    bad = used & forbidden
    assert not bad, f"reconcile-skills.py imports forbidden module(s): {bad}"
    cfo_web_used = {n for n in used if n.startswith("cfo_web")}
    assert not cfo_web_used, (
        f"reconcile-skills.py must not import cfo_web.*: {cfo_web_used}"
    )


def test_script_runs_help_with_zero_exit():
    r = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--help"],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    assert "--api-url" in r.stdout
    assert "--token" in r.stdout
    assert "--account-uuid" in r.stdout
    assert "--enduser-id" in r.stdout
    assert "--skills-dir" in r.stdout
    assert "--dry-run" in r.stdout
    assert "--token-file" in r.stdout


# ----------------- end-to-end via canned http.server ------------------------


class _FakeManifestServer:
    def __init__(
        self,
        manifest_json: dict,
        content_map: dict[str, bytes],
        expect_bearer: str = "abc",
    ):
        self.manifest_json = manifest_json
        self.content_map = content_map
        self.expect_bearer = expect_bearer
        self.requests: list[tuple[str, str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a, **kw):
                return  # silence

            def _check_auth(self):
                auth = self.headers.get("Authorization", "")
                if auth != f"Bearer {outer.expect_bearer}":
                    self.send_response(401)
                    self.end_headers()
                    return False
                return True

            def do_GET(self):
                outer.requests.append((self.command, self.path))
                if not self._check_auth():
                    return
                if self.path.startswith("/api/skills/manifest"):
                    body = json.dumps(outer.manifest_json).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path.startswith("/api/skills/content/"):
                    key = self.path
                    body = outer.content_map.get(key)
                    if body is None:
                        self.send_response(404)
                        self.end_headers()
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

        self._handler = Handler
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int | None = None

    def __enter__(self):
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        assert self._server is not None
        self._server.shutdown()
        self._server.server_close()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _build_fixture():
    sec_md = b"# security-review SKILL.md\n"
    pr_md = b"# pr-template SKILL.md\n"
    helper = b"#!/bin/sh\necho hi\n"
    manifest = {
        "generated_at": "2026-06-01T00:00:00Z",
        "grace_days": 7,
        "skills": [
            {
                "name": "security-review",
                "version": "1.0.0",
                "requirement": "mandatory",
                "deprecated": False,
                "files": [
                    {
                        "path": "SKILL.md",
                        "sha256": _sha256(sec_md),
                        "size_bytes": len(sec_md),
                        "url": "/api/skills/content/security-review/1.0.0/SKILL.md",
                    },
                    {
                        "path": "helper.sh",
                        "sha256": _sha256(helper),
                        "size_bytes": len(helper),
                        "url": "/api/skills/content/security-review/1.0.0/helper.sh",
                    },
                ],
            },
            {
                "name": "pr-template",
                "version": "1.0.0",
                "requirement": "mandatory",
                "deprecated": False,
                "files": [
                    {
                        "path": "SKILL.md",
                        "sha256": _sha256(pr_md),
                        "size_bytes": len(pr_md),
                        "url": "/api/skills/content/pr-template/1.0.0/SKILL.md",
                    },
                ],
            },
        ],
    }
    content = {
        "/api/skills/content/security-review/1.0.0/SKILL.md": sec_md,
        "/api/skills/content/security-review/1.0.0/helper.sh": helper,
        "/api/skills/content/pr-template/1.0.0/SKILL.md": pr_md,
    }
    return manifest, content


def _run_script(*args) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        capture_output=True,
        text=True,
    )


def test_reconcile_adds_missing_skills(tmp_path):
    manifest, content = _build_fixture()
    with _FakeManifestServer(manifest, content) as srv:
        r = _run_script(
            "--api-url",
            f"http://127.0.0.1:{srv.port}",
            "--token",
            "abc",
            "--account-uuid",
            "acc_xyz",
            "--skills-dir",
            str(tmp_path),
        )
        assert r.returncode == 0, r.stderr
        assert (tmp_path / "security-review" / "SKILL.md").exists()
        assert (tmp_path / "security-review" / "helper.sh").exists()
        assert (tmp_path / "pr-template" / "SKILL.md").exists()
        state = json.loads((tmp_path / ".cfo-reconcile.json").read_text())
        assert "security-review" in state["owned"]
        assert "pr-template" in state["owned"]


def test_reconcile_idempotent_second_run_is_noop(tmp_path):
    manifest, content = _build_fixture()
    with _FakeManifestServer(manifest, content) as srv:
        _run_script(
            "--api-url",
            f"http://127.0.0.1:{srv.port}",
            "--token",
            "abc",
            "--account-uuid",
            "acc_xyz",
            "--skills-dir",
            str(tmp_path),
        )
        # Snapshot.
        mtime_before = (tmp_path / "security-review" / "SKILL.md").stat().st_mtime
        time.sleep(0.05)
        r = _run_script(
            "--api-url",
            f"http://127.0.0.1:{srv.port}",
            "--token",
            "abc",
            "--account-uuid",
            "acc_xyz",
            "--skills-dir",
            str(tmp_path),
        )
        assert r.returncode == 0
        mtime_after = (tmp_path / "security-review" / "SKILL.md").stat().st_mtime
        # Same SHA → script must not re-write the file.
        assert mtime_before == mtime_after


def test_reconcile_removes_owned_skill_dropped_from_manifest(tmp_path):
    manifest, content = _build_fixture()
    # First run with full manifest.
    with _FakeManifestServer(manifest, content) as srv:
        _run_script(
            "--api-url",
            f"http://127.0.0.1:{srv.port}",
            "--token",
            "abc",
            "--account-uuid",
            "acc_xyz",
            "--skills-dir",
            str(tmp_path),
        )
    assert (tmp_path / "pr-template").is_dir()

    # Second manifest drops pr-template (simulating past-grace deprecation).
    manifest2 = {
        "generated_at": "2026-06-08T00:00:00Z",
        "grace_days": 7,
        "skills": [manifest["skills"][0]],  # only security-review
    }
    with _FakeManifestServer(manifest2, content) as srv:
        r = _run_script(
            "--api-url",
            f"http://127.0.0.1:{srv.port}",
            "--token",
            "abc",
            "--account-uuid",
            "acc_xyz",
            "--skills-dir",
            str(tmp_path),
        )
        assert r.returncode == 0
    assert not (tmp_path / "pr-template").exists(), (
        "owned skill dropped from manifest must be removed"
    )
    # Still-owned skill kept.
    assert (tmp_path / "security-review").is_dir()


def test_reconcile_preserves_unowned_user_skills(tmp_path):
    """Anti: never rmtree a directory the script didn't create."""
    manifest, content = _build_fixture()
    # Pre-existing user skill (NOT owned by us).
    user_skill = tmp_path / "my-personal-skill"
    user_skill.mkdir()
    (user_skill / "SKILL.md").write_text("# personal\n")

    with _FakeManifestServer(manifest, content) as srv:
        r = _run_script(
            "--api-url",
            f"http://127.0.0.1:{srv.port}",
            "--token",
            "abc",
            "--account-uuid",
            "acc_xyz",
            "--skills-dir",
            str(tmp_path),
        )
        assert r.returncode == 0
    # Personal skill is untouched.
    assert user_skill.is_dir()
    assert (user_skill / "SKILL.md").read_text() == "# personal\n"


def test_reconcile_dry_run_writes_nothing(tmp_path):
    manifest, content = _build_fixture()
    with _FakeManifestServer(manifest, content) as srv:
        r = _run_script(
            "--api-url",
            f"http://127.0.0.1:{srv.port}",
            "--token",
            "abc",
            "--account-uuid",
            "acc_xyz",
            "--skills-dir",
            str(tmp_path),
            "--dry-run",
        )
        assert r.returncode == 0
    assert not (tmp_path / "security-review").exists()


def test_reconcile_bad_token_exits_nonzero(tmp_path):
    manifest, content = _build_fixture()
    with _FakeManifestServer(manifest, content, expect_bearer="correct") as srv:
        r = _run_script(
            "--api-url",
            f"http://127.0.0.1:{srv.port}",
            "--token",
            "WRONG",
            "--account-uuid",
            "acc_xyz",
            "--skills-dir",
            str(tmp_path),
        )
        assert r.returncode != 0


def test_token_file_argument(tmp_path):
    """--token-file path replaces --token (anti: avoid token in `ps aux`)."""
    manifest, content = _build_fixture()
    tok_path = tmp_path / "token.txt"
    tok_path.write_text("abc\n")
    with _FakeManifestServer(manifest, content) as srv:
        r = _run_script(
            "--api-url",
            f"http://127.0.0.1:{srv.port}",
            "--token-file",
            str(tok_path),
            "--account-uuid",
            "acc_xyz",
            "--skills-dir",
            str(tmp_path / "skills"),
        )
        assert r.returncode == 0, r.stderr
    assert (tmp_path / "skills" / "security-review" / "SKILL.md").exists()


def test_reconcile_handles_drift(tmp_path):
    """A file whose SHA-256 differs from the manifest is re-downloaded."""
    manifest, content = _build_fixture()
    with _FakeManifestServer(manifest, content) as srv:
        _run_script(
            "--api-url",
            f"http://127.0.0.1:{srv.port}",
            "--token",
            "abc",
            "--account-uuid",
            "acc_xyz",
            "--skills-dir",
            str(tmp_path),
        )
        # Tamper with one file.
        skill_md = tmp_path / "security-review" / "SKILL.md"
        skill_md.write_text("TAMPERED")
        # Re-run.
        r = _run_script(
            "--api-url",
            f"http://127.0.0.1:{srv.port}",
            "--token",
            "abc",
            "--account-uuid",
            "acc_xyz",
            "--skills-dir",
            str(tmp_path),
        )
        assert r.returncode == 0
    assert skill_md.read_text() != "TAMPERED"
