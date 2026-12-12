import pytest

from labor_ai.core.config import get_settings
from labor_ai.ingest.adapters.lawgokr import LawGoKrAdapter


@pytest.mark.integration
def test_lawgokr_real_api_gate() -> None:
    oc = get_settings().oc.get_secret_value()
    if not oc or oc == "test":
        pytest.skip("LawGoKr OC is not configured; fixture contract tests remain active")

    versions = LawGoKrAdapter(oc).list_versions("근로기준법")
    assert versions
    assert all(oc not in version.source_url for version in versions)
