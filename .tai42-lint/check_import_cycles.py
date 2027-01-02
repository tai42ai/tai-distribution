"""Refuses circular imports among the Python files git tracks under the current folder.

Every import counts, one inside a function too, but those under `if TYPE_CHECKING:`; a call of `import_module` with a
literal absolute name is an import of that name. A relative import is resolved by the importing file's place. An
absolute one is the file whose dotted path from a root is the imported name, the nearest to the importing file where
several are; a root is a folder that neither is a package nor lies in one. Beside the file an import names, the start
file (`__init__.py`) of every package on its path that the importing file does not lie in is an edge too: Python runs it
on the way, also where the name itself is no tracked file, as a module a build makes or a folder with no start file. The
path of such a name starts at the package that the longest part of it names; where no part names one, as in a library's
name, the import is no edge.
Exits 1 with every set of files that reach one another, or naming a file it cannot parse.
"""

from __future__ import annotations

import ast
import platform
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

COPY_FOLDER = ".tai42-lint"
ON_THE_WAY = " (run on the way into its package)"

Graph = dict[Path, set[Path]]


def tracked_files(folder: Path) -> list[Path]:
    """The files git tracks under the folder and that stand there, relative to it, the shared files' copy left out."""
    listing = subprocess.run(
        ["git", "ls-files", "-z"],  # noqa: S607 git is taken from PATH
        cwd=folder,
        stdout=subprocess.PIPE,
        text=True,
        check=True,
    )
    files = [Path(name) for name in listing.stdout.split("\0") if name]
    return [file for file in files if COPY_FOLDER not in file.parts and (folder / file).is_file()]


def python_files(folder: Path) -> list[Path]:
    """The tracked Python files under the folder."""
    return [file for file in tracked_files(folder) if file.suffix == ".py"]


def dotted_names(file: Path, packages: set[Path]) -> list[str]:
    """The names an absolute import can reach the file by, one per root above it."""
    parts = list(file.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    folders = [file.parent, *file.parent.parents]
    inside_packages = max((depth for depth, folder in enumerate(folders, 1) if folder in packages), default=0)
    return [".".join(parts[len(root.parts) :]) for root in folders[inside_packages:]]


def shared_depth(one: Path, other: Path) -> int:
    """How many folders the two paths share from the top."""
    depth = 0
    for a, b in zip(one.parts, other.parts, strict=False):
        if a != b:
            break
        depth += 1
    return depth


def is_type_checking(test: ast.expr) -> bool:
    """Whether the condition is `TYPE_CHECKING`, by its name or through its module."""
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def loaded_by_name(node: ast.AST) -> str | None:
    """The module a call of `import_module` names in a literal; none for any other node."""
    match node:
        case ast.Call(
            func=ast.Name(id="import_module") | ast.Attribute(attr="import_module"),
            args=[ast.Constant(value=str(name)), *_],
        ):
            return name
    return None


def runtime_imports(tree: ast.Module) -> Iterator[ast.Import | ast.ImportFrom]:
    """Every import of the module but those only a type checker reads; a load by name as the statement it equals."""
    pending: list[ast.AST] = [tree]
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Import | ast.ImportFrom):
            yield node
        elif isinstance(node, ast.If) and is_type_checking(node.test):
            pending.extend(node.orelse)
        else:
            if name := loaded_by_name(node):
                yield ast.Import(names=[ast.alias(name)])
            pending.extend(ast.iter_child_nodes(node))


