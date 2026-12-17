import ast
from pathlib import Path

FORBIDDEN_ROOTS = {
    "fastapi",
    "sqlalchemy",
    "pydantic",
    "pydantic_settings",
    "langchain",
    "langchain_core",
    "langchain_openai",
    "langgraph",
    "langfuse",
    "aiosqlite",
}


def _imported_modules(path: Path) -> list[str]:
    modules: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.append(node.module)
    return modules


def test_domain_depends_only_on_stdlib_and_itself():
    offenders: list[str] = []
    for path in sorted(Path("app/domain").glob("*.py")):
        for module in _imported_modules(path):
            root = module.split(".")[0]
            outside_domain = module.startswith("app.") and not module.startswith("app.domain")
            if root in FORBIDDEN_ROOTS or outside_domain or module == "app":
                offenders.append(f"{path}: {module}")
    assert offenders == []


def test_app_never_imports_evaluations():
    offenders = [
        f"{path}: {module}"
        for path in sorted(Path("app").rglob("*.py"))
        for module in _imported_modules(path)
        if module.split(".")[0] == "evaluations"
    ]
    assert offenders == []
