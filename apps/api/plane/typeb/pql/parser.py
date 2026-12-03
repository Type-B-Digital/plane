# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Parses Plane Query Language (PQL) into a small syntax tree.

The grammar follows the reference Plane's MCP server gives models (plane_mcp/pql_reference.py):

    query      := or_expr
    or_expr    := and_expr (OR and_expr)*
    and_expr   := not_expr (AND not_expr)*
    not_expr   := NOT not_expr | "(" or_expr ")" | condition
    condition  := function_call                                   e.g. isOverdue(), childOf("WEB-5")
                | field ( ("=" | "!=" | ">" | ">=" | "<" | "<=" | "~") value
                        | [NOT] IN ( "(" value ("," value)* ")" | function_call )
                        | IS [NOT] (NULL | EMPTY)
                        | BETWEEN value AND value )
    field      := name | cf[ "<uuid>" ]
    value      := "string" | 'string' | number | true | false | function_call

Keywords are case-insensitive. Precedence is NOT, then AND, then OR.
"""

import re
from dataclasses import dataclass

MAX_QUERY_LENGTH = 4000
MAX_DEPTH = 32
MAX_CONDITIONS = 200
MAX_LIST_VALUES = 500

KEYWORDS = {"AND", "OR", "NOT", "IN", "IS", "NULL", "EMPTY", "BETWEEN", "TRUE", "FALSE"}
COMPARISONS = {"=", "!=", ">", ">=", "<", "<=", "~"}


class PQLError(ValueError):
    """A query that can't be parsed or applied. `message` is written for the caller to fix the query."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Token:
    kind: str  # string, number, name, op, (, ), ",", [, ], end
    value: object
    position: int


@dataclass(frozen=True)
class Literal:
    value: object  # str, int, float or bool
    position: int


@dataclass(frozen=True)
class Call:
    name: str
    args: tuple
    position: int


@dataclass(frozen=True)
class Condition:
    field: str
    operator: str  # a comparison, "in", "not in", "is null", "is not null", "is empty", "is not empty", "between"
    values: tuple
    position: int


@dataclass(frozen=True)
class Predicate:
    call: Call


@dataclass(frozen=True)
class Not:
    operand: object


@dataclass(frozen=True)
class And:
    operands: tuple


@dataclass(frozen=True)
class Or:
    operands: tuple


TOKEN_PATTERN = re.compile(
    r"""
    (?P<space>\s+)
  | (?P<string>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
  | (?P<number>-?\d+(?:\.\d+)?(?![A-Za-z_]))
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op>!=|>=|<=|=|>|<|~)
  | (?P<punct>[(),\[\]])
    """,
    re.VERBOSE,
)


def tokenize(text):
    tokens = []
    position = 0
    while position < len(text):
        match = TOKEN_PATTERN.match(text, position)
        if not match:
            raise PQLError(f"Unexpected character {text[position]!r} at position {position}.")
        kind = match.lastgroup
        raw = match.group()
        if kind == "string":
            tokens.append(Token("string", re.sub(r"\\(.)", r"\1", raw[1:-1]), position))
        elif kind == "number":
            tokens.append(Token("number", float(raw) if "." in raw else int(raw), position))
        elif kind == "name":
            tokens.append(Token("name", raw, position))
        elif kind in ("op", "punct"):
            tokens.append(Token(raw if kind == "punct" else "op", raw, position))
        position = match.end()
    tokens.append(Token("end", None, len(text)))
    return tokens


