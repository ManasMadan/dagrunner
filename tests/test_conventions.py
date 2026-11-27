"""The layout and layering rules of spec section 20, checked over core/, modules/ and apps/.

Each check is a function of a root folder that returns the violations it finds, so it runs on
this repo and also on small trees in `tmp_path`: a bad tree shows the check can fail, and a
good tree shaped like the modules to come shows it does not fail on what the rules allow.
"""

import ast
import builtins
import importlib
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHECKED = ("core", "modules", "apps")
ROLE_FOLDERS = frozenset(
    {
        "dto",
        "enums",
        "machines",
        "models",
        "repositories",
        "services",
        "routers",
        "schemas",
        "protocols",
        "errors",
        "constants",
        "tests",
    }
)
ONE_CLASS_FOLDERS = frozenset({"dto", "services", "repositories", "models", "errors", "schemas"})
# The one root of every error in the repo.
ROOT_ERROR = (PurePosixPath("core/errors/base_error.py"), "BaseError")
# Files in dto/ that are not a frozen, slotted dataclass, and why each is allowed.
DTO_EXEMPT = {
    PurePosixPath("modules/runs/dto/run_update_dto.py"): (
        "RunUpdate is a TypedDict with total=False: a partial update must tell a key left out "
        "from a key set to None, which a dataclass field cannot"
    ),
    PurePosixPath("modules/runs/dto/segment_outcome_dto.py"): (
        "type aliases naming the unions of the outcome DTOs, which are dataclasses themselves"
    ),
    PurePosixPath("modules/graph/dto/approval_decision_dto.py"): (
        "ApprovalDecision is a TypedDict: it is the response schema LangGraph checks a resume "
        "value against, and managers read it as the dict a decision arrives as"
    ),
}
# File names that may repeat: package files, entry points and each errors folder's base.
SHARED_NAMES = frozenset({"__init__.py", "main.py", "base_error.py"})
HEAVY = ("sqlalchemy", "fastapi", "pika", "langchain_core", "langgraph")
LANGCHAIN = frozenset({"langchain", "langchain_core", "langgraph"})
BANNED = frozenset({"sqlalchemy", "pika", "fastapi", "pydantic_settings"} | LANGCHAIN)
# Which banned libraries each place may import. A file may import the union of every entry
# whose pattern it matches; nothing else in core/, modules/ or apps/ may import any of them.
ALLOWED: tuple[tuple[str, frozenset[str]], ...] = (
    ("core/database/**", frozenset({"sqlalchemy"})),
    ("core/broker/**", frozenset({"pika"})),
    ("core/config/**", frozenset({"pydantic_settings"})),
    ("modules/*/models/**", frozenset({"sqlalchemy"})),
    ("modules/*/repositories/**", frozenset({"sqlalchemy"})),
    ("modules/*/routers/**", frozenset({"fastapi"})),
    ("modules/*/schemas/**", frozenset({"fastapi"})),
    ("modules/graph/**", LANGCHAIN),
    ("modules/llm/**", LANGCHAIN),
    ("modules/workers/services/segment_runner.py", LANGCHAIN),
    ("modules/workers/services/segment_report_file.py", LANGCHAIN),
    ("apps/**", BANNED),
)
# The module order: a module imports only modules of a lower rank.
RANK = {
    "retry": 1,
    "workflows": 2,
    "runs": 3,
    "dispatch": 4,
    "schedules": 4,
    "graph": 4,
    "telemetry": 4,
    "workers": 5,
    "llm": 5,
}


def builtin_exceptions() -> frozenset[str]:
    """The names of the exception classes Python defines without an import."""
    found: set[str] = set()
    for name in dir(builtins):
        if is_exception_class(getattr(builtins, name, None)):
            found.add(name)
    return frozenset(found)


def is_exception_class(value: object) -> bool:
    """Whether a value is an exception class."""
    return isinstance(value, type) and issubclass(value, BaseException)


BUILTIN_EXCEPTIONS = builtin_exceptions()


@dataclass(frozen=True, slots=True)
class Source:
    """One Python file under a checked folder, parsed."""

    rel: PurePosixPath
    tree: ast.Module

    @property
    def folders(self) -> tuple[str, ...]:
        """The folders the file sits in, from the root down."""
        return self.rel.parts[:-1]

    def module_name(self) -> str:
        """The dotted name the file is imported by."""
        parts = self.rel.with_suffix("").parts
        return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def skipped(path: Path, root: Path) -> bool:
    """Tests, caches and hidden files are not part of the code the rules describe."""
    return any(
        part in {"tests", "__pycache__"} or part.startswith(".")
        for part in path.relative_to(root).parts
    )


