from __future__ import annotations

import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

from app.models import Base

REPO_ROOT = Path(__file__).resolve().parent.parent
MARKDOWN_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")


def _iter_repo_markdown_files() -> list[Path]:
    proc = subprocess.run(
        [
            "git",
            "-c",
            "core.quotepath=false",
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
            "--",
            "*.md",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    paths = []
    for rel in sorted({line.strip() for line in proc.stdout.splitlines() if line.strip()}):
        candidate = REPO_ROOT / rel
        if candidate.is_file():
            paths.append(candidate)
    return paths


def _strip_code_blocks_and_inline_code(markdown_text: str) -> str:
    cleaned_lines: list[str] = []
    in_fence = False
    fence_marker = ""
    for line in markdown_text.splitlines():
        stripped = line.lstrip()
        if not in_fence and (stripped.startswith("```") or stripped.startswith("~~~")):
            in_fence = True
            fence_marker = stripped[:3]
            continue
        if in_fence:
            if stripped.startswith(fence_marker):
                in_fence = False
                fence_marker = ""
            continue
        cleaned_lines.append(INLINE_CODE_RE.sub("", line))
    return "\n".join(cleaned_lines)


def _normalize_link_target(raw_target: str) -> str:
    target = raw_target.strip()
    if target.startswith("<") and target.endswith(">"):
        target = target[1:-1].strip()
    if " " in target and not target.startswith(("http://", "https://")):
        target = target.split()[0]
    return target


def test_all_repo_markdown_relative_links_exist() -> None:
    markdown_files = _iter_repo_markdown_files()
    assert markdown_files, "Expected tracked markdown files in repository"

    broken_links: list[str] = []
    for md_path in markdown_files:
        text = _strip_code_blocks_and_inline_code(md_path.read_text(encoding="utf-8"))
        for match in MARKDOWN_LINK_RE.finditer(text):
            target = _normalize_link_target(match.group(1))
            if not target or target.startswith(("#", "http://", "https://", "mailto:", "tel:")):
                continue
            path_part = unquote(target.split("#", 1)[0].split("?", 1)[0])
            if not path_part:
                continue
            resolved = (md_path.parent / path_part).resolve()
            if not resolved.exists():
                rel_doc = md_path.relative_to(REPO_ROOT).as_posix()
                broken_links.append(f"{rel_doc} -> {target}")

    assert broken_links == [], f"Broken relative markdown links detected: {broken_links}"


def test_docs_index_covers_core_and_adr_documents() -> None:
    index_path = REPO_ROOT / "docs" / "index.md"
    assert index_path.is_file()
    index_text = index_path.read_text(encoding="utf-8")

    required_entries = (
        "dot-exclusive-automation-guide.md",
        "../plan2_redeem_service/frontend/tests/README.md",
        "adr/README.md",
        "adr/0001-three-module-isolated-databases.md",
        "adr/0002-plan1-archived-reference-only.md",
        "adr/0003-plan2-cloud-prod-and-copy-redlines.md",
    )
    for entry in required_entries:
        assert entry in index_text, f"docs/index.md missing entry: {entry}"


def test_architecture_readme_and_maintenance_match_live_counts() -> None:
    arch_text = (REPO_ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    maintenance_text = (REPO_ROOT / "docs" / "maintenance.md").read_text(encoding="utf-8")

    assert "docker-compose.yml" not in arch_text
    assert "compose.yaml" in arch_text
    assert (REPO_ROOT / "compose.yaml").is_file()

    live_root_table_count = len(Base.metadata.tables)
    arch_root_tables = re.search(r"app/models\.py`，共\s*(\d+)\s*张表", arch_text)
    assert arch_root_tables is not None
    assert int(arch_root_tables.group(1)) == live_root_table_count

    maint_root_tables = re.search(r"(\d+)\s*张 SQLAlchemy 表", maintenance_text)
    assert maint_root_tables is not None
    assert int(maint_root_tables.group(1)) == live_root_table_count

    live_migration_count = len(
        [
            item
            for item in (REPO_ROOT / "migrations" / "versions").glob("*.py")
            if item.name != "__init__.py"
        ]
    )
    readme_migrations = re.search(r"Alembic（(\d+)\s*份迁移）", readme_text)
    assert readme_migrations is not None
    assert int(readme_migrations.group(1)) == live_migration_count

    index_html = (REPO_ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
    live_view_count = len(set(re.findall(r'data-view="([^"]+)"', index_html)))
    for doc_name, doc_text in (
        ("README.md", readme_text),
        ("docs/architecture.md", arch_text),
        ("docs/maintenance.md", maintenance_text),
    ):
        view_match = re.search(r"(\d+)\s*个?视图", doc_text)
        assert view_match is not None, f"Missing view count in {doc_name}"
        assert int(view_match.group(1)) == live_view_count, f"View count drift in {doc_name}"


def test_repo_markdown_docs_have_no_hardcoded_local_windows_paths() -> None:
    for md_path in _iter_repo_markdown_files():
        rel_path = md_path.relative_to(REPO_ROOT).as_posix()
        content = md_path.read_text(encoding="utf-8")
        assert "D:\\Codex-Projects\\" not in content, f"Hardcoded local path in {rel_path}"
        assert "C:\\Users\\" not in content, f"Hardcoded user path in {rel_path}"


def test_repo_markdown_docs_unify_brand_spelling_to_xiadie() -> None:
    for md_path in _iter_repo_markdown_files():
        rel_path = md_path.relative_to(REPO_ROOT).as_posix()
        content = md_path.read_text(encoding="utf-8")
        assert "遐蝶" not in content, f"Deprecated brand spelling '遐蝶' in {rel_path}"
        assert "%e9%81%90" not in content.lower(), f"Deprecated brand media URL in {rel_path}"


def test_pre_commit_and_ci_security_guards_stay_aligned() -> None:
    pre_commit = (REPO_ROOT / ".githooks" / "pre-commit").read_text(encoding="utf-8")
    ci_yml = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    required_tokens = (
        "sqlite3-wal",
        "AGENT_MASTER_SECRET",
        "CHANNEL16688_API_SECRET",
        "AGISO_ACCESS_TOKEN",
        "DOT_IMAP_PASSWORD",
        "MULTISTORE_",
    )
    for token in required_tokens:
        assert token in pre_commit, f"pre-commit missing security guard token: {token}"
        assert token in ci_yml, f"ci.yml missing security guard token: {token}"

    for rel_path in (
        "plan2_redeem_service/AGENTS.md",
        "plan2_redeem_service/README.md",
        "docs/architecture.md",
    ):
        content = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
        assert "X-Agent-Key" not in content, f"Stale auth header X-Agent-Key in {rel_path}"

    for rel_path in (
        "plan2_redeem_service/AGENTS.md",
        ".agents/skills/sourcing-ops-check/SKILL.md",
    ):
        content = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
        assert "/api/v1/webhooks/dot/reply" not in content, f"Stale webhook path in {rel_path}"