class Parser:
    def __init__(self, text):
        if len(text) > MAX_QUERY_LENGTH:
            raise PQLError(f"The query is longer than {MAX_QUERY_LENGTH} characters.")
        self.tokens = tokenize(text)
        self.index = 0
        self.depth = 0
        self.conditions = 0

    # Token helpers

    @property
    def token(self):
        return self.tokens[self.index]

    def peek(self, offset=1):
        return self.tokens[min(self.index + offset, len(self.tokens) - 1)]

    def advance(self):
        token = self.token
        self.index += 1
        return token

    def is_keyword(self, word, token=None):
        token = token or self.token
        return token.kind == "name" and token.value.upper() == word

    def expect(self, kind, description):
        if self.token.kind != kind:
            self.fail(f"Expected {description}")
        return self.advance()

    def fail(self, message, token=None):
        token = token or self.token
        found = "the end of the query" if token.kind == "end" else repr(str(token.value))
        raise PQLError(f"{message} at position {token.position}, found {found}.")

    # Grammar

    def parse(self):
        if self.token.kind == "end":
            raise PQLError("The query is empty.")
        node = self.or_expr()
        if self.token.kind != "end":
            self.fail("Expected AND, OR or the end of the query")
        return node

    def nested(self, parse):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise PQLError(f"The query nests deeper than {MAX_DEPTH} levels.")
        try:
            return parse()
        finally:
            self.depth -= 1

    def or_expr(self):
        operands = [self.and_expr()]
        while self.is_keyword("OR"):
            self.advance()
            operands.append(self.and_expr())
        return operands[0] if len(operands) == 1 else Or(tuple(operands))

    def and_expr(self):
        operands = [self.not_expr()]
        while self.is_keyword("AND"):
            self.advance()
            operands.append(self.not_expr())
        return operands[0] if len(operands) == 1 else And(tuple(operands))

    def not_expr(self):
        if self.is_keyword("NOT"):
            self.advance()
            return Not(self.nested(self.not_expr))
        if self.token.kind == "(":
            self.advance()
            node = self.nested(self.or_expr)
            self.expect(")", "')'")
            return node
        return self.condition()

    def condition(self):
        self.conditions += 1
        if self.conditions > MAX_CONDITIONS:
            raise PQLError(f"The query has more than {MAX_CONDITIONS} conditions.")
        token = self.token
        if token.kind != "name" or token.value.upper() in KEYWORDS:
            self.fail("Expected a field or a function such as isOverdue()")
        if self.peek().kind == "(":
            return Predicate(self.call())

        field = self.advance().value
        if field == "cf" and self.token.kind == "[":
            self.advance()
            key = self.expect("string", 'a quoted property id, as in cf["<uuid>"]').value
            self.expect("]", "']'")
            field = f'cf["{key}"]'

        token = self.token
        if token.kind == "op":
            self.advance()
            return Condition(field, token.value, (self.value(),), token.position)
        if self.is_keyword("NOT") and self.is_keyword("IN", self.peek()):
            self.advance()
            self.advance()
            return Condition(field, "not in", self.in_values(), token.position)
        if self.is_keyword("IN"):
            self.advance()
            return Condition(field, "in", self.in_values(), token.position)
        if self.is_keyword("IS"):
            self.advance()
            negated = self.is_keyword("NOT")
            if negated:
                self.advance()
            if not (self.is_keyword("NULL") or self.is_keyword("EMPTY")):
                self.fail("Expected NULL or EMPTY after IS")
            kind = self.advance().value.lower()
            return Condition(field, f"is {'not ' if negated else ''}{kind}", (), token.position)
        if self.is_keyword("BETWEEN"):
            self.advance()
            low = self.value()
            if not self.is_keyword("AND"):
                self.fail("Expected AND between the two BETWEEN values")
            self.advance()
            return Condition(field, "between", (low, self.value()), token.position)
        self.fail(f"Expected an operator after {field} (=, !=, >, >=, <, <=, ~, IN, NOT IN, IS, BETWEEN)")

    def in_values(self):
        if self.token.kind == "name" and self.peek().kind == "(":
            return (self.call(),)
        self.expect("(", "'(' to start the IN list")
        values = [self.value()]
        while self.token.kind == ",":
            self.advance()
            values.append(self.value())
            if len(values) > MAX_LIST_VALUES:
                raise PQLError(f"An IN list can hold at most {MAX_LIST_VALUES} values.")
        self.expect(")", "')' to end the IN list")
        return tuple(values)

    def value(self):
        token = self.token
        if token.kind in ("string", "number"):
            self.advance()
            return Literal(token.value, token.position)
        if self.is_keyword("TRUE") or self.is_keyword("FALSE"):
            self.advance()
            return Literal(token.value.upper() == "TRUE", token.position)
        if token.kind == "name" and self.peek().kind == "(":
            return self.call()
        if self.is_keyword("NULL"):
            self.fail("Use IS NULL or IS NOT NULL to test for no value")
        if token.kind == "name":
            self.fail('Expected a value. Put text in double quotes, as in priority = "high"')
        self.fail("Expected a value")

    def call(self):
        name = self.advance()
        self.expect("(", "'('")
        args = []
        if self.token.kind != ")":
            args.append(self.value())
            while self.token.kind == ",":
                self.advance()
                args.append(self.value())
        self.expect(")", f"')' to close {name.value}(")
        return Call(name.value, tuple(args), name.position)


def parse(text):
    """Parses a PQL string into a syntax tree, or raises PQLError."""
    return Parser(text).parse()