def sources(root: Path) -> list[Source]:
    """Every non-test Python file under core/, modules/ and apps/."""
    return [
        Source(PurePosixPath(path.relative_to(root).as_posix()), ast.parse(path.read_text()))
        for folder in CHECKED
        for path in sorted((root / folder).rglob("*.py"))
        if not skipped(path, root)
    ]


def import_module(source: Source, node: ast.ImportFrom) -> str:
    """The absolute module a `from ... import` reads from, a relative one resolved."""
    package = source.module_name().split(".")
    if source.rel.name != "__init__.py":
        package = package[:-1]
    base = package[: len(package) - node.level + 1] if node.level else []
    return ".".join([*base, *([node.module] if node.module else [])])


def imported_names(source: Source) -> list[str]:
    """The dotted names a file imports, with relative imports resolved to absolute ones."""
    names: list[str] = []
    for node in ast.walk(source.tree):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = import_module(source, node)
            names += [f"{module}.{alias.name}" for alias in node.names]
    return names


def module_folders(root: Path) -> list[Path]:
    """The feature module folders under modules/."""
    folder = root / "modules"
    return sorted(p for p in folder.iterdir() if p.is_dir() and not skipped(p, root))


def check_role_folders(root: Path) -> list[str]:
    """A module holds only role folders, `__init__.py`, `<module>_module.py` and `README.md`."""
    found: list[str] = []
    for module in module_folders(root):
        beside = {"__init__.py", f"{module.name}_module.py", "README.md"}
        for child in sorted(module.iterdir()):
            if child.name == "__pycache__" or child.name.startswith("."):
                continue
            if child.is_dir() and child.name not in ROLE_FOLDERS:
                found.append(f"modules/{module.name}/{child.name}/ is not a role folder")
            elif child.is_file() and child.name not in beside:
                found.append(f"modules/{module.name}/{child.name} does not belong beside them")
    return found


def check_module_level_classes(root: Path) -> list[str]:
    """Every class sits at module level, so the checks that read a file's top level see it.

    A class nested in another class, a function or an `if` block would slip past the one-class
    rule, the error rules and the DTO rule, and none of the code needs one.
    """
    found: list[str] = []
    for source in sources(root):
        top = {id(node) for node in source.tree.body}
        found += [
            f"{source.rel}:{node.lineno}: {node.name} is not at module level"
            for node in ast.walk(source.tree)
            if isinstance(node, ast.ClassDef) and id(node) not in top
        ]
    return found


def check_one_public_class(root: Path) -> list[str]:
    """A file under dto/, services/, repositories/, models/, errors/ or schemas/ has one class."""
    found: list[str] = []
    for source in sources(root):
        if not ONE_CLASS_FOLDERS & set(source.folders):
            continue
        public = [
            node.name
            for node in source.tree.body
            if isinstance(node, ast.ClassDef) and not node.name.startswith("_")
        ]
        if len(public) > 1:
            found.append(f"{source.rel} holds {len(public)} public classes: {', '.join(public)}")
    return found


def is_frozen_slotted_dataclass(node: ast.ClassDef) -> bool:
    """Whether a class is decorated `@dataclass(frozen=True, slots=True)`."""
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Call) and base_name(decorator.func) == "dataclass":
            flags = {
                keyword.arg
                for keyword in decorator.keywords
                if isinstance(keyword.value, ast.Constant) and keyword.value.value is True
            }
            if {"frozen", "slots"} <= flags:
                return True
    return False


def check_dtos(root: Path) -> list[str]:
    """Each file in dto/ holds a DTO, and each public class there is a frozen, slotted dataclass.

    The files in DTO_EXEMPT are left alone, each for the reason it gives.
    """
    found: list[str] = []
    for source in sources(root):
        if "dto" not in source.folders or source.rel.name == "__init__.py":
            continue
        if source.rel in DTO_EXEMPT:
            continue
        public = [
            node
            for node in source.tree.body
            if isinstance(node, ast.ClassDef) and not node.name.startswith("_")
        ]
        if not public:
            found.append(f"{source.rel} holds no DTO")
        found += [
            f"{source.rel}: {node.name} is not a frozen, slotted dataclass"
            for node in public
            if not is_frozen_slotted_dataclass(node)
        ]
    return found


