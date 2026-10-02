from api.db import db_models
from common import settings


class _RecordingMigrator:
    def __init__(self):
        self.calls = []

    def alter_column_type(self, table_name, column_name, field, cast=None):
        operation = (table_name, column_name, field, cast)
        self.calls.append(operation)
        return operation


def test_model_reference_columns_cover_all_uuid_backed_owners():
    assert set(db_models.MODEL_REFERENCE_COLUMNS) == {
        ("tenant", "tenant_llm_id"),
        ("tenant", "tenant_embd_id"),
        ("tenant", "tenant_vision_retrieval_id"),
        ("tenant", "tenant_asr_id"),
        ("tenant", "tenant_img2txt_id"),
        ("tenant", "tenant_rerank_id"),
        ("tenant", "tenant_vision_rerank_id"),
        ("tenant", "tenant_tts_id"),
        ("tenant", "tenant_ocr_id"),
        ("knowledgebase", "tenant_embd_id"),
        ("dialog", "tenant_llm_id"),
        ("dialog", "tenant_rerank_id"),
        ("memory", "tenant_embd_id"),
        ("memory", "tenant_llm_id"),
    }


def test_mysql_model_reference_widening_keeps_nullable_32_char_fields(monkeypatch):
    migrator = _RecordingMigrator()
    migrated = []
    monkeypatch.setattr(settings, "DATABASE_TYPE", "mysql")
    monkeypatch.setattr(db_models, "migrate", lambda *operations: migrated.extend(operations))

    db_models.widen_model_reference_columns(migrator)

    assert len(migrator.calls) == len(db_models.MODEL_REFERENCE_COLUMNS)
    assert migrated == migrator.calls
    for _table_name, _column_name, field, cast in migrator.calls:
        assert isinstance(field, db_models.CharField)
        assert field.max_length == 32
        assert field.null is True
        assert cast is None


def test_postgres_model_reference_widening_uses_explicit_lossless_cast(monkeypatch):
    migrator = _RecordingMigrator()
    monkeypatch.setattr(settings, "DATABASE_TYPE", "postgres")
    monkeypatch.setattr(db_models, "migrate", lambda *_operations: None)

    db_models.widen_model_reference_columns(migrator)

    for _table_name, column_name, _field, cast in migrator.calls:
        assert cast == f'"{column_name}"::VARCHAR(32)'
