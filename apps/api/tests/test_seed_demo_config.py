import importlib.util
from pathlib import Path

from app.core.config import DEFAULT_DATA_DIR


def test_seed_demo_uses_same_default_data_dir_as_app(monkeypatch):
    monkeypatch.delenv('FYNESTRA_DATA_DIR', raising=False)
    script = Path(__file__).resolve().parents[3] / 'scripts' / 'seed-demo.py'
    spec = importlib.util.spec_from_file_location('seed_demo_for_test', script)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.DATA_DIR == DEFAULT_DATA_DIR
    assert module.DB_PATH == DEFAULT_DATA_DIR / 'demo' / 'fynestra_v2.db'
