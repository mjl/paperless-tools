# Copyright (c) 2026 Martin J. Laubach
# SPDX-License-Identifier: MIT

import pytest

from paperless_tools.filters import (RULE_TYPES, MalformedRule, UnknownRuleType, ordering_param,
                                     rules_to_params)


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
        "is_in_inbox": "1",
        "title__icontains": "invoice",
        "document_type__id": "2",
    }


def test_null_without_isnull_filter_is_skipped():
    assert rules_to_params([{"rule_type": 0, "value": None}]) == {}


def test_negative_null_value_means_not_null():
    assert rules_to_params([{"rule_type": 4, "value": "-1"}]) == {"document_type__isnull": "0"}


@pytest.mark.parametrize("value, expected", [
    ("true", "1"), ("True", "1"), ("1", "1"), (True, "1"),
    ("false", "0"), ("0", "0"), (False, "0"),
])
def test_boolean_rules(value, expected):
    assert rules_to_params([{"rule_type": 7, "value": value}]) == {"is_tagged": expected}


def test_ngx_rules():
    rules = [
        {"rule_type": 28, "value": "3"},
        {"rule_type": 28, "value": "5"},
        {"rule_type": 22, "value": "1"},
        {"rule_type": 44, "value": "2026-01-01"},
        {"rule_type": 25, "value": None},
        {"rule_type": 41, "value": "true"},
    ]
    assert rules_to_params(rules) == {
        "document_type__id__in": "3,5",
        "tags__id__in": "1",
        "created__date__gte": "2026-01-01",
        "storage_path__isnull": "1",
        "has_custom_fields": "1",
    }


def test_all_rule_ids_known():
    assert set(RULE_TYPES) == set(range(51))


def test_unknown_rule_type():
    with pytest.raises(UnknownRuleType):
        rules_to_params([{"rule_type": 999, "value": "x"}])


@pytest.mark.parametrize("rule", ["x", None, {"value": "1"}, {"rule_type": "3", "value": "1"}])
def test_malformed_rule(rule):
    with pytest.raises(MalformedRule):
        rules_to_params([rule])


@pytest.mark.parametrize("field,reverse,expected", [
    ("created", True, "-created"),
    ("title", False, "title"),
    (None, True, None),
])
def test_ordering(field, reverse, expected):
    assert ordering_param(field, reverse) == expected