class Resolver:
    """Finds the place an import names: a tracked file, or the path below a package where the named module would be."""

    def __init__(self, files: list[Path]) -> None:
        """Index the files by every name they can be imported by."""
        self._files = set(files)
        self._by_name: dict[str, list[Path]] = defaultdict(list)
        packages = {file.parent for file in files if file.name == "__init__.py"}
        for file in files:
            for name in dotted_names(file, packages):
                self._by_name[name].append(file)

    def imported_by(self, importer: Path, node: ast.Import | ast.ImportFrom) -> Iterator[Path]:
        """The places the statement names."""
        for alias in node.names:
            if isinstance(node, ast.Import):
                found = self._absolute(alias.name, importer) or self._below_a_package(alias.name, importer)
            elif node.level:
                found = self._relative(importer.parents[node.level - 1], node.module, alias.name)
            else:
                name = f"{node.module}.{alias.name}"
                found = (
                    self._absolute(name, importer)
                    or self._absolute(str(node.module), importer)
                    or self._below_a_package(name, importer)
                )
            if found and found != importer:
                yield found

    def _absolute(self, name: str, importer: Path) -> Path | None:
        return max(self._by_name.get(name, []), key=lambda file: shared_depth(file, importer), default=None)

    def _below_a_package(self, name: str, importer: Path) -> Path | None:
        parts = name.split(".")
        for length in range(len(parts) - 1, 0, -1):
            found = self._absolute(".".join(parts[:length]), importer)
            if found and found.name == "__init__.py":
                return found.parent.joinpath(*parts[length:])
        return None

    def _relative(self, folder: Path, module: str | None, name: str) -> Path:
        target = folder.joinpath(*module.split(".")) if module else folder
        candidates = [target / f"{name}.py", target / name / "__init__.py", target / "__init__.py"]
        if module:
            candidates.append(target.parent / f"{target.name}.py")
        return next((file for file in candidates if file in self._files), target / name)


def parse(folder: Path, file: Path) -> ast.Module:
    """The file's syntax tree; a file this interpreter cannot parse ends the run."""
    try:
        return ast.parse((folder / file).read_bytes(), filename=str(file))
    except SyntaxError as error:
        sys.exit(f"{file}: Python {platform.python_version()} cannot parse it: {error}")


def import_graph(folder: Path) -> Graph:
    """Each tracked Python file under the folder with the places its imports name."""
    files = python_files(folder)
    resolver = Resolver(files)
    return {
        file: {target for node in runtime_imports(parse(folder, file)) for target in resolver.imported_by(file, node)}
        for file in files
    }


def start_files_on_the_way(importer: Path, target: Path, files: Graph) -> Iterator[Path]:
    """The start files Python runs before the target that the importer's own place has not run already."""
    for folder in target.parents:
        if folder in importer.parents:
            break
        start_file = folder / "__init__.py"
        if start_file in files:
            yield start_file


def with_start_files(named: Graph) -> Graph:
    """Each file with the tracked files its imports name and the start files run on the way to every place they name."""
    return {
        file: (targets & named.keys()).union(*(start_files_on_the_way(file, target, named) for target in targets))
        for file, targets in named.items()
    }


def reachable(start: Path, graph: Graph, seen: set[Path]) -> list[Path]:
    """The files reached from the start and not seen before, each after all it reaches; they are seen from then on."""
    seen.add(start)
    finished: list[Path] = []
    pending = [(start, iter(sorted(graph[start])))]
    while pending:
        file, targets = pending[-1]
        target = next((target for target in targets if target not in seen), None)
        if target is None:
            finished.append(file)
            pending.pop()
        else:
            seen.add(target)
            pending.append((target, iter(sorted(graph[target]))))
    return finished


def circles(graph: Graph) -> list[list[Path]]:
    """Every set of files that reach one another, the largest first."""
    importers: Graph = {file: set() for file in graph}
    for file, targets in graph.items():
        for target in targets:
            importers[target].add(file)
    seen: set[Path] = set()
    finished = [file for start in graph if start not in seen for file in reachable(start, graph, seen)]
    seen = set()
    groups = [reachable(start, importers, seen) for start in reversed(finished) if start not in seen]
    return sorted((sorted(group) for group in groups if len(group) > 1), key=lambda group: (-len(group), group))


def main() -> int:
    """Print the circles; 1 where there is one."""
    named = import_graph(Path())
    found = circles(with_start_files(named))
    for circle in found:
        print(f"{len(circle)} files reach one another:")
        named_in_circle = {target for file in circle for target in named[file]}
        for file in circle:
            print(f"  {file}{'' if file in named_in_circle else ON_THE_WAY}")
    print(f"{len(named)} Python files read, {len(found)} circles")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