@dataclass(frozen=True, slots=True)
class ClassInfo:
    """A class the repo defines, with what it derives from."""

    source: Source
    bases: tuple[ast.expr, ...]


def base_name(base: ast.expr) -> str:
    """The last name of a base class expression: `Foo` for `Foo`, `x.Foo` and `Foo[T]`."""
    if isinstance(base, ast.Subscript):
        return base_name(base.value)
    if isinstance(base, ast.Attribute):
        return base.attr
    return base.id if isinstance(base, ast.Name) else ""


def imported_from(source: Source, base: ast.expr) -> str | None:
    """The dotted path of a base class that a file imports from a library, if it does."""
    if isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name):
        return f"{base.value.id}.{base.attr}"
    for node in source.tree.body:
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                if (alias.asname or alias.name) == base_name(base):
                    return f"{node.module}.{alias.name}"
    return None


def library_exception(path: str) -> bool:
    """Whether a dotted path names an exception class in an importable library."""
    module, _, name = path.rpartition(".")
    try:
        return is_exception_class(getattr(importlib.import_module(module), name, None))
    except ImportError:
        return False


type ClassKey = tuple[PurePosixPath, str]


class Ancestry:
    """Answers, for each class the repo defines, whether it is an exception and a BaseError.

    A class is known by its file and name. A base is followed through the classes its own file
    defines and its `from x import Name` and `from x import Name as Alias` imports (relative
    ones too), on through the re-exports of a package's `__init__.py`. Forms it cannot follow,
    which are then not taken for a repo class: a base reached through an aliased module
    (`import core.errors as errors`, then `errors.BaseError`), a dotted path
    (`core.errors.BaseError`, or `base_error.BaseError` after importing the module), and a
    name bound some other way (`Base = BaseError`). A dotted path into a library is still
    imported and checked.
    """

    def __init__(self, files: list[Source]) -> None:
        """Index the files by the module name they import as and their classes by key."""
        self._by_module = {source.module_name(): source for source in files}
        self.classes: dict[ClassKey, ClassInfo] = {
            (source.rel, node.name): ClassInfo(source, tuple(node.bases))
            for source in files
            for node in source.tree.body
            if isinstance(node, ast.ClassDef)
        }

    def resolve(
        self, source: Source, name: str, seen: frozenset[ClassKey] = frozenset()
    ) -> ClassKey | None:
        """The repo class a name in this file stands for, if it stands for one."""
        key = (source.rel, name)
        if key in self.classes:
            return key
        if key in seen:
            return None
        for node in source.tree.body:
            if not isinstance(node, ast.ImportFrom):
                continue
            for alias in node.names:
                if (alias.asname or alias.name) != name:
                    continue
                target = self._by_module.get(import_module(source, node))
                return None if target is None else self.resolve(target, alias.name, seen | {key})
        return None

    def parents(self, key: ClassKey) -> list[tuple[ast.expr, ClassKey | None]]:
        """Each base of a class, with the repo class it resolves to, if any."""
        info = self.classes[key]
        found: list[tuple[ast.expr, ClassKey | None]] = []
        for base in info.bases:
            plain = base.value if isinstance(base, ast.Subscript) else base
            name = plain.id if isinstance(plain, ast.Name) else None
            found.append((base, None if name is None else self.resolve(info.source, name)))
        return found

    def is_exception(self, key: ClassKey, seen: frozenset[ClassKey] = frozenset()) -> bool:
        """Whether the class reaches a built-in, library or repo exception through its bases."""
        if key in seen:
            return False
        source = self.classes[key].source
        for base, parent in self.parents(key):
            if parent is not None:
                if self.is_exception(parent, seen | {key}):
                    return True
                continue
            library = imported_from(source, base)
            if base_name(base) in BUILTIN_EXCEPTIONS or (library and library_exception(library)):
                return True
        return False

    def is_base_error(self, key: ClassKey, seen: frozenset[ClassKey] = frozenset()) -> bool:
        """Whether the class is core's BaseError or reaches it through classes the repo defines."""
        if key == ROOT_ERROR:
            return True
        if key in seen:
            return False
        return any(
            parent is not None and self.is_base_error(parent, seen | {key})
            for _, parent in self.parents(key)
        )


