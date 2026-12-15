from app.sources.base import clean_title, extract_title
from app.sources.owasp_top10 import OwaspTop10


def test_extract_title_strips_icon_and_attributes():
    content = (
        "# A01:2025 Broken Access Control "
        '![icon](../assets/icon.png){: style="height:80px" align="right"}\n\n'
        "Isi dokumen."
    )
    assert extract_title(content, "fallback") == "A01:2025 Broken Access Control"


def test_clean_title_handles_html_and_whitespace():
    assert clean_title("  <b>Judul</b>   Panjang  ") == "Judul Panjang"


def test_extract_title_falls_back_when_no_heading():
    assert extract_title("tanpa heading", "Fallback Judul") == "Fallback Judul"


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeClient:
    def __init__(self, payload):
        self.payload = payload

    def get(self, url, params=None):
        return FakeResponse(self.payload)


def _tree(year: int, count: int) -> dict:
    return {
        "tree": [
            {"path": f"{year}/docs/en/A{index:02d}_{year}-Kategori_{index}.md"}
            for index in range(1, count + 1)
        ]
    }


def test_top10_discovery_prefers_latest_complete_year():
    client = FakeClient(_tree(2025, 10))
    client.payload["tree"] += _tree(2021, 10)["tree"]
    client.payload["tree"] += _tree(2026, 2)["tree"]

    paths = OwaspTop10()._discover(client)
    assert len(paths) == 10
    assert all(path.startswith("2025/") for path in paths)


def test_top10_discovery_falls_back_to_2021():
    client = FakeClient(_tree(2026, 3))
    paths = OwaspTop10()._discover(client)
    assert len(paths) == 10
    assert all(path.startswith("2021/") for path in paths)
