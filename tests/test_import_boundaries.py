"""Code that runs where no desktop adapter can load (the Linux sandbox, a server, OSWorld's VM host).

Read from the source rather than by importing: every module the browser package reaches must
stay clear of the platform adapter, or `clicker-bench` needs macOS-only packages to start. The
same holds for the readers of OSWorld's accessibility tree and of its results, which run beside
OSWorld on Linux.
"""

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parent.parent / "typesafe_computer_use"
PLATFORM = {"platform_adapter", "macos", "windows", "perception"}


def module_level(tree: ast.AST):
    """Every node that runs on import. An import inside a function runs only when it is called,
    as the OCR comparison in `clicker-bench perception` does."""
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        yield node
        yield from module_level(node)


def imports_of(path: Path) -> set[str]:
    """The package modules a file imports when it loads, as dotted names relative to the package."""
    here = path.relative_to(PACKAGE).with_suffix("").parts[:-1]
    found = set()
    for node in module_level(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.level:
            base = list(here[: len(here) - (node.level - 1)]) if node.level > 1 else list(here)
            if node.module:
                base += node.module.split(".")
                found.add(".".join(base))
            else:
                found.update(".".join([*base, alias.name]) for alias in node.names)
    return found


def module_file(name: str) -> Path | None:
    for candidate in (PACKAGE / Path(*name.split("."))).with_suffix(".py"), PACKAGE / Path(*name.split(".")) / "__init__.py":
        if candidate.exists():
            return candidate
    return None


@pytest.mark.parametrize("start", ["browser", "osworld.a11y", "osworld.results"])
def test_never_reaches_the_desktop_adapter(start):
    seen, todo = set(), [start]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        path = module_file(name)
        if path is None:
            continue
        if path.name == "__init__.py":
            todo.extend(f"{name}.{p.stem}" for p in path.parent.glob("*.py") if p.stem != "__init__")
        todo.extend(imports_of(path))
    assert not {name.split(".")[-1] for name in seen} & PLATFORM, sorted(seen)


def test_no_module_depends_on_a_decision_vendors_sdk():
    """No module imports `typesafe_sdk`: every decision model is reached through the `decider.py` protocol."""
    offenders = [
        str(path.relative_to(PACKAGE))
        for path in PACKAGE.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.Import | ast.ImportFrom)
        and any(
            name.split(".")[0] == "typesafe_sdk"
            for name in ([node.module or ""] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names])
        )
    ]
    assert offenders == []


def third_party_at_import(path: Path) -> set[str]:
    """The top-level packages a file imports when it loads, outside `if TYPE_CHECKING:`."""

    def walk(node: ast.AST):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            if isinstance(child, ast.If) and getattr(child.test, "id", None) == "TYPE_CHECKING":
                continue
            yield child
            yield from walk(child)

    found = set()
    for node in walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            found.add(node.module.split(".")[0])
    return found


@pytest.mark.parametrize("extra", ["anthropic", "openai", "rapidocr"])
def test_the_core_imports_no_extra_on_load(extra):
    """The writer SDKs and RapidOCR are extras: a module may load them only when called, so the
    package imports with none of them installed. ocr_rapid is the RapidOCR backend itself, loaded
    only when that backend is chosen."""
    loaders = sorted(
        str(path.relative_to(PACKAGE))
        for path in PACKAGE.rglob("*.py")
        if extra in third_party_at_import(path) and path.name != "ocr_rapid.py"
    )
    assert not loaders