def check_errors(root: Path) -> list[str]:
    """Errors live in errors/ folders and inherit core's BaseError; no file is an exception file.

    Only `BaseError` in `core/errors/base_error.py` is the root: a class elsewhere that is
    also called `BaseError` is just another error, and fails unless it derives from that one.
    """
    found = [
        f"{path.relative_to(root)} is an exception file; errors go in errors/<name>_error.py"
        for folder in CHECKED
        for path in sorted((root / folder).rglob("*exception*.py"))
        if not skipped(path, root)
    ]
    ancestry = Ancestry(sources(root))
    for key in sorted(ancestry.classes):
        if not ancestry.is_exception(key):
            continue
        rel, name = key
        if "errors" not in rel.parts:
            found.append(f"{rel}: {name} is an error outside an errors/ folder")
        if not ancestry.is_base_error(key):
            found.append(f"{rel}: {name} does not inherit BaseError")
    return found


def allowed_libraries(rel: PurePosixPath) -> frozenset[str]:
    """The banned libraries a file may still import, by where it sits."""
    return frozenset[str]().union(*(libs for pattern, libs in ALLOWED if rel.full_match(pattern)))


def order_violation(source: Source, name: str) -> str | None:
    """Why importing `name` from this file breaks the module order, if it does."""
    top, *rest = name.split(".")
    here = source.folders[0]
    if top == "managers":
        return f"{source.rel} imports {name}; only apps/segment and apps/setup load managers"
    if here == "core" and top in {"modules", "apps"}:
        return f"{source.rel} imports {name}; core imports no module"
    if here != "modules" or top not in {"modules", "apps"}:
        return None
    if top == "apps":
        return f"{source.rel} imports {name}; a module never imports an app"
    mine, theirs = source.folders[1], rest[0] if rest else ""
    if mine == theirs:
        return None
    if mine not in RANK or theirs not in RANK:
        return f"{source.rel} imports {name}; {mine} or {theirs} is missing from the module order"
    if RANK[theirs] >= RANK[mine]:
        return f"{source.rel} imports {name}; {theirs} is not below {mine} in the module order"
    return None


def check_imports(root: Path) -> list[str]:
    """Each role folder imports only the libraries it may, and modules only modules below."""
    found: list[str] = []
    for source in sources(root):
        allowed = allowed_libraries(source.rel)
        for name in imported_names(source):
            top = name.split(".")[0]
            if top in BANNED and top not in allowed:
                found.append(f"{source.rel} imports {name}, which its folder may not use")
            if (reason := order_violation(source, name)) is not None:
                found.append(reason)
    return found


def check_unique_names(root: Path) -> list[str]:
    """No two files under core/, modules/ and apps/ share a name, the shared names aside."""
    counts = Counter(source.rel.name for source in sources(root))
    return [
        f"{name} appears {count} times"
        for name, count in sorted(counts.items())
        if count > 1 and name not in SHARED_NAMES
    ]


def check_unique_class_names(root: Path) -> list[str]:
    """No two public classes under core/, modules/ and apps/ share a name, so any opens by name."""
    counts = Counter(
        node.name
        for source in sources(root)
        for node in source.tree.body
        if isinstance(node, ast.ClassDef) and not node.name.startswith("_")
    )
    return [
        f"class {name} is defined {count} times"
        for name, count in sorted(counts.items())
        if count > 1
    ]


# Run in a fresh interpreter: import one package and print the heavy libraries it loaded.
PROBE = """
import importlib, sys
sys.path.insert(0, sys.argv[1])
importlib.import_module(sys.argv[2])
print(" ".join(name for name in sys.argv[3:] if name in sys.modules))
"""


def check_thin_inits(root: Path) -> list[str]:
    """Importing a package under core/ or modules/ loads no heavy library."""
    found: list[str] = []
    for source in sources(root):
        if source.rel.name != "__init__.py" or source.folders[0] == "apps":
            continue
        name = source.module_name()
        done = subprocess.run(
            [sys.executable, "-c", PROBE, str(root), name, *HEAVY],
            capture_output=True,
            text=True,
            check=True,
            cwd=root,
        )
        loaded = done.stdout.split()
        if loaded:
            found.append(f"importing {name} loads {loaded}")
    return found


def write_tree(root: Path, files: dict[str, str]) -> Path:
    """Write each file of a small tree under `root`, with its parent folders."""
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    for folder in CHECKED:
        (root / folder).mkdir(exist_ok=True)
    return root


