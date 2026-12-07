"""Import Gravity's pylib (m1n1 proxyclient) on the host's Python 3.9.

Gravity's modules use PEP 604 annotations (int | None), evaluated at class creation on 3.9; compiling
the pylib's own sources with postponed annotations (PEP 563) is enough. Other modules load normally.
Usage: import py39_pylib; py39_pylib.install("/Volumes/J714CESP/j714c/agx/pylib")
"""
import __future__
import importlib.machinery as M
import sys

FLAG = __future__.annotations.compiler_flag


class _Loader(M.SourceFileLoader):
    def source_to_code(self, data, path, *, _optimize=-1):
        return compile(data, path, "exec", flags=FLAG, dont_inherit=True, optimize=_optimize)


class _Finder:
    def __init__(self, root):
        self.root = root

    def find_spec(self, name, path=None, target=None):
        spec = M.PathFinder.find_spec(name, path)
        ours = spec and spec.origin and spec.origin.endswith(".py") and (
            spec.origin.startswith(self.root) or name == "m1n1" or name.startswith("m1n1."))
        if ours:
            spec.loader = _Loader(name, spec.origin)
        return spec


def install(pylib):
    if pylib not in sys.path:
        sys.path.insert(0, pylib)
    if sys.version_info < (3, 10) and not any(isinstance(f, _Finder) for f in sys.meta_path):
        sys.meta_path.insert(0, _Finder(pylib))
