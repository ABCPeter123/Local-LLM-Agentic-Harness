"""Run a focused unittest module with fresh workspace source and normal library caches."""
import argparse
import importlib.machinery
import os
from pathlib import Path
import sys
import unittest


class WorkspaceSourceLoader(importlib.machinery.SourceFileLoader):
    def get_code(self, fullname):
        # Avoid stale timestamp-based pyc files after rapid same-size edits.
        return self.source_to_code(self.get_data(self.path), self.path)


class WorkspaceFinder:
    def __init__(self, root):
        self.prefix = os.path.normcase(str(Path(root).resolve())).rstrip(os.sep) + os.sep

    def find_spec(self, fullname, path=None, target=None):
        spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
        if spec and spec.origin and isinstance(spec.loader, importlib.machinery.SourceFileLoader):
            origin = os.path.normcase(str(Path(spec.origin).resolve()))
            if origin.startswith(self.prefix):
                spec.loader = WorkspaceSourceLoader(fullname, spec.origin)
        return spec


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('module')
    args = parser.parse_args()
    root = str(args.root.resolve())
    sys.dont_write_bytecode = True
    sys.path[0] = os.getcwd()
    if root not in sys.path:
        sys.path.insert(1, root)
    index = sys.meta_path.index(importlib.machinery.PathFinder)
    sys.meta_path.insert(index, WorkspaceFinder(root))
    sys.argv = ['unittest', args.module]
    unittest.main(module=None)


if __name__ == '__main__':
    main()
