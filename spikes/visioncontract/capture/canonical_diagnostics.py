"""Offline exact diagnostics; array ordinals never imply identity equivalence."""
from contextlib import contextmanager
import functools
import hashlib
import inspect
import json
from pathlib import Path
import threading

LIMIT = 1024 * 1024
MAX_ITEMS = 32


class DiagnosticOverflow(BaseException):
    """Cannot be swallowed by best-effort parser handlers."""


def snapshot(value, depth=0):
    """Copy JSON values; describe binary/image bytes without inventing row fields."""
    if depth > 24:
        raise DiagnosticOverflow("diagnostic depth limit exceeded")
    if value is None or isinstance(value, (str, bool, int, float)):
        if isinstance(value, str) and len(value.encode("utf-8", "surrogatepass")) > LIMIT:
            raise DiagnosticOverflow("diagnostic string limit exceeded")
        return value
    if isinstance(value, bytes):
        if len(value) > LIMIT:
            raise DiagnosticOverflow("diagnostic binary limit exceeded")
        return {"$binary": {"bytes": len(value), "sha256": hashlib.sha256(value).hexdigest()}}
    if type(value).__module__.startswith("PIL.") and hasattr(value, "tobytes"):
        if value.width * value.height * len(value.getbands()) > 8 * LIMIT:
            raise DiagnosticOverflow("diagnostic pixel limit exceeded")
        pixels = value.tobytes()
        return {"$image": {"mode": value.mode, "size": list(value.size),
                            "bytes": len(pixels), "sha256": hashlib.sha256(pixels).hexdigest()}}
    if isinstance(value, dict):
        if len(value) > 128 or any(not isinstance(k, str) for k in value):
            raise DiagnosticOverflow("diagnostic dictionary limit/type exceeded")
        return {k: snapshot(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        if len(value) > MAX_ITEMS:
            raise DiagnosticOverflow("diagnostic sequence limit exceeded")
        return [snapshot(v, depth + 1) for v in value]
    return {"$unrecorded_type": f"{type(value).__module__}.{type(value).__qualname__}"}


def bounded_snapshot(value):
    result = snapshot(value)
    if len(json.dumps(result, ensure_ascii=True, allow_nan=False).encode()) > LIMIT:
        raise DiagnosticOverflow("diagnostic snapshot exceeds 1 MiB")
    return result


@contextmanager
def observe_calls(targets, records):
    """Observe real sync calls and restore even inherited descriptors.

    Targets are (owner, attribute, label); returned objects are never substituted.
    Only use in the isolated single-trial harness.
    """
    installed = []
    lock = threading.Lock()
    def wrap(original, label):
        signature = inspect.signature(original)
        @functools.wraps(original)
        def observed(*args, **kwargs):
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            inputs = {k: v for k, v in bound.arguments.items() if k != "self"}
            entry = {"owner": label, "inputs": bounded_snapshot(inputs)}
            with lock:
                if len(records) >= 64:
                    raise DiagnosticOverflow("diagnostic call count exceeded")
                records.append(entry)
            try:
                result = original(*args, **kwargs)
                entry["output"] = bounded_snapshot(result)
                return result
            except BaseException as error:
                entry["error_type"] = type(error).__name__
                raise
        return observed
    try:
        for owner, name, label in targets:
            had_own = name in vars(owner)
            descriptor = vars(owner).get(name)
            original = getattr(owner, name)
            installed.append((owner, name, had_own, descriptor))
            setattr(owner, name, wrap(original, label))
        yield
    finally:
        for owner, name, had_own, descriptor in reversed(installed):
            if had_own:
                setattr(owner, name, descriptor)
            else:
                delattr(owner, name)


def exact_differences(a, b, path=""):
    """Presence and JSON types are significant, including empty/null and int/float."""
    differences = []
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(a.keys() | b.keys()):
            child = path + "/" + key.replace("~", "~0").replace("/", "~1")
            if key not in a or key not in b:
                entry = {"path": child, "a_present": key in a, "b_present": key in b}
                if key in a:
                    entry["a"] = a[key]
                if key in b:
                    entry["b"] = b[key]
                differences.append(entry)
            else:
                differences.extend(exact_differences(a[key], b[key], child))
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for index, (left, right) in enumerate(zip(a, b)):
            differences.extend(exact_differences(left, right, path + f"/{index}"))
    elif type(a) is not type(b) or a != b:
        differences.append({"path": path, "a_present": True, "b_present": True, "a": a, "b": b})
    return differences


def compare_rows(a, b):
    left, right = bounded_snapshot(a), bounded_snapshot(b)
    if not isinstance(left, list) or not isinstance(right, list):
        raise ValueError("comparison requires row lists")
    differences = exact_differences(left, right)
    return {"alignment": "array_ordinal_only_not_identity_equivalence",
            "a_count": len(left), "b_count": len(right), "exact_equal": not differences,
            "paired_parser_parity": False, "differences": differences}


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.trial.is_symlink() or not args.trial.is_file() or args.trial.stat().st_size > LIMIT:
        parser.error("trial must be a bounded regular file")
    with args.trial.open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise DiagnosticOverflow("trial exceeds 1 MiB")
    report = json.loads(raw)
    comparison = compare_rows(report["trial_A"]["chunks_pre_sidecar"],
                              report["trial_B"]["chunks_pre_sidecar"])
    encoded = json.dumps(comparison, ensure_ascii=False, allow_nan=False, indent=2)
    if len(encoded.encode()) > LIMIT:
        raise DiagnosticOverflow("comparison exceeds 1 MiB")
    with args.output.open("x") as stream:
        stream.write(encoded + "\n")


if __name__ == "__main__":
    main()
