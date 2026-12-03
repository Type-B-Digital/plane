# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import pytest

from plane.typeb.pql.parser import (
    MAX_DEPTH,
    MAX_LIST_VALUES,
    MAX_QUERY_LENGTH,
    And,
    Call,
    Condition,
    Literal,
    Not,
    Or,
    PQLError,
    Predicate,
    parse,
)


def fields(node):
    """The fields and operators of a tree, with its shape, for compact assertions."""
    if isinstance(node, Condition):
        return (node.field, node.operator)
    if isinstance(node, Predicate):
        return f"{node.call.name}()"
    if isinstance(node, Not):
        return ("NOT", fields(node.operand))
    return (type(node).__name__.upper(), *(fields(operand) for operand in node.operands))


@pytest.mark.unit
class TestParse:
    def test_precedence_is_not_then_and_then_or(self):
        tree = parse('priority = "high" OR stateGroup = "started" AND NOT isOverdue()')

        assert fields(tree) == ("OR", ("priority", "="), ("AND", ("stateGroup", "="), ("NOT", "isOverdue()")))

    def test_parentheses_override_precedence(self):
        tree = parse('(priority = "high" OR priority = "urgent") AND assignee = currentUser()')

        assert fields(tree) == ("AND", ("OR", ("priority", "="), ("priority", "=")), ("assignee", "="))
        assert tree.operands[1].values == (Call("currentUser", (), 58),)

    def test_keywords_are_case_insensitive(self):
        tree = parse('priority in ("high", "urgent") and not label is empty')

        assert fields(tree) == ("AND", ("priority", "in"), ("NOT", ("label", "is empty")))
        assert [value.value for value in tree.operands[0].values] == ["high", "urgent"]

    def test_operators(self):
        assert parse("dueDate BETWEEN daysAgo(7) AND today()").values == (
            Call("daysAgo", (Literal(7, 24),), 16),
            Call("today", (), 31),
        )
        assert parse("stateGroup NOT IN closedStates()").operator == "not in"
        assert parse("assignee IS NOT NULL").operator == "is not null"
        assert parse('title ~ "capex"').operator == "~"
        assert parse("isArchived != false").values == (Literal(False, 14),)
        assert parse('cf["abc"] = 5').field == 'cf["abc"]'

    def test_strings_take_either_quote_and_escapes(self):
        assert parse("title ~ 'it\\'s'").values[0].value == "it's"
        assert parse('title ~ "say \\"hi\\""').values[0].value == 'say "hi"'

    def test_standalone_functions(self):
        assert parse('childOf("WEB-5")') == Predicate(Call("childOf", (Literal("WEB-5", 8),), 0))

    @pytest.mark.parametrize(
        ("query", "message"),
        [
            ("", "empty"),
            ("priority = high", "double quotes"),
            ('priority = "high" priority', "Expected AND, OR"),
            ('(priority = "high"', r"Expected '\)'"),
            ("priority = NULL", "IS NULL"),
            ('title ~ "open', "Unexpected character"),
            ('priority "high"', "Expected an operator"),
            ("dueDate BETWEEN today() today()", "Expected AND between"),
            ("label IS SET", "NULL or EMPTY"),
            ('AND priority = "high"', "Expected a field"),
        ],
    )
    def test_errors_say_what_to_fix(self, query, message):
        with pytest.raises(PQLError, match=message):
            parse(query)

    def test_limits(self):
        with pytest.raises(PQLError, match="longer than"):
            parse('title ~ "' + "x" * MAX_QUERY_LENGTH + '"')
        with pytest.raises(PQLError, match="nests deeper"):
            parse("NOT " * (MAX_DEPTH + 1) + "isOverdue()")
        with pytest.raises(PQLError, match="at most"):
            parse("label IN (" + ", ".join(['"x"'] * (MAX_LIST_VALUES + 1)) + ")")

    @pytest.mark.parametrize(
        "query",
        [
            # The examples in the PQL reference Plane's MCP server gives models (plane_mcp/pql_reference.py, v0.3.7).
            'priority = "high" AND assignee = currentUser()',
            "isOverdue()",
            "stateGroup IN openStates() AND updatedAt < daysAgo(30)",
            "cycle IN activeCycle() AND stateGroup IN closedStates()",
            'title ~ "capex" AND priority IN ("high","urgent")',
            "dueDate BETWEEN daysAgo(7) AND today()",
            "createdAt >= startOfWeek()",
            'hasNoAssignee() AND priority = "urgent"',
            "isEpic() AND hasChildren()",
            "isSubWorkItem() AND hasStartAndDueDates()",
            'childOf("WEB-5")',
            'id = "WEB-11"',
            'id ~ "WEB"',
            'stateGroup NOT IN ("completed","cancelled") AND isOverdue()',
            'assignee = currentUser() AND label = "<label-uuid>" AND stateGroup = "started"',
            'priority = "high" AND NOT isArchived = true',
            'cf["<prop-uuid>"] IN ("<opt-uuid-1>", "<opt-uuid-2>")',
            'cf["<decimal-prop-uuid>"] >= 5',
            'cf["<bool-prop-uuid>"] = true',
        ],
    )
    def test_parses_the_mcp_servers_examples(self, query):
        assert parse(query)

    def test_or_and_flatten(self):
        tree = parse('priority = "a" OR priority = "b" OR priority = "c"')

        assert isinstance(tree, Or) and len(tree.operands) == 3
        assert isinstance(parse("isOverdue() AND isEpic() AND isTopLevel()"), And)