BASE_ERROR = "class BaseError(Exception):\n    pass\n"
# A tree shaped like the modules the next tasks add, which every check must accept.
GOOD = {
    "core/__init__.py": "",
    "core/errors/__init__.py": "from core.errors.base_error import BaseError\n",
    "core/errors/base_error.py": BASE_ERROR,
    "core/statemachine/__init__.py": "",
    "core/statemachine/errors/base_error.py": (
        "from core.errors import BaseError\n\nclass StateMachineError(BaseError):\n    pass\n"
    ),
    "core/statemachine/errors/invalid_transition_error.py": (
        "from core.statemachine.errors.base_error import StateMachineError\n\n"
        "class InvalidTransition(StateMachineError):\n    pass\n"
    ),
    "core/statemachine/state_machine.py": (
        "from core.statemachine.errors.invalid_transition_error import InvalidTransition\n\n"
        "class StateMachine:\n    pass\n\nclass _Helper:\n    pass\n"
    ),
    "core/database/__init__.py": "",
    "core/database/engine.py": "import sqlalchemy\n",
    "core/tests/test_x.py": "import fastapi\nclass Local(Exception):\n    pass\n",
    "modules/__init__.py": "",
    "modules/retry/__init__.py": "from .services.backoff import Backoff\n",
    "modules/retry/retry_module.py": "",
    "modules/retry/README.md": "",
    "modules/retry/services/backoff.py": "class Backoff:\n    pass\n",
    "modules/retry/errors/permanent_error.py": (
        "from core.errors import BaseError\n\nclass PermanentError(BaseError):\n    pass\n"
    ),
    "modules/retry/constants/retry_constants.py": "LIMIT = 8192\n",
    "modules/runs/__init__.py": "",
    "modules/runs/runs_module.py": "from modules.retry import Backoff\n",
    "modules/runs/enums/run_state.py": "from enum import StrEnum\n",
    "modules/runs/machines/run_machine.py": "from core.statemachine import state_machine\n",
    "modules/runs/dto/run_dto.py": (
        "from dataclasses import dataclass\n\n"
        "@dataclass(frozen=True, slots=True)\nclass Run:\n    pass\n"
    ),
    "modules/runs/models/run_model.py": "from sqlalchemy import Column\n",
    "modules/runs/schemas/submit_body.py": "import pydantic\nfrom fastapi import Body\n",
    "modules/runs/tests/test_y.py": "import langgraph\n",
    "modules/graph/__init__.py": "",
    "modules/graph/services/checkpointer.py": "import langgraph\nfrom modules.runs import x\n",
    "apps/api/main.py": "import fastapi\nimport sqlalchemy\nimport modules.runs\n",
    "apps/worker/main.py": "import importlib\n",
}


def test_the_checks_accept_a_tree_shaped_like_the_coming_modules(tmp_path: Path) -> None:
    """None of the checks fails on what the rules allow."""
    root = write_tree(tmp_path, GOOD)
    assert check_role_folders(root) == []
    assert check_module_level_classes(root) == []
    assert check_one_public_class(root) == []
    assert check_dtos(root) == []
    assert check_errors(root) == []
    assert check_imports(root) == []
    assert check_unique_names(root) == []
    assert check_unique_class_names(root) == []
    assert check_thin_inits(root) == []


def test_the_repo_is_seen() -> None:
    """The checks below would pass vacuously if they found no files."""
    names = {str(source.rel) for source in sources(ROOT)}
    assert {"core/errors/base_error.py", "core/clock.py"} <= names


def test_a_module_holds_only_the_role_folders(tmp_path: Path) -> None:
    """A stray folder or file inside a module is reported."""
    assert check_role_folders(ROOT) == []
    root = write_tree(
        tmp_path,
        {
            "modules/runs/helpers/x.py": "",
            "modules/runs/utils.py": "",
            "modules/runs/runs_module.py": "",
            "modules/runs/README.md": "",
        },
    )
    assert check_role_folders(root) == [
        "modules/runs/helpers/ is not a role folder",
        "modules/runs/utils.py does not belong beside them",
    ]


def test_one_public_class_per_file_in_dto_services_repositories_models_errors_and_schemas(
    tmp_path: Path,
) -> None:
    """Two public classes in one of those folders is reported; private helpers are not."""
    assert check_one_public_class(ROOT) == []
    two = "class A:\n    pass\n\nclass B:\n    pass\n\nclass _C:\n    pass\n"
    root = write_tree(tmp_path, {"modules/runs/dto/pair.py": two, "core/pair_ok.py": two})
    assert check_one_public_class(root) == ["modules/runs/dto/pair.py holds 2 public classes: A, B"]


