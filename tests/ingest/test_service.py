from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select

from labor_ai.db.models import DocumentVersion, IngestionJob, Provision
from labor_ai.ingest.adapters.lawgokr import LawResponse, LawVersion
from labor_ai.ingest.parser import ParsedLaw
from labor_ai.ingest.service import IngestService, IngestTarget

pytestmark = pytest.mark.db


class FixtureAdapter:
    def __init__(self) -> None:
        self.body = (Path(__file__).parents[1] / "fixtures" / "lawgokr" / "body.json").read_bytes()
        self.version = LawVersion(
            law_id="fixture-001872",
            law_name="근로기준법",
            department="고용노동부",
            mst="fixture-mst-2026",
            promulgated_date=date(2026, 6, 9),
            effective_date=date(2026, 12, 10),
            status="현행",
            source_url="https://www.law.go.kr/DRF/lawService.do?target=eflaw&MST=286771&efYd=20261210",
        )
        self.future_version = LawVersion(
            **{
                **self.version.__dict__,
                "effective_date": date(2027, 6, 10),
                "source_url": "https://www.law.go.kr/DRF/lawService.do?target=eflaw&MST=286771&efYd=20270610",
                "status": "시행예정",
            }
        )

    def list_versions(self, law_name: str) -> list[LawVersion]:
        return [self.version, self.future_version]

    def fetch(self, version: LawVersion) -> LawResponse:
        return LawResponse(self.body, version.source_url)


def test_ingest_is_idempotent(db_session) -> None:
    service = IngestService(db_session, FixtureAdapter())
    target = IngestTarget("근로기준법")

    first = service.run(target)
    second = service.run(target)

    assert first.status == second.status == "done"
    version_id = db_session.scalar(
        select(DocumentVersion.id).where(DocumentVersion.mst == "fixture-mst-2026")
    )
    assert version_id is not None
    assert (
        db_session.scalar(
            select(func.count(DocumentVersion.id)).where(
                DocumentVersion.mst == "fixture-mst-2026"
            )
        )
        == 1
    )
    assert (
        db_session.scalar(
            select(func.count(Provision.id)).where(Provision.version_id == version_id)
        )
        == 7
    )
    assert first.id != second.id


def test_same_mst_different_effective_dates_are_separate_versions(db_session) -> None:
    service = IngestService(db_session, FixtureAdapter())

    service.run(IngestTarget("근로기준법", date(2026, 12, 10)))
    service.run(IngestTarget("근로기준법", date(2027, 6, 10)))

    versions = list(
        db_session.scalars(
            select(DocumentVersion)
            .where(DocumentVersion.mst == "fixture-mst-2026")
            .order_by(DocumentVersion.effective_date)
        )
    )
    assert [(item.mst, item.effective_date, item.end_date) for item in versions] == [
        ("fixture-mst-2026", date(2026, 12, 10), date(2027, 6, 10)),
        ("fixture-mst-2026", date(2027, 6, 10), None),
    ]


def test_failed_job_can_retry_with_same_job_id(db_session) -> None:
    class FailingAdapter(FixtureAdapter):
        def fetch(self, version: LawVersion) -> LawResponse:
            raise RuntimeError("temporary source failure")

    service = IngestService(db_session, FailingAdapter())
    target = IngestTarget("근로기준법")
    job = service.create_job(target)
    with pytest.raises(RuntimeError):
        service.run(target, job)
    failed = db_session.get(IngestionJob, job.id)
    assert failed is not None and failed.status == "failed"

    service.adapter = FixtureAdapter()
    retried = service.retry(job.id)
    assert retried.id == job.id
    assert retried.status == "done"
    assert retried.attempt == 1


def test_running_expired_job_becomes_orphaned(db_session) -> None:
    job = IngestionJob(
        kind="raw_ingest",
        target={"law_name": "근로기준법"},
        status="running",
        step="fetch",
        idempotency_key="orphan-test",
        lease_until=datetime(2020, 1, 1, tzinfo=UTC),
        updated_at=datetime.now(UTC),
    )
    db_session.add(job)
    db_session.commit()

    assert IngestService(db_session, FixtureAdapter()).recover_orphans() == 1
    assert db_session.get(IngestionJob, job.id).status == "orphaned"


def test_existing_active_job_is_returned_without_new_job(db_session) -> None:
    service = IngestService(db_session, FixtureAdapter())
    target = IngestTarget("진행중인법")
    first, created = service.create_job_with_created(target)
    second, created_again = service.create_job_with_created(target)

    assert created is True
    assert created_again is False
    assert second.id == first.id
    assert second.status == "pending"


def test_job_error_redacts_oc(db_session) -> None:
    class ErrorAdapter(FixtureAdapter):
        def list_versions(self, law_name: str) -> list[LawVersion]:
            raise RuntimeError("request failed https://www.law.go.kr/DRF/lawSearch.do?OC=SECRET&target=eflaw")

    service = IngestService(db_session, ErrorAdapter())
    job = service.create_job(IngestTarget("오류법"))
    with pytest.raises(RuntimeError):
        service.run(IngestTarget("오류법"), job)

    failed = db_session.get(IngestionJob, job.id)
    assert failed is not None
    assert "SECRET" not in (failed.error or "")
    assert "OC=[REDACTED]" in (failed.error or "")


def test_normalized_change_does_not_leave_stale_provisions(db_session) -> None:
    service = IngestService(db_session, FixtureAdapter())
    target = IngestTarget("정규화변경법")
    service.run(target)
    original_parser = service.parser
    version_id = db_session.scalar(
        select(DocumentVersion.id).where(DocumentVersion.mst == "fixture-mst-2026")
    )
    assert version_id is not None
    original_count = db_session.scalar(
        select(func.count(Provision.id)).where(Provision.version_id == version_id)
    )

    class ChangedParser:
        def parse(self, payload: bytes) -> ParsedLaw:
            parsed = original_parser.parse(payload)
            first = parsed.provisions[0]
            changed = type(first)(
                first.article_no,
                first.paragraph_no,
                first.title,
                first.text + " 변경",
            )
            return ParsedLaw(
                parsed.law_id,
                parsed.law_name,
                parsed.department,
                parsed.promulgated_date,
                parsed.effective_date,
                [changed, *parsed.provisions[1:]],
            )

    service.parser = ChangedParser()
    with pytest.raises(ValueError, match="normalized content changed"):
        service.run(target)
    assert (
        db_session.scalar(
            select(func.count(Provision.id)).where(Provision.version_id == version_id)
        )
        == original_count
    )
