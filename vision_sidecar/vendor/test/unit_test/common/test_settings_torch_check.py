"""PINNING (2026-09-23): with DEVICE != cpu, check_and_install_torch ran pip_install_torch
(`python -m pip install torch`) unconditionally. A uv-built venv has no pip, so it failed on every
executor start, logged "can't import package 'torch'" although torch was installed, and left
PARALLEL_DEVICES at 0. Installing is only for a MISSING torch."""
import sys
import types

from common import settings


def test_installed_torch_is_used_without_pip(monkeypatch):
    fake_torch = types.ModuleType("torch")
    fake_torch.cuda = types.SimpleNamespace(device_count=lambda: 1)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "torch.cuda", fake_torch.cuda)

    def _no_pip():
        raise AssertionError("pip must not run when torch is importable")

    monkeypatch.setattr(settings, "pip_install_torch", _no_pip)
    monkeypatch.setattr(settings, "PARALLEL_DEVICES", 0)
    settings.check_and_install_torch()
    assert settings.PARALLEL_DEVICES == 1


def test_install_failure_is_reported_with_its_cause(monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "torch", None)  # import torch -> ImportError

    def _pip_missing():
        raise RuntimeError("No module named pip")

    monkeypatch.setattr(settings, "pip_install_torch", _pip_missing)
    monkeypatch.setattr(settings, "PARALLEL_DEVICES", 0)
    settings.check_and_install_torch()
    assert settings.PARALLEL_DEVICES == 0
    assert any("No module named pip" in r.getMessage() for r in caplog.records)
