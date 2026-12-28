"""Architecture rules, enforced by a test so they can't quietly rot.

Dependencies point inwards:   web -> agent -> (guardrails, adapters) -> domain
`domain` is pure Python (standard library only). `config` and `observability` are shared and import no layer.
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "companion"
ALLOWED = {
    "domain": set(),
    "guardrails": {"domain"},
    "adapters": {"domain"},
    "agent": {"domain", "guardrails", "adapters"},
    "web": {"domain", "guardrails", "adapters", "agent"},
}
SHARED = {"config", "observability"}


def layer_of(path: Path) -> str:
    relative = path.relative_to(ROOT)
    return relative.parts[0] if len(relative.parts) > 1 else relative.stem        # web.py -> "web"


def imports(path: Path):
    """Yield (internal_layer_or_None, top_level_third_party_or_None) for each import in a file."""
    package = ["companion", *path.relative_to(ROOT).parts[:-1]]
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield None, alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                yield None, (node.module or "").split(".")[0]
                continue
            base = package[: len(package) - (node.level - 1)]
            target = base + (node.module.split(".") if node.module else [])
            if len(target) > 1:
                yield target[1], None
            else:                                           # "from .. import name"
                for alias in node.names:
                    yield alias.name.split(".")[0], None


def python_files():
    return [p for p in ROOT.rglob("*.py") if p.name != "__init__.py"]


def test_layers_only_depend_inwards():
    problems = []
    for path in python_files():
        layer = layer_of(path)
        for internal, _ in imports(path):
            if internal and internal != layer and internal not in SHARED and internal not in ALLOWED.get(layer, set()):
                problems.append(f"{path.relative_to(ROOT)} ({layer}) must not import companion.{internal}")
    assert not problems, "\n".join(problems)


def test_shared_modules_import_no_layer():
    for path in python_files():
        if layer_of(path) in SHARED:
            assert not [i for i, _ in imports(path) if i and i not in SHARED], path.name


def test_domain_uses_only_the_standard_library():
    outside = [(p.name, mod) for p in (ROOT / "domain").glob("*.py")
               for _, mod in imports(p) if mod and mod not in sys.stdlib_module_names]
    assert not outside, outside


def test_only_the_adk_plugin_in_guardrails_knows_about_adk():
    for path in (ROOT / "guardrails").glob("*.py"):
        third_party = {mod for _, mod in imports(path) if mod}
        assert "google" not in third_party or path.name == "plugin.py", path.name


def test_no_layer_imports_the_web_module():
    for path in python_files():
        if layer_of(path) != "web":
            assert "web" not in {i for i, _ in imports(path)}, path.name
