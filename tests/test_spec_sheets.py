from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPECS_DIR = ROOT / "docs" / "specs"
SYNC_SCRIPT = ROOT / "tools" / "sync_github_projects.ps1"
PUSH_SYNC_SCRIPT = ROOT / "tools" / "push_and_sync_github.ps1"

ALLOWED_STATUSES = {"Todo", "In Progress", "Done", "Deferred"}
REQUIRED_META = ("id", "title", "repo", "milestone", "status", "labels")
REQUIRED_HEADINGS = (
    "## Problem",
    "## Scope & Target Functions",
    "## Design & Contracts",
    "## Acceptance Criteria",
    "## Negative & Edge-Case Checks",
    "## Validation",
)


def _find_ps_shell() -> str:
    shell = shutil.which("pwsh") or shutil.which("powershell")
    assert shell, "Neither pwsh nor powershell found on PATH"
    return shell


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    normalized = text.replace("\r\n", "\n")
    assert normalized.startswith("---\n"), "Missing opening YAML frontmatter"
    end_idx = normalized.find("\n---\n", 4)
    assert end_idx > 0, "Missing closing YAML frontmatter"
    meta: dict[str, str] = {}
    for line in normalized[4:end_idx].splitlines():
        line = line.strip()
        if not line:
            continue
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip()
    body = normalized[end_idx + 5 :].strip()
    return meta, body


def test_monolithic_roadmap_and_bundled_spec_retired() -> None:
    assert not (ROOT / "docs" / "ROADMAP-PROJECTS.md").exists(), (
        "Monolithic ROADMAP-PROJECTS.md must stay deleted; use atomic docs/specs/*.md"
    )
    assert not (SPECS_DIR / "2026-12-04-kjk-cherry-pick-spec-sheets.md").exists(), (
        "Bundled cherry-pick spec doc must stay deleted; split 1 feature/function per file"
    )
    readme = SPECS_DIR / "README.md"
    assert readme.exists()
    assert len(readme.read_text(encoding="utf-8").splitlines()) <= 60


def test_atomic_spec_sheets_valid_and_unbundled() -> None:
    files = sorted(p for p in SPECS_DIR.glob("*.md") if p.name != "README.md")
    assert len(files) >= 35
    seen_ids: set[str] = set()
    bundled_re = re.compile(r"(?m)^###\s+`?(?:KJK|RC10|V070|V080|OPS)-")
    for path in files:
        text = path.read_text(encoding="utf-8")
        meta, body = _parse_frontmatter(text)
        for key in REQUIRED_META:
            assert meta.get(key), f"{path.name}: missing {key}"
        spec_id = meta["id"]
        assert spec_id not in seen_ids, f"Duplicate spec id: {spec_id}"
        seen_ids.add(spec_id)
        assert meta["status"] in ALLOWED_STATUSES, f"{path.name}: invalid status {meta['status']}"
        for heading in REQUIRED_HEADINGS:
            assert re.search(rf"(?m)^{re.escape(heading)}\s*$", body), (
                f"{path.name}: missing required heading {heading}"
            )
        assert not bundled_re.search(body), f"{path.name}: looks bundled with sub-spec headers"


def test_sync_github_projects_dry_run_discovers_all_specs() -> None:
    shell = _find_ps_shell()
    expected_files = [p for p in SPECS_DIR.glob("*.md") if p.name != "README.md"]
    res = subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SYNC_SCRIPT), "-DryRun"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0, res.stderr + res.stdout
    for expected_id in ("RC10-1", "OPS-1", "V070-6", "V080-3", "KJK-T1-1", "KJK-T2-1A", "KJK-T2-5", "MMO-BUG-1", "MMO-BUG-4"):
        assert f"[{expected_id}]" in res.stdout
    m = re.search(r"Validated (\d+) atomic spec sheets", res.stdout)
    assert m and int(m.group(1)) == len(expected_files) and len(expected_files) >= 41


def test_push_and_sync_wrapper_dry_run() -> None:
    shell = _find_ps_shell()
    expected_files = [p for p in SPECS_DIR.glob("*.md") if p.name != "README.md"]
    res = subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PUSH_SYNC_SCRIPT), "-DryRun"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0, res.stderr + res.stdout
    assert "[DRY-RUN] Would push" in res.stdout
    assert f"Validated {len(expected_files)} atomic spec sheets" in res.stdout


def test_sync_github_projects_rejects_duplicate_ids_and_missing_sections(tmp_path: Path) -> None:
    shell = _find_ps_shell()

    dup_dir = tmp_path / "dup"
    dup_dir.mkdir()
    valid_spec = (SPECS_DIR / "kjk-t2-5-deterministic-peer-synced-weather.md").read_text(encoding="utf-8")
    (dup_dir / "a.md").write_text(valid_spec, encoding="utf-8")
    (dup_dir / "b.md").write_text(valid_spec, encoding="utf-8")
    dup_res = subprocess.run(
        [
            shell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(SYNC_SCRIPT),
            "-SpecsDir",
            str(dup_dir),
            "-DryRun",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert dup_res.returncode != 0
    assert "Duplicate spec ID" in (dup_res.stderr + dup_res.stdout)

    bad_dir = tmp_path / "bad_heading"
    bad_dir.mkdir()
    (bad_dir / "bad.md").write_text(valid_spec.replace("## Validation", "## Notes"), encoding="utf-8")
    bad_res = subprocess.run(
        [
            shell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(SYNC_SCRIPT),
            "-SpecsDir",
            str(bad_dir),
            "-DryRun",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert bad_res.returncode != 0
    assert "missing required section '## Validation'" in (bad_res.stderr + bad_res.stdout)
