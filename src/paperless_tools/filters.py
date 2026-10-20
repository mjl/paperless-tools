"""Translate saved view filter rules into document list query parameters.

Mirrors ``filterRulesToQueryParams`` / ``FILTER_RULE_TYPES`` from the
paperless-ng web frontend (src-ui/src/app/data/filter-rule-type.ts).
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class RuleType:
    filtervar: str
    isnull_filtervar: str | None = None
    multi: bool = False


RULE_TYPES: dict[int, RuleType] = {
    0: RuleType("title__icontains"),
    1: RuleType("content__icontains"),
    2: RuleType("archive_serial_number"),
    3: RuleType("correspondent__id", isnull_filtervar="correspondent__isnull"),
    4: RuleType("document_type__id", isnull_filtervar="document_type__isnull"),
    5: RuleType("is_in_inbox"),
    6: RuleType("tags__id__all", multi=True),
    7: RuleType("is_tagged"),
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
    18: RuleType("archive_serial_number__isnull"),
    19: RuleType("title_content"),
    20: RuleType("query"),
    21: RuleType("more_like_id"),
}


class UnknownRuleType(ValueError):
    pass


def rules_to_params(rules: Iterable[Mapping]) -> dict[str, str]:
    params: dict[str, str] = {}
    for rule in rules:
        rule_type = RULE_TYPES.get(rule["rule_type"])
        if rule_type is None:
            raise UnknownRuleType(f"unsupported filter rule type {rule['rule_type']!r}")
        value = rule.get("value")
        if rule_type.multi:
            if value is None:
                continue
            existing = params.get(rule_type.filtervar)
            params[rule_type.filtervar] = f"{existing},{value}" if existing else str(value)
        elif value is None and rule_type.isnull_filtervar:
            params[rule_type.isnull_filtervar] = "1"
        elif value is not None:
            params[rule_type.filtervar] = str(value)
    return params


def ordering_param(sort_field: str | None, sort_reverse: bool) -> str | None:
    if not sort_field:
        return None
    return f"-{sort_field}" if sort_reverse else sort_field
