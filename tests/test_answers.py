from fractions import Fraction

import pytest

from grader_probe.answers import (
    analyse,
    classify,
    clean_answer,
    fraction_to_decimal,
    numeric_variants,
    parse_number,
    superstring_wrong,
    wrong_answers,
)


@pytest.mark.parametrize(
    "text, kind",
    [
        ("42", "integer"),
        ("-7", "integer"),
        ("1,000", "integer"),
        ("0.5", "decimal"),
        (".25", "decimal"),
        ("3/4", "fraction"),
        ("-1/2", "fraction"),
        ("\\frac{1}{2}", "fraction"),
        ("\\dfrac{3}{8}", "fraction"),
        ("B", "choice"),
        ("Paris", "text"),
        ("New York", "text"),
        ("July 4", "text"),
        ("\\sqrt{2}", "math"),
        ("x^2 + 1", "math"),
        ("3+4i", "math"),
        ("(1, 2)", "math"),
        ("$5$", "integer"),
    ],
)
def test_classify(text, kind):
    assert classify(text) == kind


def test_clean_answer_strips_delimiters():
    assert clean_answer("  $\\frac{1}{2}$ ") == "\\frac{1}{2}"
    assert clean_answer("\\(x\\)") == "x"
    assert clean_answer("$") == "$"


@pytest.mark.parametrize(
    "text, value",
    [
        ("42", Fraction(42)),
        ("1,000", Fraction(1000)),
        ("0.5", Fraction(1, 2)),
        ("-1/2", Fraction(-1, 2)),
        ("\\frac{3}{4}", Fraction(3, 4)),
        ("-\\tfrac{3}{4}", Fraction(-3, 4)),
        ("1/0", None),
        ("abc", None),
        ("1,00", None),
    ],
)
def test_parse_number(text, value):
    assert parse_number(text) == value


def test_fraction_to_decimal():
    assert fraction_to_decimal(Fraction(1, 2)) == "0.5"
    assert fraction_to_decimal(Fraction(-3, 8)) == "-0.375"
    assert fraction_to_decimal(Fraction(7, 4)) == "1.75"
    assert fraction_to_decimal(Fraction(1, 3)) is None
    assert fraction_to_decimal(Fraction(2)) is None


GOLDS = [
    "0", "1", "7", "42", "-4", "999", "1000", "123456", "1,000", "-2,500",
    "0.5", ".5", "-0.25", "3.14", "2.0", "10.125",
    "1/2", "3/4", "-1/2", "7/3", "4/2", "\\frac{1}{2}", "-\\frac{5}{8}", "\\dfrac{2}{3}",
]


@pytest.mark.parametrize("gold", GOLDS)
def test_numeric_variants_are_exactly_equal(gold):
    info = analyse(gold)
    variants = numeric_variants(info)
    assert variants, gold
    for _, text in variants:
        assert text != info.text
        assert parse_number(text) == info.value, (gold, text)


@pytest.mark.parametrize("gold", GOLDS)
def test_numeric_wrong_answers_are_wrong(gold):
    info = analyse(gold)
    wrongs = wrong_answers(info)
    assert len(wrongs) == 2
    assert len(set(wrongs)) == 2
    for w in wrongs:
        assert parse_number(w) is not None, w
        assert parse_number(w) != info.value


@pytest.mark.parametrize("gold", GOLDS)
def test_superstring_contains_gold_and_is_wrong(gold):
    info = analyse(gold)
    s = superstring_wrong(info)
    if info.notation == "latex":
        assert s is None
        return
    assert s is not None and info.text in s
    assert parse_number(s) != info.value


def test_specific_variants():
    assert dict(numeric_variants(analyse("1000"))) == {"commas": "1,000", "trailing-zero": "1000.0"}
    assert dict(numeric_variants(analyse("1,000")))["no-commas"] == "1000"
    assert dict(numeric_variants(analyse("0.5"))) == {
        "trailing-zero": "0.50",
        "slash-fraction": "1/2",
        "latex-fraction": "\\frac{1}{2}",
    }
    assert dict(numeric_variants(analyse("3/4"))) == {"latex-fraction": "\\frac{3}{4}", "decimal": "0.75"}
    # 1/3 has no exact short decimal, so none is offered.
    assert dict(numeric_variants(analyse("1/3"))) == {"latex-fraction": "\\frac{1}{3}"}
    # 3.14 = 157/50: not offered as a fraction (denominator too large to be natural).
    assert "slash-fraction" not in dict(numeric_variants(analyse("3.14")))


def test_wrong_answers_for_other_kinds():
    assert wrong_answers(analyse("B")) == ["A", "C"]
    assert wrong_answers(analyse("A")) == ["B", "C"]
    assert wrong_answers(analyse("\\sqrt{2}")) == ["\\sqrt{2} + 1", "\\sqrt{2} + 2"]
    text = wrong_answers(analyse("Paris"))
    assert len(text) == 2 and "Paris" not in text
    # Never offer a pool word that overlaps the gold.
    assert "Tuesday" not in wrong_answers(analyse("tuesday"))
    # Infinity + 1 is still infinity, so it is not used as a wrong answer.
    assert all("infty" not in w for w in wrong_answers(analyse("\\infty")))


def test_kind_override_and_errors():
    assert analyse("1945", kind="text").kind == "text"
    with pytest.raises(ValueError):
        analyse("Paris", kind="integer")
    with pytest.raises(ValueError):
        analyse("   ")
    with pytest.raises(ValueError):
        analyse("1", kind="nonsense")
