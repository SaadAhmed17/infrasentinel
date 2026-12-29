"""The tests never load apps/ai-service/.env, which names the main database (DEF-55)."""
import importlib
import os

import dotenv

SERVICE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_the_service_modules_get_the_disabled_load_dotenv():
    # Each module ran `load_dotenv(...)` when imported; this is the function it got.
    # (conftest.py can run twice, so compare with the real one, not with one no-op.)
    real = dotenv.main.load_dotenv
    for name in ("rag", "main"):  # data_pipeline loads no settings file at all (training uses TRAIN_ENV_FILE)
        got = importlib.import_module(name).load_dotenv
        assert got is not real
        assert got(dotenv_path=os.path.join(SERVICE_DIR, ".env")) is False


def test_no_value_from_the_env_file_reaches_the_tests():
    for name in ("rag", "main", "data_pipeline"):
        importlib.import_module(name)  # imported: its load_dotenv call has run
    set_by_conftest = {"DATABASE_URL", "RAG_DATABASE_URL", "GROQ_API_KEY"}
    names = dotenv.dotenv_values(os.path.join(SERVICE_DIR, ".env"))  # read, never loaded
    assert [n for n in names if n not in set_by_conftest and n in os.environ] == []


def test_the_database_placeholders_are_local():
    assert os.environ["DATABASE_URL"].startswith("postgresql://tests-must-not-use-this@127.0.0.1:9/")
    assert os.environ["RAG_DATABASE_URL"] == ""
    assert "TRAIN_ENV_FILE" not in os.environ and "TRAIN_DATABASE_URL" not in os.environ
