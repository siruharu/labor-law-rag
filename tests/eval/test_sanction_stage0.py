import importlib.util
import sys
from pathlib import Path

from labor_ai.retrieve.pgvector import is_sanction_title, referenced_articles

PATH = Path(__file__).resolve().parents[2] / "eval" / "sanction_stage0.py"
spec = importlib.util.spec_from_file_location("eval_sanction_stage0", PATH)
assert spec is not None and spec.loader is not None
stage0 = importlib.util.module_from_spec(spec)
sys.modules["eval_sanction_stage0"] = stage0
spec.loader.exec_module(stage0)

ARTICLES = [
    ("갑법", "8", "폭행의 금지", "사용자는 근로자를 폭행하지 못한다."),
    ("갑법", "9", None, "제목이 없는 조문이다."),
    ("갑법", "107", "벌칙", "제8조 또는 제9조를 위반한 자는 징역에 처한다."),
    # One article stored as two provisions: read together.
    ("갑법", "109", "벌칙", "제36조를 위반한 자는 징역에 처한다."),
    ("갑법", "109", "벌칙", "제8조를 위반한 자도 같다."),
    ("갑법", "110", "벌칙", "제107조 및 제110조의 미수범은 처벌한다."),
    ("갑법", "115", "양벌규정", "제8조의 위반행위를 하면 법인도 벌한다."),
    ("을법", "8", "신고", "사업주는 신고하여야 한다."),
]


def test_questions_come_from_conduct_articles_that_a_penalty_article_refers_to() -> None:
    questions = stage0.build_questions(ARTICLES, is_sanction_title, referenced_articles)

    # Article 9 has no title to ask about, 36 is not stored, 107 is itself a penalty
    # article, 을법 8 is another statute's, and 양벌규정 is not a sanction title.
    assert [(q["law"], q["conduct_article"], q["named"]) for q in questions] == [
        ("갑법", "8", True),
        ("갑법", "8", False),
    ]
    named, unnamed = questions
    assert named["question"] == "갑법의 폭행의 금지 규정을 위반하면 어떤 처벌을 받나요?"
    assert unnamed["question"] == "폭행의 금지 규정을 위반하면 어떤 처벌을 받나요?"
    assert named["gold"] == [["갑법", "107"], ["갑법", "109"]]
    assert named["id"] != unnamed["id"]


def test_classify() -> None:
    gold = {("갑법", "107")}
    seed = [("갑법", "8"), ("갑법", "50")]
    attached = [("갑법", "107"), ("갑법", "116")]

    assert stage0.classify(False, gold, seed, False, [], []) == stage0.NOT_TRIGGERED
    assert stage0.classify(True, gold, [("갑법", "107")], True, [], attached) == stage0.GOLD_IN_SEED
    assert stage0.classify(True, gold, seed, True, [], attached) == stage0.GOLD_LOST
    assert (
        stage0.classify(True, gold, seed, True, [], [("갑법", "116")]) == stage0.SUPPRESSED_NO_LOSS
    )
    assert stage0.classify(True, gold, seed, False, attached, attached) == stage0.GOLD_ADDED
    assert stage0.classify(True, gold, seed, False, [("갑법", "116")], []) == stage0.NO_GOLD


def _variant(cls: str, suppressed: bool, added: list[tuple[str, str]]) -> dict[str, object]:
    gold = ("갑법", "107")
    return {
        "class": cls,
        "suppressed": suppressed,
        "added": added,
        "added_non_gold": [ref for ref in added if ref != gold],
    }


def test_summarize_counts_per_rule_and_lists_what_differs() -> None:
    both = [("갑법", "107"), ("갑법", "116")]
    records = [
        {
            "id": "a",
            "named": True,
            "none_candidates": both,
            "variants": {
                "current": _variant(stage0.GOLD_LOST, True, []),
                "narrow": _variant(stage0.GOLD_ADDED, False, both),
                "none": _variant(stage0.GOLD_ADDED, False, both),
                "per_seed": _variant(stage0.GOLD_ADDED, False, [("갑법", "107")]),
            },
        },
        {
            "id": "b",
            "named": False,
            # 118 was cut by the cap without suppression: still a candidate of "none".
            "none_candidates": [("갑법", "116"), ("갑법", "118")],
            "variants": {
                "current": _variant(stage0.SUPPRESSED_NO_LOSS, True, []),
                "narrow": _variant(stage0.SUPPRESSED_NO_LOSS, True, []),
                "none": _variant(stage0.NO_GOLD, False, [("갑법", "116")]),
                "per_seed": _variant(stage0.NO_GOLD, False, [("갑법", "118"), ("갑법", "9")]),
            },
        },
    ]

    summary = stage0.summarize(records)

    assert summary["all"]["n"] == 2 and summary["named"]["n"] == 1
    assert summary["all"]["current"]["classes"] == {
        stage0.GOLD_LOST: 1,
        stage0.SUPPRESSED_NO_LOSS: 1,
    }
    assert summary["all"]["narrow"]["suppressed"] == 1
    assert summary["all"]["none"]["questions_with_added_non_gold"] == 2
    assert summary["all"]["none"]["added_non_gold_total"] == 2
    assert summary["differs_from_current"] == {
        "narrow": ["a"],
        "none": ["a", "b"],
        "per_seed": ["a", "b"],
    }
    # Article 118 is a candidate of "none"; article 9 is not, which a rule must never add.
    assert summary["added_outside_none_candidates"] == {
        "current": [],
        "narrow": [],
        "none": [],
        "per_seed": ["b"],
    }


def test_existing_output_is_not_overwritten(tmp_path: Path, capsys) -> None:
    out = tmp_path / "result.json"
    out.write_text("{}", "utf-8")

    assert stage0.main(["--out", str(out)]) == 2
    assert out.read_text("utf-8") == "{}"
    assert "already exists" in capsys.readouterr().err
