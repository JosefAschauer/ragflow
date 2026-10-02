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

import importlib
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path = [str(PROJECT_ROOT)] + [path for path in sys.path if path != str(PROJECT_ROOT)]

# Snapshot the real (file-backed) common modules already imported by earlier
# collection, so a test below can pin that this module's import-time guard never
# re-imports them (identity must survive: other production modules hold
# references to these exact module objects).
_PRE_IMPORT_REAL_COMMON = {
    name: mod
    for name, mod in sys.modules.items()
    if (name == "common" or name.startswith("common.")) and getattr(mod, "__file__", None) is not None
}

# Guard against earlier tests having stubbed these modules — but only re-import
# entries that are NOT backed by the real files (a stub has no __file__).
# Popping the whole ``common`` tree here (the previous approach) orphaned every
# production module imported before this file: they kept the old
# ``common.exceptions`` / ``common.llm_request_context`` module objects while
# later imports created fresh copies, so cross-module isinstance / except /
# ContextVar checks failed in whichever test happened to run later.
for module_name in ("common", "common.file_utils", "common.constants", "common.config_utils"):
    mod = sys.modules.get(module_name)
    if mod is not None and getattr(mod, "__file__", None) is None:
        sys.modules.pop(module_name, None)

config_utils = importlib.import_module("common.config_utils")


def test_import_guard_preserves_cached_common_module_identity():
    """Pin the cross-tree isolation contract: importing this module must never
    evict real ``common.*`` entries from ``sys.modules``. A wholesale purge here
    once orphaned every earlier-imported production module (rotating
    order-dependent failures: ContextVar reads, ``except``/``isinstance``
    against duplicated classes)."""
    for name, mod in _PRE_IMPORT_REAL_COMMON.items():
        assert sys.modules.get(name) is mod, f"{name} was re-imported during test_config_utils collection"


def test_read_config_uses_ragflow_config_override(tmp_path, monkeypatch):
    global_config = tmp_path / "service_conf.yaml"
    global_config.write_text(
        "mysql:\n"
        "  host: repo-default\n"
        "  port: 3306\n"
        "ragflow:\n"
        "  host: 0.0.0.0\n"
        "  http_port: 9380\n",
        encoding="utf-8",
    )
    local_config = tmp_path / "local.service_conf.yaml"
    local_config.write_text(
        "mysql:\n"
        "  host: mounted-override\n"
        "  port: 3307\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("RAGFLOW_CONFIG", str(global_config))

    config = config_utils.read_config()

    assert config_utils.conf_realpath("service_conf.yaml") == str(global_config)
    assert config_utils.conf_realpath("local.service_conf.yaml") == str(local_config)
    assert config["mysql"]["host"] == "mounted-override"
    assert config["mysql"]["port"] == 3307
    assert config["ragflow"]["http_port"] == 9380


# Upstream v0.27.2 (#11051 regression tests). Reached through the module object
# imported above so this file keeps the fork's collection-time isolation guard.
class TestDecryptDatabaseConfig:
    def test_missing_password_key_does_not_raise(self):
        """A config section without `password` must not crash (regression #11051)."""
        database = {"user": "root", "host": "localhost"}
        result = config_utils.decrypt_database_config(database=database)
        # Returns the section untouched and does NOT fabricate a password key.
        assert result == {"user": "root", "host": "localhost"}
        assert "password" not in result

    def test_explicit_empty_dict_is_honoured(self):
        """An explicitly supplied empty dict must not fall back to global config."""
        result = config_utils.decrypt_database_config(database={})
        assert result == {}

    def test_none_database_falls_back_to_global_config(self, monkeypatch):
        """When no database is passed, the global config is used."""
        monkeypatch.setattr(
            config_utils,
            "get_base_config",
            lambda name, default=None: {"user": "root", "host": "localhost"},
        )
        result = config_utils.decrypt_database_config(name="mysql")
        assert result == {"user": "root", "host": "localhost"}
        assert "password" not in result

    def test_none_database_with_missing_section(self, monkeypatch):
        """A missing config section resolves to an empty dict, not a crash."""
        monkeypatch.setattr(
            config_utils,
            "get_base_config",
            lambda name, default=None: default,
        )
        result = config_utils.decrypt_database_config(name="nonexistent")
        assert result == {}

    def test_password_is_decrypted(self, monkeypatch):
        """When `password` is present it is passed through the decryptor."""
        monkeypatch.setattr(
            config_utils,
            "decrypt_database_password",
            lambda password: f"decrypted::{password}",
        )
        database = {"user": "root", "password": "secret"}
        result = config_utils.decrypt_database_config(database=database)
        assert result["password"] == "decrypted::secret"
        assert result["user"] == "root"

    def test_empty_password_value_is_preserved(self, monkeypatch):
        """An empty password string is a valid value and must round-trip."""
        monkeypatch.setattr(
            config_utils,
            "decrypt_database_password",
            lambda password: password,
        )
        database = {"user": "root", "password": ""}
        result = config_utils.decrypt_database_config(database=database)
        assert result["password"] == ""

    def test_custom_passwd_key(self, monkeypatch):
        """A non-default passwd_key is respected for both presence check and decode."""
        monkeypatch.setattr(
            config_utils,
            "decrypt_database_password",
            lambda password: f"decrypted::{password}",
        )
        # Missing custom key -> untouched.
        assert config_utils.decrypt_database_config(database={"user": "root"}, passwd_key="secret_key") == {"user": "root"}
        # Present custom key -> decrypted.
        result = config_utils.decrypt_database_config(database={"secret_key": "abc"}, passwd_key="secret_key")
        assert result["secret_key"] == "decrypted::abc"
