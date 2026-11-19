#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#

from __future__ import annotations

import sys
import types
import warnings


warnings.filterwarnings(
    "ignore",
    message="pkg_resources is deprecated as an API.*",
    category=UserWarning,
)


def _install_cv2_stub_if_unavailable():
    try:
        import cv2  # noqa: F401
        return
    except Exception:
        pass

    stub = types.ModuleType("cv2")
    stub.INTER_LINEAR = 1
    stub.INTER_CUBIC = 2
    stub.BORDER_CONSTANT = 0
    stub.BORDER_REPLICATE = 1
    stub.COLOR_BGR2RGB = 0
    stub.COLOR_BGR2GRAY = 1
    stub.COLOR_GRAY2BGR = 2
    stub.IMREAD_IGNORE_ORIENTATION = 128
    stub.IMREAD_COLOR = 1
    stub.RETR_LIST = 1
    stub.CHAIN_APPROX_SIMPLE = 2

    def _missing(*_args, **_kwargs):
        raise RuntimeError("cv2 runtime call is unavailable in this test environment")

    def _module_getattr(name):
        if name.isupper():
            return 0
        return _missing

    stub.__getattr__ = _module_getattr
    sys.modules["cv2"] = stub


def _stub_heavy_deps_if_broken():
    try:
        from pyobvector import ARRAY  # noqa: F401
        return
    except Exception:
        pass

    stub_modules = [
        "rag.utils.ob_conn",
        "rag.utils.es_conn",
        "rag.utils.infinity_conn",
        "common.doc_store",
        "common.doc_store.es_conn_base",
        "common.doc_store.infinity_conn_base",
        "common.doc_store.ob_conn_base",
        "common.settings",
    ]
    for mod_name in stub_modules:
        if mod_name in sys.modules:
            continue
        stub = types.ModuleType(mod_name)
        if mod_name == "common.settings":
            known = {
                "REDIS": {"db": 0},
                "DATABASE": {"name": "ragflow_test", "host": "127.0.0.1", "port": 3306, "user": "root", "password": ""},
                "DATABASE_TYPE": "mysql",
                "DOC_ENGINE": "elasticsearch",
                "SVR_QUEUE_NAME": "rag_flow_svr_queue",
                "chat_logger": __import__("logging").getLogger("chat"),
                "LIGHTEN": 0,
                "HOST_IP": "127.0.0.1",
                "HOST_PORT": 9380,
                "SECRET_KEY": "test",
                "TOKEN_EXPIRE_IN": 3600,
                "CLIENT_AUTHENTICATION": False,
                "HTTP_APP_KEY": "",
            }
            for key, value in known.items():
                setattr(stub, key, value)
            orig_getattribute = stub.__class__.__getattribute__

            def _settings_getattr(self, name):
                try:
                    return orig_getattribute(self, name)
                except AttributeError:
                    return ""

            stub.__class__ = type("_SettingsStub", (types.ModuleType,), {"__getattr__": _settings_getattr})
            stub.__name__ = mod_name
        sys.modules[mod_name] = stub


def _stub_missing_modules():
    def _make_pkg_stub(name):
        stub = types.ModuleType(name)
        stub.__path__ = []
        if name == "torch":
            amp_common = types.SimpleNamespace(amp_definitely_not_available=lambda: True)
            stub.cuda = types.SimpleNamespace(
                device_count=lambda: 0,
                is_available=lambda: False,
                empty_cache=lambda: None,
                amp=types.SimpleNamespace(common=amp_common),
            )
            stub.backends = types.SimpleNamespace(
                mps=types.SimpleNamespace(is_built=lambda: False, is_available=lambda: False)
            )
            stub.__version__ = "0.0.0"

        def _getattr(attr):
            # A stub must not answer dunder lookups: ``inspect`` scans ``sys.modules`` for ``__file__`` while torch
            # imports, and a class there made the real torch import fail, so torch itself got stubbed for every
            # later test in the process (found by the RC-185 pins).
            if attr.startswith("__") and attr.endswith("__"):
                raise AttributeError(attr)
            return type(
                attr,
                (),
                {
                    "__init__": lambda s, *a, **kw: None,
                    "__call__": lambda s, *a, **kw: None,
                },
            )

        stub.__getattr__ = _getattr
        return stub

    for prefix in ["colpali_engine", "peft", "torch", "torchvision", "transformers", "xgboost"]:
        try:
            __import__(prefix)
            continue
        except Exception:
            pass
        for mod_name in [
            prefix,
            f"{prefix}.models",
            f"{prefix}.utils",
            f"{prefix}.config",
            f"{prefix}.nn",
            f"{prefix}.nn.functional",
            f"{prefix}.cuda",
            f"{prefix}.transforms",
            f"{prefix}.auto",
        ]:
            if mod_name not in sys.modules:
                sys.modules[mod_name] = _make_pkg_stub(mod_name)


_install_cv2_stub_if_unavailable()
_stub_heavy_deps_if_broken()
_stub_missing_modules()
