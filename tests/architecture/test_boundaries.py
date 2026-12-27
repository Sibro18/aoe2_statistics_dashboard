"""Keep package dependencies pointed in the intended direction."""

import ast
import unittest
from pathlib import Path


PACKAGE = Path(__file__).resolve().parents[2] / "src" / "aoe2_replay"


def imported_modules(path: Path) -> set[str]:
    """Return absolute names for imports, resolving relative imports too."""
    module = "aoe2_replay" + "." + ".".join(path.relative_to(PACKAGE).with_suffix("").parts)
    if path.name == "__init__.py":
        module = module.rsplit(".", 1)[0]
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split(".")
                base = ".".join(parts[: len(parts) - node.level + 1])
                target = ".".join(part for part in (base, node.module or "") if part)
            else:
                target = node.module or ""
            if target:
                names.add(target)
            if target == "aoe2_replay" or target.startswith("aoe2_replay."):
                names.update(f"{target}.{alias.name}" for alias in node.names)
    return names


def descendants(directory: str) -> list[Path]:
    return sorted((PACKAGE / directory).rglob("*.py"))


def matches_prefix(module: str, prefix: str) -> bool:
    return module == prefix or module.startswith(prefix + ".")


class ArchitectureBoundaryTests(unittest.TestCase):
    def assert_no_imports(self, paths, forbidden):
        violations = []
        for path in paths:
            for name in imported_modules(path):
                for prefix in forbidden:
                    if matches_prefix(name, prefix):
                        violations.append(f"{path.relative_to(PACKAGE)} imports {name}")
        self.assertEqual(violations, [])

    def test_headless_modules_do_not_import_qt_or_ui(self):
        paths = []
        for package in ("parser", "integrations", "storage", "analytics", "application", "cli"):
            paths.extend(descendants(package))
        self.assert_no_imports(paths, ("PySide6", "pyqtgraph", "aoe2_replay.ui"))

    def test_ui_reaches_domain_work_only_through_application_services(self):
        self.assert_no_imports(
            descendants("ui"),
            (
                "aoe2_replay.storage",
                "aoe2_replay.parser",
                "aoe2_replay.integrations",
                "aoe2_replay.cli",
                "sqlite3",
                "_sqlite3",
            ),
        )

    def test_provider_clients_are_isolated_and_consumed_by_collection(self):
        provider_forbidden = (
            "aoe2_replay.application",
            "aoe2_replay.storage",
            "aoe2_replay.parser",
            "PySide6",
            "pyqtgraph",
            "sqlite3",
        )
        self.assert_no_imports(descendants("integrations"), provider_forbidden)

        consumers = []
        for path in PACKAGE.rglob("*.py"):
            if path.is_relative_to(PACKAGE / "integrations"):
                continue
            uses_provider = any(
                matches_prefix(name, "aoe2_replay.integrations") for name in imported_modules(path)
            )
            if uses_provider:
                consumers.append(path.relative_to(PACKAGE).as_posix())
        self.assertTrue(consumers)
        self.assertTrue(
            all(
                path == "application/collection/__init__.py"
                or path.startswith("application/collection/")
                for path in consumers
            ),
            consumers,
        )

    def test_read_query_service_does_not_import_writer(self):
        paths = descendants("application/queries")
        self.assert_no_imports(paths, ("aoe2_replay.storage.writer",))


if __name__ == "__main__":
    unittest.main()