def test_errors_live_in_errors_folders_and_inherit_base_error(tmp_path: Path) -> None:
    """An error outside errors/, one not on BaseError, and an exception file are reported."""
    assert check_errors(ROOT) == []
    root = write_tree(
        tmp_path,
        {
            "core/errors/__init__.py": "from .base_error import BaseError\n",
            "core/errors/base_error.py": BASE_ERROR,
            "modules/runs/services/oops.py": (
                "from core.errors import BaseError\n\nclass Oops(BaseError):\n    pass\n"
            ),
            "modules/runs/errors/plain_error.py": "class Plain(ValueError):\n    pass\n",
            "modules/runs/errors/child_error.py": (
                "from modules.runs.errors.plain_error import Plain as P\n\n"
                "class Child(P):\n    pass\n"
            ),
            "modules/runs/errors/http_error.py": (
                "from json import JSONDecodeError\n\nclass Http(JSONDecodeError):\n    pass\n"
            ),
            "modules/runs/errors/loop_error.py": "class Loop(Loop):\n    pass\n",
            "modules/runs/errors/cycle_error.py": (
                "from modules.runs.errors.cycle_two_error import Cycle\n\n"
                "class Spin(Cycle):\n    pass\n"
            ),
            "modules/runs/errors/cycle_two_error.py": (
                "from modules.runs.errors.cycle_error import Cycle\n"
            ),
            "modules/runs/errors/exception.py": "",
            "modules/runs/errors/exceptions.py": "",
            "modules/runs/services/run_exception_handler.py": "",
        },
    )
    assert check_errors(root) == [
        "modules/runs/errors/exception.py is an exception file; "
        "errors go in errors/<name>_error.py",
        "modules/runs/errors/exceptions.py is an exception file; "
        "errors go in errors/<name>_error.py",
        "modules/runs/services/run_exception_handler.py is an exception file; "
        "errors go in errors/<name>_error.py",
        "modules/runs/errors/child_error.py: Child does not inherit BaseError",
        "modules/runs/errors/http_error.py: Http does not inherit BaseError",
        "modules/runs/errors/plain_error.py: Plain does not inherit BaseError",
        "modules/runs/services/oops.py: Oops is an error outside an errors/ folder",
    ]


def test_only_core_base_error_is_the_root(tmp_path: Path) -> None:
    """A module's own BaseError is not the root: it and its children are reported.

    Fine shows the other side: reached through a relative import and a package re-export,
    it is seen as a BaseError, so only its folder is reported.
    """
    root = write_tree(
        tmp_path,
        {
            "core/errors/__init__.py": "from core.errors.base_error import BaseError\n",
            "core/errors/base_error.py": BASE_ERROR,
            "modules/runs/errors/base_error.py": BASE_ERROR,
            "modules/runs/errors/run_lost_error.py": (
                "from modules.runs.errors.base_error import BaseError\n\n"
                "class RunLost(BaseError):\n    pass\n"
            ),
            "modules/retry/errors/__init__.py": "from .base_error import RetryError\n",
            "modules/retry/errors/base_error.py": (
                "from core.errors import BaseError\n\nclass RetryError(BaseError):\n    pass\n"
            ),
            "modules/retry/services/fine.py": (
                "from ..errors import RetryError\n\nclass Fine(RetryError):\n    pass\n"
            ),
        },
    )
    assert check_errors(root) == [
        "modules/retry/services/fine.py: Fine is an error outside an errors/ folder",
        "modules/runs/errors/base_error.py: BaseError does not inherit BaseError",
        "modules/runs/errors/run_lost_error.py: RunLost does not inherit BaseError",
    ]
    assert check_unique_class_names(root) == ["class BaseError is defined 2 times"]


def test_the_resolver_follows_imports_and_not_bare_names(tmp_path: Path) -> None:
    """Two classes called Base are told apart by the file they come from."""
    root = write_tree(
        tmp_path,
        {
            "core/errors/__init__.py": "from core.errors.base_error import BaseError\n",
            "core/errors/base_error.py": BASE_ERROR,
            "modules/runs/errors/good_error.py": (
                "from core.errors import BaseError as Base\n\nclass Good(Base):\n    pass\n"
            ),
            "modules/runs/errors/bad_error.py": (
                "class Base(Exception):\n    pass\n\nclass Bad(Base):\n    pass\n"
            ),
        },
    )
    assert check_errors(root) == [
        "modules/runs/errors/bad_error.py: Bad does not inherit BaseError",
        "modules/runs/errors/bad_error.py: Base does not inherit BaseError",
    ]


