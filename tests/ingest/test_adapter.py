from pathlib import Path

import httpx
import pytest

from labor_ai.ingest.adapters.lawgokr import LawGoKrAdapter, redact_oc


def test_adapter_reads_version_list_and_redacts_oc() -> None:
    fixture_dir = Path(__file__).parents[1] / "fixtures" / "lawgokr"
    version_list = (fixture_dir / "version_list.json").read_bytes()
    body = (fixture_dir / "body.json").read_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("lawSearch.do"):
            return httpx.Response(200, content=version_list, request=request)
        return httpx.Response(200, content=body, request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = LawGoKrAdapter("SECRET", client=client)
    versions = adapter.list_versions("근로기준법")
    fetched = adapter.fetch(versions[0])

    assert len(versions) == 2
    assert versions[0].mst == versions[1].mst == "286771"
    assert "SECRET" not in versions[0].source_url
    assert "SECRET" not in fetched.source_url
    assert redact_oc("https://www.law.go.kr/DRF?a=1&OC=secret") == (
        "https://www.law.go.kr/DRF?a=1"
    )


def test_adapter_redacts_oc_from_http_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(RuntimeError) as error:
        LawGoKrAdapter("SECRET", client=client).list_versions("근로기준법")

    assert "SECRET" not in str(error.value)
    assert "OC=[REDACTED]" in str(error.value)
