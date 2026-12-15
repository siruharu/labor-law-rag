from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_name: str = "labor-ai"
    app_version: str = "0.1.0"
    database_url: str = "postgresql+psycopg://labor_ai:change-me@127.0.0.1:5432/labor_ai"
    oc: SecretStr = SecretStr("test")
    ollama_url: str = "http://127.0.0.1:11434"
    llm_provider: str = "ollama"
    anthropic_api_key: SecretStr | None = None
    allow_external_llm: bool = False
    # Claude provider (used only when the provider is "claude" and ALLOW_EXTERNAL_LLM=true).
    claude_model: str = "claude-opus-5-5"
    # Covers thinking and the answer together; llm_max_output_tokens is sized for Qwen.
    claude_max_tokens: int = Field(default=16000, ge=1024)
    claude_effort: str = "medium"
    similarity_threshold: float | None = Field(default=None, ge=0, le=1)
    # When a question asks about a sanction, add the penalty articles of the same statute
    # version that refer to the retrieved articles by number. 0 articles turns it off too.
    cross_article_evidence_enabled: bool = True
    cross_article_max_articles: int = Field(default=2, ge=0)
    # When a context seed is itself a penalty article, whether the penalty articles of the
    # other seeds are still attached. "current": never. "narrow": not when that penalty
    # article refers to another seed (the question is answered from the seeds). "none":
    # always attached; kept for measurement, not meant as a default. "per_seed": only the
    # seeds that such a penalty article refers to are left out; the other seeds are followed.
    cross_article_suppression: Literal["current", "narrow", "none", "per_seed"] = "current"
    audit_retention_days: int = Field(default=90, ge=1)
    # What the retention CLI does with expired answer_audit rows: delete them, or keep the
    # row and blank the question and answer text.
    audit_retention_mode: str = "delete"
    bind_host: str = "127.0.0.1"
    bind_port: int = Field(default=8000, ge=1, le=65535)
    active_model_version: str | None = "ollama:bge-m3@790764642607+tok:BAAI/bge-m3@main"
    embedder_status: str = "cold"
    log_level: str = "INFO"

    embedding_max_tokens: int = Field(default=8192, ge=1)
    embedding_call_max_tokens: int = Field(default=2048, ge=1)
    embedding_batch_size: int = Field(default=16, ge=1)
    embedding_timeout_seconds: float = Field(default=60.0, gt=0)
    llm_timeout_seconds: float = Field(default=300.0, gt=0)
    ollama_model: str = "bge-m3"
    llm_model: str = "qwen3:4b-instruct"
    llm_tokenizer_model: str = "Qwen/Qwen3-4B-Instruct-2507"
    llm_tokenizer_revision: str = "cdbee75f17c01a7cc42f958dc650907174af0554"
    llm_temperature: float = Field(default=0.7, ge=0, le=2)
    ollama_model_digest: str = "790764642607"
    tokenizer_model: str = "BAAI/bge-m3"
    tokenizer_revision: str = "5617a9f61b028005a4858fdac845db406aefb181"
    chunk_split_threshold: int = Field(default=400, ge=1)
    chunk_input_max_tokens: int = Field(default=512, ge=1)
    llm_num_ctx: int = Field(default=4096, ge=1)
    llm_max_output_tokens: int = Field(default=1024, ge=1)
    llm_system_prompt_reserve: int = Field(default=512, ge=0)
    # Chunks picked by retrieval rank. The worst case (every pick at chunk_input_max_tokens)
    # must fit in the prompt, which model_post_init checks.
    context_seed_chunks: int = Field(default=5, ge=1)
    # Hard cap on chunks in the prompt: the ranked picks plus sibling paragraphs of the
    # picked articles. Siblings are also bounded by the token budget at packing time.
    context_max_chunks: int = Field(default=8, ge=1)
    # Seconds bge-m3 stays loaded after embedding a /query question. Unset (the default)
    # keeps Ollama's own default. 0 is an operator opt-in for a GPU shared with other
    # programs: it unloads bge-m3 before generation, at the cost of reloading it on every
    # query (docs/evaluation/mvp_baseline_2026-12-12.md sections 4-5 and 6).
    # Index builds never send keep_alive.
    query_embedding_keep_alive: int | None = Field(default=None, ge=0)

    def model_post_init(self, __context: object) -> None:
        if not self.chunk_split_threshold < self.chunk_input_max_tokens:
            raise ValueError("chunk_split_threshold must be below chunk_input_max_tokens")
        if not self.chunk_input_max_tokens <= self.embedding_call_max_tokens:
            raise ValueError("chunk_input_max_tokens must not exceed embedding_call_max_tokens")
        if not self.embedding_call_max_tokens <= self.embedding_max_tokens:
            raise ValueError("embedding_call_max_tokens must not exceed embedding_max_tokens")
        if self.context_seed_chunks > self.context_max_chunks:
            raise ValueError("context_seed_chunks must not exceed context_max_chunks")
        context_tokens = (
            self.context_seed_chunks * self.chunk_input_max_tokens
            + self.llm_system_prompt_reserve
            + self.llm_max_output_tokens
        )
        if context_tokens > self.llm_num_ctx:
            raise ValueError("context token budget exceeds llm_num_ctx")
        if self.llm_provider not in {"ollama", "claude"}:
            raise ValueError("llm_provider must be ollama or claude")
        if self.llm_provider == "claude" and not self.allow_external_llm:
            raise ValueError("claude provider requires allow_external_llm=true")
        if self.claude_effort not in {"low", "medium", "high", "xhigh", "max"}:
            raise ValueError("claude_effort must be low, medium, high, xhigh or max")
        if self.audit_retention_mode not in {"delete", "mask"}:
            raise ValueError("audit_retention_mode must be delete or mask")
        if self.embedder_status not in {"cold", "loaded"}:
            raise ValueError("embedder_status must be cold or loaded")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