def test_every_class_sits_at_module_level(tmp_path: Path) -> None:
    """A class inside a class, a function or an if block is reported; tests are not checked."""
    assert check_module_level_classes(ROOT) == []
    root = write_tree(
        tmp_path,
        {
            "modules/runs/services/s.py": (
                "class Outer:\n    class Inner:\n        pass\n\n"
                "def make():\n    class Made(Exception):\n        pass\n\n"
                "if True:\n    class Hidden:\n        pass\n"
            ),
            "modules/runs/tests/test_s.py": "def f():\n    class Local:\n        pass\n",
        },
    )
    assert check_module_level_classes(root) == [
        "modules/runs/services/s.py:2: Inner is not at module level",
        "modules/runs/services/s.py:6: Made is not at module level",
        "modules/runs/services/s.py:10: Hidden is not at module level",
    ]


def test_class_names_are_unique(tmp_path: Path) -> None:
    """Two public classes with one name are reported; private helpers and tests are not."""
    assert check_unique_class_names(ROOT) == []
    root = write_tree(
        tmp_path,
        {
            "core/a/codec.py": "class Codec:\n    pass\n\nclass _Helper:\n    pass\n",
            "modules/runs/services/run_codec.py": "class Codec:\n    pass\n",
            "modules/retry/services/other.py": "class _Helper:\n    pass\n",
            "modules/runs/tests/test_x.py": "class Codec:\n    pass\n",
        },
    )
    assert check_unique_class_names(root) == ["class Codec is defined 2 times"]


def test_a_dto_is_a_frozen_slotted_dataclass(tmp_path: Path) -> None:
    """A plain class, a dataclass missing frozen or slots, or a dto/ file with no class fails."""
    assert check_dtos(ROOT) == []
    root = write_tree(
        tmp_path,
        {
            "modules/runs/dto/__init__.py": "",
            "modules/runs/dto/good_dto.py": (
                "import dataclasses\n\n"
                "@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)\n"
                "class Good:\n    pass\n\nclass _Private:\n    pass\n"
            ),
            "modules/runs/dto/plain_dto.py": "class Plain:\n    pass\n",
            "modules/runs/dto/loose_dto.py": (
                "from dataclasses import dataclass\n\n"
                "@dataclass(frozen=True, slots=False)\nclass Loose:\n    pass\n\n"
                "@dataclass\nclass Bare:\n    pass\n"
            ),
            "modules/runs/dto/alias_dto.py": "type Either = int | str\n",
            "modules/runs/dto/run_update_dto.py": (
                "from typing import TypedDict\n\nclass RunUpdate(TypedDict):\n    pass\n"
            ),
            "modules/runs/dto/segment_outcome_dto.py": "type Outcome = int | str\n",
        },
    )
    assert check_dtos(root) == [
        "modules/runs/dto/alias_dto.py holds no DTO",
        "modules/runs/dto/loose_dto.py: Loose is not a frozen, slotted dataclass",
        "modules/runs/dto/loose_dto.py: Bare is not a frozen, slotted dataclass",
        "modules/runs/dto/plain_dto.py: Plain is not a frozen, slotted dataclass",
    ]


def test_a_base_from_a_library_that_is_missing_or_no_exception_is_not_an_error(
    tmp_path: Path,
) -> None:
    """A base the checker cannot import, or one that is not an exception, is left alone."""
    root = write_tree(
        tmp_path,
        {
            "modules/runs/dto/a_dto.py": "from nolib import Thing\n\nclass A(Thing):\n    pass\n",
            "modules/runs/dto/b_dto.py": "import json\n\nclass B(json.JSONDecoder):\n    pass\n",
        },
    )
    assert check_errors(root) == []


