"""Contained import wiring only. This module never starts a server or writer."""
import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import sys

from vendor_tool import BASE, ROOTS, verify

VENDOR = BASE / "vendor"
PROTECTED = set(ROOTS) | {"test", "scripts"}


def check_spec(name, spec):
    if spec is None:
        raise ImportError("Vendored module missing: " + name)
    paths = list(spec.submodule_search_locations or ())
    if spec.origin and spec.origin not in {"built-in", "frozen"}:
        paths.append(spec.origin)
    if not paths or any(not Path(p).resolve().is_relative_to(VENDOR.resolve()) for p in paths):
        raise ImportError("Fork import escapes vendor: " + name)
    return spec


class VendorFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] not in PROTECTED:
            return None
        locations = [str(VENDOR)] if path is None else path
        return check_spec(fullname, importlib.machinery.PathFinder.find_spec(fullname, locations))


def activate(resource_base=None):
    manifest = json.loads((BASE / "manifest.json").read_text())
    verified = verify(VENDOR, manifest)
    # A preloaded module from another checkout cannot bypass the finder.
    for name, module in list(sys.modules.items()):
        if name.split(".")[0] in PROTECTED:
            spec = getattr(module, "__spec__", None)
            check_spec(name, spec)
    project_base = VENDOR.resolve()
    if resource_base is not None:
        if str(resource_base) != "/lab-assets":
            raise RuntimeError("Only isolated /lab-assets provisioning is permitted")
        project_base = Path(resource_base)
    for variable in ("RAG_PROJECT_BASE", "RAG_DEPLOY_BASE"):
        value = os.environ.get(variable)
        if value and Path(value).resolve() != project_base:
            raise RuntimeError("Foreign project base: " + variable)
    os.environ["RAG_PROJECT_BASE"] = str(project_base)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(VENDOR))
    if not any(isinstance(finder, VendorFinder) for finder in sys.meta_path):
        sys.meta_path.insert(0, VendorFinder())
    return verified


def origins():
    """Resolve leaf origins without importing their stateful parent packages."""
    result = {}
    for name in ("rag.utils.vision_rag", "rag.nlp.search",
                 "api.db.services.dialog_service", "api.db.services.vision_pipeline",
                 "api.db.services.citation_attribution", "api.db.services.reference_payload",
                 "api.db.joint_services.tenant_model_service", "rag.svr.task_executor"):
        parts = name.split(".")
        spec = None
        for index in range(len(parts)):
            full = ".".join(parts[:index + 1])
            path = VENDOR.joinpath(*parts[:index + 1])
            if path.with_suffix(".py").is_file():
                spec = importlib.util.spec_from_file_location(full, path.with_suffix(".py"))
            elif (path / "__init__.py").is_file():
                spec = importlib.util.spec_from_file_location(full, path / "__init__.py")
            elif path.is_dir():
                # Namespace resolution without executing/importing parent packages.
                spec = importlib.machinery.ModuleSpec(full, loader=None, is_package=True)
                spec.submodule_search_locations = [str(path)]
            else:
                spec = None
            check_spec(full, spec)
        if spec is None:
            raise ImportError("Vendored module missing: " + name)
        result[name] = spec.origin
    return result


if __name__ == "__main__":
    result = activate()
    # These initializers contain license text only; this demonstrates a real import.
    result["imported_origins"] = {n: importlib.import_module(n).__file__ for n in ("api", "rag")}
    result["resolved_origins"] = origins()
    result["runtime_imported"] = False
    print(json.dumps(result, indent=2))
