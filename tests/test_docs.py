"""Guard the documentation structure, links, and source docstrings."""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
SOURCE = ROOT / "src" / "piclab"
README = ROOT / "README.md"

REQUIRED_DOCS = (
    DOCS / "README.md",
    DOCS / "database" / "index.md",
    DOCS / "database" / "design.md",
    DOCS / "database" / "usage.md",
    DOCS / "database" / "configuration.md",
    DOCS / "database" / "test-plan.md",
    DOCS / "database" / "semantics" / "date-time.md",
    DOCS / "database" / "semantics" / "tags.md",
    DOCS / "organize" / "index.md",
    DOCS / "organize" / "specification.md",
    DOCS / "organize" / "test-plan.md",
    DOCS / "move" / "index.md",
    DOCS / "move" / "specification.md",
    DOCS / "move" / "test-plan.md",
)

PLAN_MARKERS = ("Implementation order", "LLD", "HLD")

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
FENCE_RE = re.compile(r"```.*?```", re.DOTALL)


def markdown_files() -> list[Path]:
    """Return all Markdown files that participate in the docs guard."""
    return sorted([*DOCS.rglob("*.md"), README])


def strip_code_fences(text: str) -> str:
    """Remove fenced code blocks so examples are not parsed as links."""
    return FENCE_RE.sub("", text)


def link_targets(path: Path) -> list[Path]:
    """Return resolved internal link targets found in a Markdown file."""
    text = strip_code_fences(path.read_text(encoding="utf-8"))
    targets: list[Path] = []
    for match in LINK_RE.finditer(text):
        target = match.group(1).strip().strip("<>")
        if not target or target.startswith("#"):
            continue
        if "://" in target or target.startswith("mailto:"):
            continue
        target = target.split("#", 1)[0]
        if not target:
            continue
        resolved = (
            ROOT / target.lstrip("/")
            if target.startswith("/")
            else (path.parent / target).resolve()
        )
        targets.append(resolved)
    return targets


def test_required_documents_exist() -> None:
    """The documentation index and database pages must exist."""
    missing = [path for path in REQUIRED_DOCS if not path.is_file()]
    assert not missing, f"Missing documentation files: {missing}"


def test_relative_links_resolve() -> None:
    """Every relative link in the docs and README must point at a real file."""
    broken: list[str] = []
    for path in markdown_files():
        for target in link_targets(path):
            if not target.exists():
                broken.append(f"{path.relative_to(ROOT)} -> {target}")
    assert not broken, "Broken documentation links:\n" + "\n".join(broken)


def test_all_docs_reachable_from_index() -> None:
    """Every document must be reachable from docs/README.md."""
    start = DOCS / "README.md"
    seen: set[Path] = set()
    pending = [start]
    while pending:
        path = pending.pop()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        for target in link_targets(path):
            if target.suffix == ".md" and target.is_relative_to(DOCS) and target not in seen:
                pending.append(target)

    all_docs = set(DOCS.rglob("*.md"))
    unreachable = sorted(path.relative_to(ROOT).as_posix() for path in all_docs - seen)
    assert not unreachable, f"Documents not reachable from docs/README.md: {unreachable}"


def test_every_source_module_is_referenced() -> None:
    """Each source module must be named somewhere in the documentation."""
    text = "\n".join(path.read_text(encoding="utf-8") for path in [*DOCS.rglob("*.md"), README])
    missing = [
        path.relative_to(ROOT).as_posix()
        for path in sorted(SOURCE.rglob("*.py"))
        if path.relative_to(ROOT).as_posix() not in text
    ]
    assert not missing, f"Source modules missing from the docs: {missing}"


def test_source_modules_and_public_symbols_have_docstrings() -> None:
    """Source modules, public classes, functions, and methods must be documented."""
    missing: list[str] = []
    for path in sorted(SOURCE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        relative = path.relative_to(ROOT).as_posix()
        if ast.get_docstring(tree) is None:
            missing.append(f"{relative}: module")

        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name.startswith("_"):
                    continue
                if ast.get_docstring(node) is None:
                    missing.append(f"{relative}:{node.lineno} {node.name}")
            if isinstance(node, ast.ClassDef):
                for child in node.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        if child.name.startswith("_"):
                            continue
                        if ast.get_docstring(child) is None:
                            missing.append(f"{relative}:{child.lineno} {node.name}.{child.name}")
    assert not missing, "Missing docstrings:\n" + "\n".join(missing)


def test_docs_do_not_contain_plan_markers() -> None:
    """Implementation-plan material must stay out of the docs tree."""
    offenders: list[str] = []
    for path in DOCS.rglob("*.md"):
        text = path.read_text(encoding="utf-8")
        for marker in PLAN_MARKERS:
            if marker in text:
                offenders.append(f"{path.relative_to(ROOT)} contains {marker!r}")
    assert not offenders, "\n".join(offenders)
