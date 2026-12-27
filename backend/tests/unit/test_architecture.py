"""Rules that import-linter and Ruff cannot express."""

import ast
from pathlib import Path

DOMAIN = Path(__file__).parents[2] / "src" / "exchange" / "domain"


def test_domain_uses_neither_floats_nor_the_clock() -> None:
    found = []
    for path in DOMAIN.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            is_float = isinstance(node, ast.Constant) and isinstance(node.value, float)
            is_float |= isinstance(node, ast.Name) and node.id == "float"
            is_clock = isinstance(node, ast.Attribute) and node.attr in {"now", "utcnow", "today"}
            if is_float or is_clock:
                found.append(f"{path.name}:{getattr(node, 'lineno', '?')}")
    assert found == []
