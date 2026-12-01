"""Translate a small, typed Python AST to a Rust/PyO3 extension."""

import ast
from array import array
from dataclasses import dataclass
import inspect
import math
import sys
import textwrap
from types import CodeType, FunctionType


class Unsupported(ValueError):
    """A function uses Python semantics beyond the native subset."""


INT, FLOAT, BOOL = "i64", "f64", "bool"
CHAR, TEXT = "u32", "Vec<u32>"
SCALARS = {"int": INT, "float": FLOAT, "bool": BOOL}
VECTORS = {"Vec<i64>": INT, "Vec<f64>": FLOAT}
SEQUENCES = {**VECTORS, TEXT: CHAR}
READERS = {
    INT: "rf::read_int",
    FLOAT: "rf::read_float",
    BOOL: "rf::read_bool",
    "Vec<i64>": "rf::read_ints",
    "Vec<f64>": "rf::read_floats",
    TEXT: "read_text",
}
BUILTINS = dict(len=len, range=range, abs=abs, min=min, max=max, pow=pow, array=array)
SQRT = math.sqrt


@dataclass(frozen=True)
class Program:
    ast_key: str
    rust: str
    names: frozenset[str]
    array_output: bool

    def bindings_match(self, function):
        namespace = function.__globals__
        for name in self.names:
            if name == "math":
                if namespace.get("math") is not math or math.sqrt is not SQRT:
                    return False
            elif namespace.get(name, function.__builtins__.get(name)) is not BUILTINS[name]:
                return False
        return True


@dataclass(frozen=True)
class Value:
    code: str
    kind: str


def _rust_tuple(items):
    return f"({', '.join(items)},)"


def _annotation(node, *, returns=False, parameter=False):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        node = ast.parse(node.value, mode="eval").body
    if isinstance(node, ast.Name) and node.id in SCALARS:
        return SCALARS[node.id]
    if isinstance(node, ast.Name) and node.id == "str":
        if parameter:
            return TEXT
        raise Unsupported("str is only supported as an input annotation")
    if returns and isinstance(node, ast.Name) and node.id == "array":
        return "array"
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
        if node.value.id == "list":
            item = _annotation(node.slice)
            if item in (INT, FLOAT):
                return f"Vec<{item}>"
        if returns and node.value.id == "tuple":
            items = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
            if 1 <= len(items) <= 12 and all(isinstance(item, ast.Name) and item.id in SCALARS for item in items):
                return _rust_tuple(SCALARS[item.id] for item in items)
            raise Unsupported("tuple returns require 1 to 12 scalar annotations")
    raise Unsupported("annotations must be int, float, bool, list[int], or list[float]")


def _require(value, kind):
    if value.kind != kind:
        raise Unsupported(f"expected {kind}, found {value.kind}")
    return value.code


def _truth(value):
    if value.kind == BOOL:
        return value.code
    if value.kind == INT:
        return f"({value.code} != 0)"
    if value.kind == FLOAT:
        return f"({value.code} != 0.0)"
    raise Unsupported("expected a scalar condition")


def _float(value):
    if value.kind == FLOAT:
        return value.code
    if value.kind == INT:
        return f"({value.code} as f64)"
    raise Unsupported("expected a number")


def _binary(operator, a, b):
    kind = FLOAT if FLOAT in (a.kind, b.kind) else INT
    if kind == FLOAT:
        left, right = _float(a), _float(b)
    else:
        left, right = _require(a, INT), _require(b, INT)

    if isinstance(operator, ast.Div):
        if kind == INT:
            return Value(f"rf::div_int({left}, {right})?", FLOAT)
        return Value(f"rf::div_float({left}, {right})?", FLOAT)

    if isinstance(operator, ast.Pow):
        helper = "pow_float" if kind == FLOAT else "pow_int"
        return Value(f"rf::{helper}({left}, {right})?", kind)

    if isinstance(operator, (ast.FloorDiv, ast.Mod)) and kind == INT:
        part = 0 if isinstance(operator, ast.FloorDiv) else 1
        return Value(f"rf::divmod({left}, {right})?.{part}", INT)

    arithmetic = {
        ast.Add: ("+", "checked_add"),
        ast.Sub: ("-", "checked_sub"),
        ast.Mult: ("*", "checked_mul"),
    }
    if type(operator) not in arithmetic:
        raise Unsupported(f"arithmetic operation {type(operator).__name__} on {kind}")
    symbol, checked = arithmetic[type(operator)]
    if kind == INT:
        return Value(f"({left}).{checked}({right})?", INT)
    return Value(f"({left} {symbol} {right})", FLOAT)


