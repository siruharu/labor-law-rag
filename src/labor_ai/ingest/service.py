from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Protocol

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from labor_ai.core.config import Settings
from labor_ai.db.models import DocumentVersion, IngestionJob, LegalDocument, Provision, Source
from labor_ai.ingest.adapters.lawgokr import LawGoKrAdapter, LawResponse, LawVersion, redact_error
from labor_ai.ingest.normalizer import normalize_law
from labor_ai.ingest.parser import LawParser, ParsedLaw


class Adapter(Protocol):
    def list_versions(self, law_name: str) -> list[LawVersion]: ...

    def fetch(self, version: LawVersion) -> LawResponse: ...


@dataclass(frozen=True)
class IngestTarget:
    law_name: str
    as_of: date | None = None


def _select_version(versions: list[LawVersion], as_of: date | None) -> LawVersion:
    if as_of is not None:
        eligible = [item for item in versions if item.effective_date <= as_of]
        if not eligible:
            raise LookupError("no law version exists on or before as_of")
        return max(eligible, key=lambda item: item.effective_date)
    current = [item for item in versions if item.status == "현행"]
    return max(current or versions, key=lambda item: item.effective_date)


class IngestService:
    def __init__(self, session: Session, adapter: Adapter, parser: LawParser | None = None) -> None:
        self.session = session
        self.adapter = adapter
        self.parser = parser or LawParser()

    def recover_orphans(self, now: datetime | None = None) -> int:
        now = now or datetime.now(UTC)
        result = self.session.execute(
            update(IngestionJob)
            .where(
                IngestionJob.status == "running",
                IngestionJob.lease_until.is_not(None),
                IngestionJob.lease_until < now,
            )
            .values(status="orphaned", updated_at=now)
        )
        self.session.commit()
        return int(getattr(result, "rowcount", 0))

    def create_job(self, target: IngestTarget) -> IngestionJob:
        job, _ = self.create_job_with_created(target)
        return job

    def create_job_with_created(self, target: IngestTarget) -> tuple[IngestionJob, bool]:
        key_source = f"raw_ingest|{target.law_name}|{target.as_of or ''}"
        key = hashlib.sha256(key_source.encode()).hexdigest()
        existing = self.session.scalar(
            select(IngestionJob).where(
                IngestionJob.idempotency_key == key,
                IngestionJob.status.in_(("pending", "running", "retrying")),
            )
        )
        if existing is not None:
            return existing, False
        job = IngestionJob(
            kind="raw_ingest",
            target={
                "law_name": target.law_name,
                "as_of": target.as_of.isoformat() if target.as_of else None,
            },
            status="pending",
            step="fetch",
            idempotency_key=key,
            updated_at=datetime.now(UTC),
        )
        self.session.add(job)
        try:
            self.session.commit()
            return job, True
        except IntegrityError:
            self.session.rollback()
            existing = self.session.scalar(
                select(IngestionJob).where(
                    IngestionJob.idempotency_key == key,
                    IngestionJob.status.in_(("pending", "running", "retrying")),
                )
            )
            if existing is None:
                raise
            return existing, False

    def run(self, target: IngestTarget, job: IngestionJob | None = None) -> IngestionJob:
        job = job or self.create_job(target)
        now = datetime.now(UTC)
        job.status = "running"
        job.step = "fetch"
        job.lease_until = now + timedelta(minutes=5)
        job.started_at = job.started_at or now
        job.updated_at = now
        self.session.commit()
        try:
            version = _select_version(self.adapter.list_versions(target.law_name), target.as_of)
            response = self.adapter.fetch(version)
            job.step = "parse"
            job.updated_at = datetime.now(UTC)
            self.session.commit()
            parsed = self.parser.parse(response.content)
            normalized, raw_hash, norm_hash = normalize_law(parsed, response.content)
            job.step = "upsert_doc"
            self.session.commit()
            self._upsert(version, response, normalized, raw_hash, norm_hash)
            job.status = "done"
            job.step = "upsert_doc"
            job.counts = {"fetched": 1, "parsed": 1, "provisions": len(normalized.provisions)}
            job.ended_at = datetime.now(UTC)
            job.updated_at = job.ended_at
            job.lease_until = None
            self.session.commit()
            return job
        except Exception as error:
            self.session.rollback()
            failed = self.session.get(IngestionJob, job.id)
            if failed is not None:
                failed.status = "failed"
                failed.error = redact_error(str(error))
                failed.updated_at = datetime.now(UTC)
                failed.lease_until = None
                self.session.commit()
            raise

    def retry(self, job_id: int) -> IngestionJob:
        job = self.session.get(IngestionJob, job_id)
        if job is None:
            raise LookupError(f"job not found: {job_id}")
        if job.status != "failed":
            raise ValueError("only failed jobs can be retried")
        target_data = job.target
        target = IngestTarget(
            law_name=str(target_data["law_name"]),
            as_of=date.fromisoformat(str(target_data["as_of"]))
            if target_data.get("as_of")
            else None,
        )
        job.status = "retrying"
        job.attempt += 1
        job.error = None
        job.updated_at = datetime.now(UTC)
        self.session.commit()
        return self.run(target, job)

    def _upsert(
        self,
        version: LawVersion,
        response: LawResponse,
        parsed: ParsedLaw,
        raw_hash: str,
        norm_hash: str,
    ) -> None:
        source = self.session.scalar(select(Source).where(Source.name == "국가법령정보센터"))
        if source is None:
            source = Source(
                name="국가법령정보센터",
                base_url="https://www.law.go.kr/DRF/",
                created_at=datetime.now(UTC),
            )
            self.session.add(source)
            self.session.flush()
        document = self.session.scalar(
            select(LegalDocument).where(
                LegalDocument.source_id == source.id,
                LegalDocument.law_id == version.law_id,
            )
        )
        if document is None:
            document = LegalDocument(
                source_id=source.id,
                law_id=version.law_id,
                law_name_kr=version.law_name,
                department=version.department,
            )
            self.session.add(document)
            self.session.flush()
        existing = self.session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.document_id == document.id,
                DocumentVersion.effective_date == version.effective_date,
            )
        )
        if existing is not None:
            if existing.norm_source_hash != norm_hash:
                raise ValueError("normalized content changed; reparse required")
            existing.raw_source_hash = raw_hash
            existing.norm_source_hash = norm_hash
            existing.fetched_at = datetime.now(UTC)
            return
        all_versions = list(
            self.session.scalars(
                select(DocumentVersion)
                .where(DocumentVersion.document_id == document.id)
                .order_by(DocumentVersion.effective_date)
            )
        )
        previous = max(
            (item for item in all_versions if item.effective_date < version.effective_date),
            default=None,
            key=lambda item: item.effective_date,
        )
        following = min(
            (item for item in all_versions if item.effective_date > version.effective_date),
            default=None,
            key=lambda item: item.effective_date,
        )
        if previous is not None:
            previous.end_date = version.effective_date
        new_version = DocumentVersion(
            document_id=document.id,
            mst=version.mst,
            promulgated_date=version.promulgated_date,
            effective_date=version.effective_date,
            end_date=following.effective_date if following else None,
            source_url=response.source_url,
            raw_source_hash=raw_hash,
            norm_source_hash=norm_hash,
            fetched_at=datetime.now(UTC),
            index_state="pending",
        )
        self.session.add(new_version)
        self.session.flush()
        self.session.add_all(
            [
                Provision(
                    version_id=new_version.id,
                    article_no=item.article_no,
                    paragraph_no=item.paragraph_no,
                    title=item.title,
                    text=item.text,
                )
                for item in parsed.provisions
            ]
        )
        self.session.flush()


def build_service(session: Session, settings: Settings) -> IngestService:
    return IngestService(session, LawGoKrAdapter(settings.oc.get_secret_value()))