def test_each_role_folder_imports_only_what_it_may(tmp_path: Path) -> None:
    """A heavy library outside the folders allowed it is reported."""
    assert check_imports(ROOT) == []
    root = write_tree(
        tmp_path,
        {
            "modules/runs/services/s.py": "import sqlalchemy.orm\n",
            "modules/runs/models/m.py": "from fastapi import APIRouter\n",
            "modules/runs/dto/d.py": "from langgraph.graph import StateGraph\n",
            "core/clock.py": "import pika\n",
            "core/logging/logger.py": "import pydantic_settings\n",
        },
    )
    assert check_imports(root) == [
        "core/clock.py imports pika, which its folder may not use",
        "core/logging/logger.py imports pydantic_settings, which its folder may not use",
        "modules/runs/dto/d.py imports langgraph.graph.StateGraph, which its folder may not use",
        "modules/runs/models/m.py imports fastapi.APIRouter, which its folder may not use",
        "modules/runs/services/s.py imports sqlalchemy.orm, which its folder may not use",
    ]


def test_modules_import_only_modules_below_them(tmp_path: Path) -> None:
    """An import up or across the module order, or from core into a module, is reported."""
    root = write_tree(
        tmp_path,
        {
            "core/clock.py": "from modules.runs import Run\n",
            "modules/retry/services/a.py": "import modules.runs.dto\n",
            "modules/graph/services/b.py": "from modules.dispatch import x\n",
            "modules/runs/services/c.py": "from apps.api import main\n",
            "modules/novel/services/d.py": "from modules.retry import x\n",
            "modules/runs/services/e.py": "from ..dto import run_dto\nfrom . import f\n",
            "modules/runs/__init__.py": "from .dto import Run\n",
        },
    )
    assert check_imports(root) == [
        "core/clock.py imports modules.runs.Run; core imports no module",
        "modules/graph/services/b.py imports modules.dispatch.x; "
        "dispatch is not below graph in the module order",
        "modules/novel/services/d.py imports modules.retry.x; "
        "novel or retry is missing from the module order",
        "modules/retry/services/a.py imports modules.runs.dto; "
        "runs is not below retry in the module order",
        "modules/runs/services/c.py imports apps.api.main; a module never imports an app",
    ]


def test_no_static_import_of_managers(tmp_path: Path) -> None:
    """A static import of managers anywhere under core/, modules/ or apps/ is reported.

    apps/segment and apps/setup still reach a manager, by `importlib` at run time.
    """
    root = write_tree(
        tmp_path,
        {
            "apps/segment/main.py": "import managers.ticket_triage\n",
            "modules/workers/services/w.py": "from managers import x\n",
        },
    )
    assert check_imports(root) == [
        "modules/workers/services/w.py imports managers.x; "
        "only apps/segment and apps/setup load managers",
        "apps/segment/main.py imports managers.ticket_triage; "
        "only apps/segment and apps/setup load managers",
    ]


def test_file_names_are_unique(tmp_path: Path) -> None:
    """Two files with one name are reported; the shared names and tests are not."""
    assert check_unique_names(ROOT) == []
    root = write_tree(
        tmp_path,
        {
            "core/a/codec.py": "",
            "modules/runs/services/codec.py": "",
            "modules/runs/errors/base_error.py": "",
            "core/errors/base_error.py": "",
            "apps/api/main.py": "",
            "apps/worker/main.py": "",
            "modules/runs/tests/test_x.py": "",
            "modules/retry/tests/test_x.py": "",
        },
    )
    assert check_unique_names(root) == ["codec.py appears 2 times"]


def test_a_module_init_loads_no_heavy_library(tmp_path: Path) -> None:
    """A package whose import pulls in LangGraph is reported; apps are not checked."""
    assert check_thin_inits(ROOT) == []
    root = write_tree(
        tmp_path,
        {
            "modules/__init__.py": "",
            "modules/graph/__init__.py": "import langgraph.graph\n",
            "apps/__init__.py": "import langgraph.graph\n",
        },
    )
    assert check_thin_inits(root) == [
        "importing modules.graph loads ['langchain_core', 'langgraph']"
    ]


@pytest.mark.parametrize(
    ("rel", "expected"),
    [
        ("modules/runs/models/run_model.py", {"sqlalchemy"}),
        ("modules/graph/services/checkpointer.py", set(LANGCHAIN)),
        ("modules/workers/services/segment_runner.py", set(LANGCHAIN)),
        ("modules/workers/services/run_worker.py", set[str]()),
        ("core/config/settings.py", {"pydantic_settings"}),
        ("apps/api/main.py", set(BANNED)),
    ],
)
def test_allowed_libraries(rel: str, expected: set[str]) -> None:
    """The allow list reads by path."""
    assert allowed_libraries(PurePosixPath(rel)) == expected
