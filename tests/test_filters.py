import pytest

from paperless_tools.filters import UnknownRuleType, ordering_param, rules_to_params


def test_multi_rules_are_joined():
    rules = [
        {"rule_type": 6, "value": "1"},
        {"rule_type": 6, "value": "4"},
        {"rule_type": 17, "value": "9"},
    ]
    assert rules_to_params(rules) == {"tags__id__all": "1,4", "tags__id__none": "9"}


def test_null_value_uses_isnull_filter():
    assert rules_to_params([{"rule_type": 3, "value": None}]) == {"correspondent__isnull": "1"}


def test_scalar_rules():
    rules = [
        {"rule_type": 5, "value": "true"},
        {"rule_type": 0, "value": "invoice"},
        {"rule_type": 4, "value": "2"},
    ]
    assert rules_to_params(rules) == {
        "is_in_inbox": "true",
        "title__icontains": "invoice",
        "document_type__id": "2",
    }


def test_null_without_isnull_filter_is_skipped():
    assert rules_to_params([{"rule_type": 0, "value": None}]) == {}


def test_unknown_rule_type():
    with pytest.raises(UnknownRuleType):
        rules_to_params([{"rule_type": 999, "value": "x"}])


@pytest.mark.parametrize("field,reverse,expected", [
    ("created", True, "-created"),
    ("title", False, "title"),
    (None, True, None),
])
def test_ordering(field, reverse, expected):
    assert ordering_param(field, reverse) == expected
