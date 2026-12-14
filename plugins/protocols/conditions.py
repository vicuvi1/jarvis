"""Conditions in protocols: "len(events) == 0", "contains(mail, 'deadline') and not late".

A tiny language on purpose: names (the protocol's variables), numbers, strings, True/False/None,
== != < > <= >=, and/or/not, and two functions, len() and contains(). Read with Python's ast
module and walked by hand: never eval, no attributes, no other calls, no arithmetic.
"""
import ast

LONGEST = 300
FUNCTIONS = {"len", "contains"}
COMPARE = {ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b,
           ast.Lt: lambda a, b: a < b, ast.Gt: lambda a, b: a > b,
           ast.LtE: lambda a, b: a <= b, ast.GtE: lambda a, b: a >= b}


class ConditionError(Exception):
    """The condition can't be read or can't be checked; the message says why in plain words."""


def parse(text: str) -> ast.Expression:
    """The condition as a tree, checked. ConditionError when it uses anything not allowed."""
    if not isinstance(text, str) or not text.strip():
        raise ConditionError("The condition is empty.")
    if len(text) > LONGEST:
        raise ConditionError("The condition is too long.")
    try:
        tree = ast.parse(text.strip(), mode="eval")
    except SyntaxError:
        raise ConditionError(f"I can't read the condition “{text}”.") from None
    for node in ast.walk(tree):
        check_node(node)
    return tree


def check_node(node: ast.AST):
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS or node.keywords:
            raise ConditionError("Only len() and contains() can be used in a condition.")
        wanted = 1 if node.func.id == "len" else 2
        if len(node.args) != wanted:
            raise ConditionError(f"{node.func.id}() takes {wanted} value{'s' * (wanted > 1)}.")
    elif isinstance(node, ast.Name):
        if node.id.startswith("_"):
            raise ConditionError("Names can't start with _.")
    elif isinstance(node, ast.Constant):
        if not isinstance(node.value, str | int | float | bool | type(None)):
            raise ConditionError("Only numbers and text can be written in a condition.")
    elif isinstance(node, ast.Compare):
        if not all(type(op) in COMPARE for op in node.ops):
            raise ConditionError("Compare with == != < > <= >= only.")
    elif not isinstance(node, ast.Expression | ast.BoolOp | ast.And | ast.Or | ast.UnaryOp
                        | ast.Not | ast.Load | ast.cmpop):
        raise ConditionError("A condition can only compare values, with and, or, not.")
    if isinstance(node, ast.UnaryOp) and not isinstance(node.op, ast.Not):
        raise ConditionError("A condition can only compare values, with and, or, not.")


def names_in(text: str) -> set[str]:
    """The variables a condition reads (not the two functions)."""
    tree = parse(text)
    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    return {node.id for node in ast.walk(tree)
            if isinstance(node, ast.Name) and id(node) not in called}


def check(text: str, values: dict) -> bool:
    """Whether the condition holds for these values. A name that has no value is None."""
    return bool(value_of(parse(text).body, values))


def value_of(node: ast.AST, values: dict):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return values.get(node.id)
    if isinstance(node, ast.BoolOp):
        results = (bool(value_of(part, values)) for part in node.values)
        return all(results) if isinstance(node.op, ast.And) else any(results)
    if isinstance(node, ast.UnaryOp):
        return not value_of(node.operand, values)
    if isinstance(node, ast.Compare):
        left = value_of(node.left, values)
        for op, right_node in zip(node.ops, node.comparators, strict=True):
            right = value_of(right_node, values)
            try:
                if not COMPARE[type(op)](left, right):
                    return False
            except TypeError:
                raise ConditionError("A number is compared with text.") from None
            left = right
        return True
    if isinstance(node, ast.Call):
        args = [value_of(arg, values) for arg in node.args]
        if node.func.id == "len":
            return len(args[0]) if isinstance(args[0], str | list | dict) else 0
        return contains(*args)
    raise ConditionError("A condition can only compare values.")


def contains(whole, part) -> bool:
    """Text inside text (any case), or an item in a list."""
    if isinstance(whole, list):
        return any(contains(item, part) if isinstance(item, str) else item == part
                   for item in whole)
    if isinstance(whole, dict):
        return part in whole
    return str(part).lower() in str(whole if whole is not None else "").lower()
