"""
Safe evaluation of the (user configured) condition expressions, instead of Python eval().
Only constants, comparisons, boolean/arithmetic operators and calls of given functions are allowed.
"""
import ast
import operator
from .error import OpenHEMSException


class UnsafeExpressionException(OpenHEMSException):
	"""
	Raised when an expression is not valid or uses something not allowed.
	"""
	def __init__(self, message):
		super().__init__(message)
		self.message = message

_UNARY_OPERATORS = {
	ast.Not: operator.not_, ast.USub: operator.neg, ast.UAdd: operator.pos,
}
_BINARY_OPERATORS = {
	ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
	ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
}
_COMPARE_OPERATORS = {
	ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
	ast.Gt: operator.gt, ast.GtE: operator.ge, ast.In: lambda a, b: a in b,
	ast.NotIn: lambda a, b: a not in b, ast.Is: operator.is_, ast.IsNot: operator.is_not,
}

def _unsupported(node):
	return UnsafeExpressionException(f"Not allowed in an expression : {type(node).__name__}")

def _eval_name(node, names):
	if node.id not in names:
		raise NameError(f"name '{node.id}' is not defined")
	return names[node.id]

def _eval_collection(node, names):
	values = [_eval_node(e, names) for e in node.elts]
	return {ast.List: list, ast.Tuple: tuple, ast.Set: set}[type(node)](values)

def _eval_unary(node, names):
	if type(node.op) not in _UNARY_OPERATORS:
		raise _unsupported(node.op)
	return _UNARY_OPERATORS[type(node.op)](_eval_node(node.operand, names))

def _eval_binary(node, names):
	if type(node.op) not in _BINARY_OPERATORS:
		raise _unsupported(node.op)
	return _BINARY_OPERATORS[type(node.op)](
		_eval_node(node.left, names), _eval_node(node.right, names))

def _eval_boolean(node, names):
	is_and = isinstance(node.op, ast.And)
	value = None
	for operand in node.values:
		value = _eval_node(operand, names)
		if bool(value) != is_and: # Short circuit like Python
			break
	return value

def _eval_compare(node, names):
	left = _eval_node(node.left, names)
	for op, comparator in zip(node.ops, node.comparators):
		if type(op) not in _COMPARE_OPERATORS:
			raise _unsupported(op)
		right = _eval_node(comparator, names)
		if not _COMPARE_OPERATORS[type(op)](left, right):
			return False
		left = right
	return True

def _eval_if(node, names):
	return _eval_node(node.body if _eval_node(node.test, names) else node.orelse, names)

def _eval_call(node, names):
	if not isinstance(node.func, ast.Name) or node.keywords:
		raise _unsupported(node)
	function = _eval_name(node.func, names)
	if not callable(function):
		raise UnsafeExpressionException(f"'{node.func.id}' is not a function.")
	return function(*[_eval_node(a, names) for a in node.args])

_HANDLERS = {
	ast.Expression: lambda node, names: _eval_node(node.body, names),
	ast.Constant: lambda node, names: node.value,
	ast.Name: _eval_name,
	ast.List: _eval_collection, ast.Tuple: _eval_collection, ast.Set: _eval_collection,
	ast.UnaryOp: _eval_unary, ast.BinOp: _eval_binary, ast.BoolOp: _eval_boolean,
	ast.Compare: _eval_compare, ast.IfExp: _eval_if, ast.Call: _eval_call,
}

def _eval_node(node, names:dict):
	handler = _HANDLERS.get(type(node))
	if handler is None:
		raise _unsupported(node)
	return handler(node, names)

def safe_eval(expression:str, names:dict=None):
	"""
	Evaluate a Python-like expression, allowing only constants, comparisons, boolean and
	 arithmetic operators and the calls of functions given in "names".
	:param str expression: Exp: "get_val('sensor.carcharge') < 80 and True"
	:param dict names: Allowed variables and functions by name.
	:raise NameError: if the expression uses an unknown name.
	:raise UnsafeExpressionException: if the expression is not valid or not allowed.
	"""
	try:
		tree = ast.parse(expression.strip(), mode="eval")
	except SyntaxError as e:
		raise UnsafeExpressionException(f"Invalid expression '{expression}' : {e}") from e
	return _eval_node(tree, names or {})
