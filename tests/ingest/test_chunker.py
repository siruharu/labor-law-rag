from labor_ai.core.config import Settings
from labor_ai.db.models import Provision
from labor_ai.ingest.chunker import Chunker


class WordTokenizer:
    def count(self, text: str) -> int:
        return len(text.split()) + 2

    def split(self, text: str, max_tokens: int) -> list[str]:
        words = text.split()
        budget = max_tokens - 2
        return [" ".join(words[index : index + budget]) for index in range(0, len(words), budget)]


def test_long_provision_is_split_with_article_header() -> None:
    settings = Settings(
        chunk_split_threshold=4,
        chunk_input_max_tokens=6,
        embedding_call_max_tokens=8,
    )
    provision = Provision(
        id=1,
        version_id=2,
        article_no="110",
        title="벌칙",
        text="one two three four five six",
    )

    chunks = Chunker(settings, WordTokenizer()).chunk([provision])

    assert len(chunks) > 1
    assert all(chunk.text.startswith("제110조(벌칙)") for chunk in chunks)
    assert all(chunk.token_count <= 6 for chunk in chunks)


def test_branch_article_uses_human_readable_header() -> None:
    settings = Settings()
    provision = Provision(
        id=1,
        version_id=2,
        article_no="43-2",
        title="체불사업주 명단 공개",
        text="본문",
    )

    chunk = Chunker(settings, WordTokenizer()).chunk([provision])[0]

    assert chunk.text.startswith("제43조의2(체불사업주 명단 공개)")