def _comparison(operator, a, b):
    symbols = {
        ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=",
        ast.Gt: ">", ast.GtE: ">=",
    }
    if type(operator) not in symbols:
        raise Unsupported("unsupported comparison")
    symbol = symbols[type(operator)]
    if a.kind == b.kind and a.kind not in VECTORS:
        return Value(f"({a.code} {symbol} {b.code})", BOOL)
    if {a.kind, b.kind} == {INT, FLOAT}:
        # A direct cast would change comparisons near the limits of f64 precision.
        left = f"rf::exact_float({a.code})?" if a.kind == INT else a.code
        right = f"rf::exact_float({b.code})?" if b.kind == INT else b.code
        return Value(f"({left} {symbol} {right})", BOOL)
    raise Unsupported("comparison of these types")


class Compiler:
    def __init__(self, node, local_names):
        self.node = node
        self.local_names = local_names
        self.values = {}
        self.parameters = []
        self.names = set()
        output = _annotation(node.returns, returns=True)
        self.array_output = output == "array"
        self.output = f"Vec<{FLOAT}>" if self.array_output else output
        self.loop_number = 0

        args = node.args
        if args.vararg or args.kwarg:
            raise Unsupported("variadic parameters")
        for argument in (*args.posonlyargs, *args.args, *args.kwonlyargs):
            self.parameters.append(self.bind(argument.arg, _annotation(argument.annotation, parameter=True)))

    def bind(self, name, kind):
        value = self.values.get(name)
        if value is None:
            value = Value(f"v{len(self.values)}", kind)
            self.values[name] = value
        _require(value, kind)
        return value

    def reference(self, name):
        if name not in self.values:
            raise Unsupported(f"unknown variable {name!r}")
        return self.values[name]

    def builtin(self, name):
        if name in self.local_names or name not in BUILTINS:
            raise Unsupported(f"call to {name!r}")
        self.names.add(name)

    def indexed(self, node):
        vector = self.expression(node.value)
        if vector.kind not in SEQUENCES:
            raise Unsupported("indexing requires a typed list or string")
        return vector, _require(self.expression(node.slice), INT)

    def expression(self, node):
        match node:
            case ast.Constant(value=value) if type(value) is bool:
                return Value("true" if value else "false", BOOL)
            case ast.Constant(value=value) if type(value) is int and -(2**63) <= value < 2**63:
                return Value(f"{value}i64", INT)
            case ast.Constant(value=value) if type(value) is float and math.isfinite(value):
                return Value(f"{value!r}f64", FLOAT)
            case ast.Constant(value=value) if isinstance(value, str) and len(value) == 1:
                return Value(f"{ord(value)}u32", CHAR)
            case ast.Name(id=name):
                return self.reference(name)
            case ast.Subscript():
                vector, index = self.indexed(node)
                return Value(f"rf::get(&{vector.code}, {index})?", SEQUENCES[vector.kind])
            case ast.BinOp(left=left, op=op, right=right):
                return _binary(op, self.expression(left), self.expression(right))
            case ast.UnaryOp(op=ast.Not(), operand=operand):
                return Value(f"!({_truth(self.expression(operand))})", BOOL)
            case ast.UnaryOp(op=ast.USub(), operand=ast.Constant(value=9223372036854775808)):
                if type(node.operand.value) is int:
                    return Value("i64::MIN", INT)
                return self.negate(self.expression(node.operand))
            case ast.UnaryOp(op=ast.USub(), operand=operand):
                return self.negate(self.expression(operand))
            case ast.UnaryOp(op=ast.UAdd(), operand=operand):
                value = self.expression(operand)
                if value.kind in (INT, FLOAT):
                    return value
            case ast.Compare(
                left=left, ops=[op], comparators=[ast.Constant(value=text)]
            ) if isinstance(op, (ast.In, ast.NotIn)) and isinstance(text, str):
                char = _require(self.expression(left), CHAR)
                # The empty literal still evaluates the left side, which may fail an index check.
                pattern = " | ".join(f"{ord(item)}u32" for item in dict.fromkeys(text)) or "_ if false"
                prefix = "!" if isinstance(op, ast.NotIn) else ""
                return Value(f"{prefix}matches!({char}, {pattern})", BOOL)
            case ast.Compare(left=left, ops=[op], comparators=[right]):
                return _comparison(op, self.expression(left), self.expression(right))
            case ast.BoolOp(op=op, values=values):
                operator = " && " if isinstance(op, ast.And) else " || "
                parts = [_require(self.expression(part), BOOL) for part in values]
                return Value(f"({operator.join(parts)})", BOOL)
            case ast.IfExp(test=test, body=body, orelse=otherwise):
                left, right = self.expression(body), self.expression(otherwise)
                if left.kind in SEQUENCES:
                    raise Unsupported("conditional sequence expressions")
                condition = _truth(self.expression(test))
                return Value(f"(if {condition} {{ {left.code} }} else {{ {_require(right, left.kind)} }})", left.kind)
            case ast.Call(func=func, args=args, keywords=[]):
                return self.call(func, [self.expression(arg) for arg in args])
        kind = type(node).__name__
        raise Unsupported(f"expression {kind} on line {getattr(node, 'lineno', '?')}")

    @staticmethod
    def negate(value):
        if value.kind == FLOAT:
            return Value(f"(-({value.code}))", FLOAT)
        return Value(f"({_require(value, INT)}).checked_neg()?", INT)

    def call(self, func, args):
        match func:
            case ast.Attribute(value=ast.Name(id="math"), attr="sqrt") if len(args) == 1:
                if "math" in self.local_names:
                    raise Unsupported("math is shadowed by a local variable")
                self.names.add("math")
                return Value(f"rf::sqrt({_float(args[0])})?", FLOAT)
            case ast.Name(id=name):
                self.builtin(name)
                if name == "len" and len(args) == 1 and args[0].kind in SEQUENCES:
                    return Value(f"({args[0].code}.len() as i64)", INT)
                if name == "abs" and len(args) == 1:
                    arg = args[0]
                    if arg.kind == FLOAT:
                        return Value(f"({arg.code}).abs()", FLOAT)
                    return Value(f"({_require(arg, INT)}).checked_abs()?", INT)
                if name in ("min", "max") and len(args) >= 2 and args[0].kind not in SEQUENCES:
                    kind = args[0].kind
                    code = args[0].code
                    for arg in args[1:]:
                        code = f"rf::{name}({code}, {_require(arg, kind)})"
                    return Value(code, kind)
                if name == "pow" and len(args) == 2:
                    return _binary(ast.Pow(), *args)
        raise Unsupported("unsupported call")

    def assign(self, target, value):
        match target:
            case ast.Name(id=name):
                if value.kind in SEQUENCES:
                    raise Unsupported("sequence assignments require an annotated empty list")
                variable = self.bind(name, value.kind)
                return f"{variable.code} = {value.code};"
            case ast.Subscript():
                vector, index = self.indexed(target)
                self.mutable_vector(vector)
                rhs = _require(value, VECTORS[vector.kind])
                return f"{{ let rhs = {rhs}; let index = {index}; *rf::at_mut(&mut {vector.code}, index)? = rhs; }}"
        raise Unsupported("unsupported assignment target")

    def mutable_vector(self, value):
        if value.kind not in VECTORS or value in self.parameters:
            raise Unsupported("only locally allocated vectors can be mutated")

    def tuple_assignment(self, targets, items):
        if len(targets) != len(items) or not items:
            raise Unsupported("tuple assignment requires matching nonempty sides")
        values = [self.expression(item) for item in items]
        if any(value.kind in VECTORS for value in values):
            if not all(isinstance(target, ast.Name) for target in targets):
                raise Unsupported("lists in tuple assignment must be local variables")
            variables = [self.reference(target.id) for target in targets]
            if len(set(variables)) != len(values) or set(variables) != set(values):
                raise Unsupported("tuple assignment may only rearrange distinct local lists")
            for variable in variables:
                self.mutable_vector(variable)
            left = ", ".join(variable.code for variable in variables)
            right = ", ".join(_require(value, variable.kind) for variable, value in zip(variables, values))
            return f"({left},) = ({right},);"

        # Evaluate every right-hand expression before assigning targets from left to right.
        temporaries = [Value(f"item{i}", value.kind) for i, value in enumerate(values)]
        reads = [f"let {temp.code} = {value.code};" for temp, value in zip(temporaries, values)]
        writes = [self.assign(target, temp) for target, temp in zip(targets, temporaries)]
        return "{ " + " ".join(reads + writes) + " }"

    def for_loop(self, target, args, body, depth):
        self.builtin("range")
        values = [_require(self.expression(arg), INT) for arg in args]
        if len(values) == 1:
            values.insert(0, "0i64")
        iterator = (
            f"({values[0]})..({values[1]})" if len(values) == 2
            else f"rf::Range::new({', '.join(values)})?"
        )
        variable = self.bind(target, INT).code
        index = f"index{self.loop_number}"
        self.loop_number += 1
        return (
            f"for {index} in {iterator} {{\n"
            f"{'    ' * (depth + 1)}{variable} = {index};\n{self.block(body, depth + 1)}\n"
            f"{'    ' * depth}}}"
        )

    def sequence_loop(self, target, source, body, depth):
        vector = self.reference(source)
        if vector.kind not in SEQUENCES:
            raise Unsupported("direct iteration requires a typed list or string")
        variable = self.bind(target, SEQUENCES[vector.kind]).code
        number = self.loop_number
        self.loop_number += 1
        item = f"item{number}"
        indent = "    " * depth
        if vector in self.parameters:
            return (
                f"for {item} in {vector.code}.iter().copied() {{\n"
                f"{indent}    {variable} = {item};\n{self.block(body, depth + 1)}\n{indent}}}"
            )

        if any(isinstance(node, ast.Name) and node.id == source and isinstance(node.ctx, ast.Store)
               for statement in body for node in ast.walk(statement)):
            raise Unsupported("the iterated list is rebound inside the loop")
        # Python list iterators see appended items. Recheck the length each time,
        # and advance before the body so continue cannot skip the increment.
        cursor = f"cursor{number}"
        return (
            f"{{\n{indent}    let mut {cursor} = 0usize;\n"
            f"{indent}    while let Some({item}) = {vector.code}.get({cursor}).copied() {{\n"
            f"{indent}        {cursor} += 1;\n{indent}        {variable} = {item};\n"
            f"{self.block(body, depth + 2)}\n{indent}    }}\n{indent}}}"
        )

    def return_value(self, expr):
        if self.array_output:
            match expr:
                case ast.Call(func=ast.Name(id="array"), args=[ast.Constant(value="d"), values], keywords=[]):
                    self.builtin("array")
                    return _require(self.expression(values), self.output)
                case _:
                    raise Unsupported("array returns require array('d', values)")
        if isinstance(expr, ast.Tuple) and expr.elts:
            values = [self.expression(item) for item in expr.elts]
            value = Value(_rust_tuple(item.code for item in values), _rust_tuple(item.kind for item in values))
        else:
            value = self.expression(expr)
            if value in self.parameters and value.kind in VECTORS:
                raise Unsupported("return a new list")
        return _require(value, self.output)

    def statement(self, node, depth):
        indent = "    " * depth
        match node:
            case ast.Return(value=expr) if expr is not None:
                return f"return Some({self.return_value(expr)});"
            case ast.Assign(targets=[ast.Tuple(elts=targets)], value=ast.Tuple(elts=items)):
                return self.tuple_assignment(targets, items)
            case ast.Assign(targets=[target], value=expr):
                return self.assign(target, self.expression(expr))
            case ast.AnnAssign(target=ast.Name(id=name), annotation=annotation, value=expr) if expr is not None:
                kind = _annotation(annotation)
                if kind in VECTORS and isinstance(expr, ast.List) and not expr.elts:
                    variable = self.bind(name, kind)
                    self.mutable_vector(variable)
                    return f"{variable.code} = Vec::new();"
                value = self.expression(expr)
                _require(value, kind)
                return self.assign(node.target, value)
            case ast.AugAssign(target=ast.Name(id=name), op=op, value=expr):
                result = _binary(op, self.reference(name), self.expression(expr))
                return self.assign(node.target, result)
            case ast.AugAssign(target=ast.Subscript() as target, op=op, value=expr):
                # v[i] op= x reads v[i], applies the operator, and stores the result.
                vector, index = self.indexed(target)
                self.mutable_vector(vector)
                current = Value(f"rf::get(&{vector.code}, {index})?", VECTORS[vector.kind])
                return self.assign(target, _binary(op, current, self.expression(expr)))
            case ast.Expr(value=ast.Call(
                func=ast.Attribute(value=ast.Name(id=name), attr="append"), args=[expr], keywords=[]
            )):
                vector = self.reference(name)
                self.mutable_vector(vector)
                return f"{vector.code}.push({_require(self.expression(expr), VECTORS[vector.kind])});"
            case ast.For(
                target=ast.Name(id=target),
                iter=ast.Call(func=ast.Name(id="range"), args=args, keywords=[]), body=body, orelse=[]
            ) if 1 <= len(args) <= 3:
                return self.for_loop(target, args, body, depth)
            case ast.For(target=ast.Name(id=target), iter=ast.Name(id=source), body=body, orelse=[]):
                return self.sequence_loop(target, source, body, depth)
            case ast.While(test=test, body=body, orelse=[]):
                condition = _truth(self.expression(test))
                return f"while {condition} {{\n{self.block(body, depth + 1)}\n{indent}}}"
            case ast.If(test=test, body=body, orelse=otherwise):
                condition = _truth(self.expression(test))
                code = f"if {condition} {{\n{self.block(body, depth + 1)}\n{indent}}}"
                if otherwise:
                    code += f" else {{\n{self.block(otherwise, depth + 1)}\n{indent}}}"
                return code
            case ast.Pass():
                return ""
            case ast.Break():
                return "break;"
            case ast.Continue():
                return "continue;"
        raise Unsupported(f"statement {type(node).__name__} on line {node.lineno}")

    def block(self, nodes, depth):
        indent = "    " * depth
        return "\n".join(indent + self.statement(node, depth) for node in nodes)

    def compile(self):
        body = self.node.body
        if ast.get_docstring(self.node, clean=False) is not None:
            body = body[1:]
        statements = self.block(body, 1)
        bindings = [f"{value.code}: {value.kind}" for value in self.parameters]
        arguments = ", ".join("mut " + binding for binding in bindings)
        declarations = "\n".join(
            f"    let mut {value.code}: {value.kind};"
            for value in self.values.values()
            if value not in self.parameters
        )
        py_args = [f"p{i}: &Bound<'_, PyAny>" for i, _ in enumerate(self.parameters)]
        conversions = ", ".join(
            f"{READERS[value.kind]}(p{i})?" for i, value in enumerate(self.parameters)
        )
        text_reader = ""
        if any(value.kind == TEXT for value in self.parameters):
            text_reader = """
fn read_text(value: &Bound<'_, PyAny>) -> PyResult<Vec<u32>> {
    use pyo3::types::{PyString, PyStringMethods};
    let text = value.cast_exact::<PyString>()?.to_str()?;
    Ok(text.chars().map(u32::from).collect())
}
"""
        checked_call = f'kernel({conversions}).ok_or_else(|| PyValueError::new_err("operation outside the native contract"))'
        result_type = self.output
        result_code = checked_call
        if self.array_output:
            py_args.insert(0, "py: Python<'_>")
            result_type = "Py<pyo3::types::PyBytes>"
            result_code = f"""let values = {checked_call}?;
    pyo3::types::PyBytes::new_with(py, std::mem::size_of_val(values.as_slice()), |bytes| {{
        for (chunk, value) in bytes.chunks_exact_mut(std::mem::size_of::<f64>()).zip(values) {{
            chunk.copy_from_slice(&value.to_ne_bytes());
        }}
        Ok(())
    }}).map(Bound::unbind)"""
        return f"""{text_reader}
fn kernel({arguments}) -> Option<{self.output}> {{
{declarations}
{statements}
    None
}}

#[pyfunction]
fn run({', '.join(py_args)}) -> PyResult<{result_type}> {{
    {result_code}
}}

#[pymodule]
fn RUSTFY_MODULE(module: &Bound<'_, PyModule>) -> PyResult<()> {{
    module.add_function(wrap_pyfunction!(run, module)?)
}}
"""


def _find_code(module_code, active):
    for value in module_code.co_consts:
        if not isinstance(value, CodeType):
            continue
        if value.co_name == active.co_name and value.co_firstlineno == active.co_firstlineno:
            return value
        nested = _find_code(value, active)
        if nested is not None:
            return nested
    return None


def compile_function(function):
    if not isinstance(function, FunctionType) or function.__closure__:
        raise Unsupported("expected a function without captured variables")
    live_code = function.__code__
    lines, first = inspect.findsource(function)
    source = textwrap.dedent("".join(inspect.getblock(lines[first:])))
    tree = ast.parse(source)
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise Unsupported("expected a synchronous function definition")
    node = tree.body[0]
    node.decorator_list = []

    # Compile the whole source without executing it. Module imports can affect
    # CPython bytecode generation, and the on-disk function may have been edited.
    module = compile("".join(lines), live_code.co_filename, "exec",
                     dont_inherit=True, optimize=sys.flags.optimize)
    if _find_code(module, live_code) != live_code:
        raise Unsupported("source differs from the active Python function")

    compiler = Compiler(node, set(live_code.co_varnames))
    rust = compiler.compile()
    return Program(ast.dump(tree, include_attributes=False), rust, frozenset(compiler.names), compiler.array_output)
