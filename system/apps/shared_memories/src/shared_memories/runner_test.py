from pathlib import Path

from app_schema.testing import assert_api_schema_describes_app

from shared_memories.runner import app


def test_the_app_describes_its_api_the_way_its_manifest_says() -> None:
    assert_api_schema_describes_app(app.test_client(), Path(__file__).resolve().parents[2] / "app.toml")


def test_the_page_and_its_api_document_carry_the_name_memolens() -> None:
    client = app.test_client()
    page = client.get("/").get_data(as_text=True)
    assert "<title>Memolens</title>" in page
    assert client.get("/api/schema").get_json()["info"]["title"] == "Memolens"
