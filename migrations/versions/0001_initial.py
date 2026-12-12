"""Create Phase 1 legal document schema.

Revision ID: 0001_initial
Revises:
"""

from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.execute(
        """
        CREATE TABLE source (
            id BIGSERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            base_url TEXT NOT NULL,
            license TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE TABLE legal_document (
            id BIGSERIAL PRIMARY KEY,
            source_id BIGINT NOT NULL REFERENCES source(id),
            law_id TEXT NOT NULL,
            law_name_kr TEXT NOT NULL,
            department TEXT,
            CONSTRAINT uq_legal_document_source_law UNIQUE (source_id, law_id)
        );
        CREATE TABLE document_version (
            id BIGSERIAL PRIMARY KEY,
            document_id BIGINT NOT NULL REFERENCES legal_document(id),
            mst TEXT NOT NULL,
            promulgated_date DATE NOT NULL,
            effective_date DATE NOT NULL,
            end_date DATE,
            source_url TEXT NOT NULL,
            raw_source_hash CHAR(64) NOT NULL,
            norm_source_hash CHAR(64) NOT NULL,
            fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            index_state TEXT NOT NULL DEFAULT 'pending',
            CONSTRAINT ck_version_effective_after_promulgated
                CHECK (effective_date >= promulgated_date),
            CONSTRAINT ck_version_end_after_effective
                CHECK (end_date IS NULL OR end_date >= effective_date),
            CONSTRAINT ck_version_index_state
                CHECK (index_state IN (
                    'pending', 'parsing', 'chunking', 'embedding', 'ready', 'failed'
                )),
            CONSTRAINT uq_document_version_effective_date UNIQUE (document_id, effective_date),
            CONSTRAINT uq_document_version_raw_hash
                UNIQUE (document_id, effective_date, raw_source_hash)
        );
        ALTER TABLE document_version
            ADD CONSTRAINT ex_document_version_effective_range
            EXCLUDE USING gist (
                document_id WITH =,
                daterange(effective_date, COALESCE(end_date, 'infinity'::date), '[)') WITH &&
            );
        CREATE TABLE provision (
            id BIGSERIAL PRIMARY KEY,
            version_id BIGINT NOT NULL REFERENCES document_version(id),
            article_no TEXT NOT NULL,
            paragraph_no TEXT,
            title TEXT,
            text TEXT NOT NULL,
            CONSTRAINT uq_provision_id_version UNIQUE (id, version_id),
            CONSTRAINT uq_provision_location UNIQUE (version_id, article_no, paragraph_no)
        );
        CREATE TABLE chunk (
            id BIGSERIAL PRIMARY KEY,
            provision_id BIGINT NOT NULL,
            version_id BIGINT NOT NULL,
            text TEXT NOT NULL,
            token_count INTEGER NOT NULL,
            CONSTRAINT fk_chunk_provision_version
                FOREIGN KEY (provision_id, version_id)
                REFERENCES provision(id, version_id)
        );
        CREATE TABLE embedding (
            id BIGSERIAL PRIMARY KEY,
            model_version TEXT NOT NULL,
            dim INTEGER NOT NULL CHECK (dim = 1024),
            vector vector(1024) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE TABLE chunk_embedding (
            chunk_id BIGINT NOT NULL REFERENCES chunk(id),
            embedding_id BIGINT NOT NULL REFERENCES embedding(id),
            model_version TEXT NOT NULL,
            active BOOLEAN NOT NULL DEFAULT false,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_chunk_embedding_model PRIMARY KEY (chunk_id, model_version)
        );
        CREATE UNIQUE INDEX one_active_per_chunk
            ON chunk_embedding(chunk_id) WHERE active;
        CREATE INDEX chunk_embedding_cos_idx
            ON embedding USING hnsw (vector vector_cosine_ops);
        CREATE OR REPLACE FUNCTION enforce_chunk_embedding_model_version()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE embedding_model TEXT;
        BEGIN
            SELECT model_version INTO embedding_model FROM embedding WHERE id = NEW.embedding_id;
            IF embedding_model IS NULL OR embedding_model <> NEW.model_version THEN
                RAISE EXCEPTION 'chunk_embedding model_version does not match embedding';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER trg_chunk_embedding_model_version
            BEFORE INSERT OR UPDATE ON chunk_embedding
            FOR EACH ROW EXECUTE FUNCTION enforce_chunk_embedding_model_version();
        CREATE TABLE ingestion_job (
            id BIGSERIAL PRIMARY KEY,
            kind TEXT NOT NULL CHECK (kind IN ('raw_ingest', 'index_build', 'reindex')),
            target JSONB NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'running', 'done', 'failed', 'retrying', 'orphaned')),
            step TEXT NOT NULL CHECK (step IN (
                'fetch', 'parse', 'upsert_doc', 'chunk', 'embed', 'activate'
            )),
            attempt INTEGER NOT NULL DEFAULT 0,
            lease_until TIMESTAMPTZ,
            idempotency_key TEXT NOT NULL,
            requested_by TEXT,
            started_at TIMESTAMPTZ,
            ended_at TIMESTAMPTZ,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            counts JSONB NOT NULL DEFAULT '{}'::jsonb,
            error TEXT
        );
        CREATE UNIQUE INDEX uq_ingestion_job_active_idempotency
            ON ingestion_job(idempotency_key)
            WHERE status IN ('pending', 'running', 'retrying');
        CREATE TABLE answer_audit (
            id BIGSERIAL PRIMARY KEY,
            request_id TEXT NOT NULL,
            question TEXT NOT NULL,
            as_of DATE NOT NULL,
            provider TEXT NOT NULL CHECK (provider IN ('ollama', 'claude')),
            llm_model_version TEXT NOT NULL,
            embedder_model_version TEXT NOT NULL,
            prompt_hash TEXT NOT NULL,
            citation_verifier_version TEXT NOT NULL,
            retrieval_params JSONB NOT NULL,
            retrieved_refs JSONB NOT NULL,
            citations_resolved JSONB NOT NULL,
            answer TEXT NOT NULL,
            grounding_ok BOOLEAN NOT NULL,
            external_llm_used BOOLEAN NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS answer_audit;
        DROP TABLE IF EXISTS ingestion_job;
        DROP TRIGGER IF EXISTS trg_chunk_embedding_model_version ON chunk_embedding;
        DROP FUNCTION IF EXISTS enforce_chunk_embedding_model_version();
        DROP TABLE IF EXISTS chunk_embedding;
        DROP TABLE IF EXISTS embedding;
        DROP TABLE IF EXISTS chunk;
        DROP TABLE IF EXISTS provision;
        DROP TABLE IF EXISTS document_version;
        DROP TABLE IF EXISTS legal_document;
        DROP TABLE IF EXISTS source;
        """
    )
