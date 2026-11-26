import ast
import math
import operator as op
import re

_BIN = {
    ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv,
    ast.FloorDiv: op.floordiv, ast.Mod: op.mod, ast.Pow: op.pow,
}
_UNARY = {ast.USub: op.neg, ast.UAdd: op.pos}
_FUNCS = {
    "round": round, "min": min, "max": max, "abs": abs, "sum": lambda *a: sum(a),
    "sqrt": math.sqrt, "ceil": math.ceil, "floor": math.floor,
}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("exponent too large")
        return _BIN[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and not node.keywords:
        return _FUNCS[node.func.id](*[_eval(a) for a in node.args])
    raise ValueError(f"unsupported expression element: {ast.dump(node)[:60]}")


def calculate(expression: str) -> str:
    expr = expression.strip().replace("^", "**").replace("×", "*").replace("÷", "/")
    expr = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", expr)  # thousands separators, not argument commas
    # "15% of 200" and "200 * 15%" are what models actually send
    expr = expr.replace("% of", "/100*").replace("%", "/100")
    if len(expr) > 200:
        raise ValueError("expression too long")
    try:
        val = _eval(ast.parse(expr, mode="eval"))
    except ZeroDivisionError:
        raise ValueError("division by zero")
    except SyntaxError:
        raise ValueError(f"could not parse {expression!r}")
    if isinstance(val, float):
        val = round(val, 6)
        if val.is_integer():
            val = int(val)
    return str(val)
