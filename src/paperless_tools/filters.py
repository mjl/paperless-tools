# Copyright (c) 2026 Martin J. Laubach
# SPDX-License-Identifier: MIT

"""Translate saved view filter rules into document list query parameters.

Mirrors ``FILTER_RULE_TYPES`` (src-ui/src/app/data/filter-rule-type.ts) and
``queryParamsFromFilterRules`` (src-ui/src/app/utils/query-params.ts) of the paperless-ngx web
frontend. Rule ids 0-21 are shared with paperless-ng.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

# value of an "is not null" rule for types with an isnull_filtervar, e.g. "has any correspondent"
NEGATIVE_NULL_FILTER_VALUE = "-1"


@dataclass(frozen=True)
class RuleType:
    filtervar: str
    isnull_filtervar: str | None = None
    multi: bool = False
    boolean: bool = False


RULE_TYPES: dict[int, RuleType] = {
    0: RuleType("title__icontains"),
    1: RuleType("content__icontains"),
    2: RuleType("archive_serial_number"),
    3: RuleType("correspondent__id", isnull_filtervar="correspondent__isnull"),
    4: RuleType("document_type__id", isnull_filtervar="document_type__isnull"),
    5: RuleType("is_in_inbox", boolean=True),
    6: RuleType("tags__id__all", multi=True),
    7: RuleType("is_tagged", boolean=True),
    8: RuleType("created__date__lt"),
    9: RuleType("created__date__gt"),
    10: RuleType("created__year"),
    11: RuleType("created__month"),
    12: RuleType("created__day"),
    13: RuleType("added__date__lt"),
    14: RuleType("added__date__gt"),
    15: RuleType("modified__date__lt"),
    16: RuleType("modified__date__gt"),
    17: RuleType("tags__id__none", multi=True),
    18: RuleType("archive_serial_number__isnull", boolean=True),
    19: RuleType("title_content"),
    20: RuleType("query"),
    21: RuleType("more_like_id"),
    # paperless-ngx
    22: RuleType("tags__id__in", multi=True),
    23: RuleType("archive_serial_number__gt"),
    24: RuleType("archive_serial_number__lt"),
    25: RuleType("storage_path__id", isnull_filtervar="storage_path__isnull"),
    26: RuleType("correspondent__id__in", multi=True),
    27: RuleType("correspondent__id__none", multi=True),
    28: RuleType("document_type__id__in", multi=True),
    29: RuleType("document_type__id__none", multi=True),
    30: RuleType("storage_path__id__in", multi=True),
    31: RuleType("storage_path__id__none", multi=True),
    32: RuleType("owner__id"),
    33: RuleType("owner__id__in", multi=True),
    34: RuleType("owner__isnull", boolean=True),
    35: RuleType("owner__id__none", multi=True),
    36: RuleType("custom_fields__icontains"),
    37: RuleType("shared_by__id", multi=True),
    38: RuleType("custom_fields__id__all", multi=True),
    39: RuleType("custom_fields__id__in", multi=True),
    40: RuleType("custom_fields__id__none", multi=True),
    41: RuleType("has_custom_fields", boolean=True),
    42: RuleType("custom_field_query"),
    43: RuleType("created__date__lte"),
    44: RuleType("created__date__gte"),
    45: RuleType("added__date__lte"),
    46: RuleType("added__date__gte"),
    47: RuleType("mime_type"),
    48: RuleType("title_search"),
    49: RuleType("text"),
    50: RuleType("has_duplicates", boolean=True),
}


class MalformedRule(ValueError):
    pass


class UnknownRuleType(ValueError):
    pass


def rules_to_params(rules: Iterable[object]) -> dict[str, str]:
    """Query parameters for saved view filter rules as returned by the API (not yet validated)."""

    params: dict[str, str] = {}
    for rule in rules:
        if not isinstance(rule, Mapping) or not isinstance(rule.get("rule_type"), int):
            raise MalformedRule(f"malformed filter rule {rule!r}")
        rule_type = RULE_TYPES.get(rule["rule_type"])
        if rule_type is None:
            raise UnknownRuleType(f"unsupported filter rule type {rule['rule_type']!r}")
        value = rule.get("value")
        if rule_type.isnull_filtervar and value is None:
            params[rule_type.isnull_filtervar] = "1"
        elif rule_type.isnull_filtervar and str(value) == NEGATIVE_NULL_FILTER_VALUE:
            params[rule_type.isnull_filtervar] = "0"
        elif value is None:
            continue
        elif rule_type.multi:
            existing = params.get(rule_type.filtervar)
            params[rule_type.filtervar] = f"{existing},{value}" if existing else str(value)
        elif rule_type.boolean:
            params[rule_type.filtervar] = "1" if str(value).lower() in ("true", "1") else "0"
        else:
            params[rule_type.filtervar] = str(value)
    return params


def ordering_param(sort_field: str | None, sort_reverse: bool) -> str | None:
    if not sort_field:
        return None
    return f"-{sort_field}" if sort_reverse else sort_field
