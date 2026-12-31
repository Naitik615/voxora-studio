"""Disposable macOS geometry interpreter. Input never reaches Python eval or exec."""

import ast
import ctypes
import json
import math
import operator
import resource
import socket
import sys

OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
}
MATH = {f: getattr(math, f) for f in ("sin", "cos", "sqrt", "radians", "atan2")}
MATH.update(abs=abs, min=min, max=max)


def isolate(cpu=2):
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    lib = ctypes.CDLL("/usr/lib/libsandbox.dylib")
    err = ctypes.c_char_p()
    if lib.sandbox_init(b"(version 1)(deny default)", 0, ctypes.byref(err)):
        raise SystemExit(70)
    for probe in (
        lambda: open("/etc/hosts"),
        lambda: socket.socket().connect(("127.0.0.1", 1)),
    ):
        try:
            probe()
        except PermissionError:
            continue
        raise SystemExit(70)


class Program:
    def __init__(self):
        self.env = {"pi": math.pi}
        self.parts = []
        self.remaining = 20000

    def tick(self):
        self.remaining -= 1
        if (
            self.remaining < 0
            or resource.getrusage(resource.RUSAGE_SELF).ru_maxrss > 96 * 1024**2
        ):
            raise ValueError("Program budget exceeded")

    def number(self, x):
        self.tick()
        if isinstance(x, ast.Constant) and type(x.value) in (int, float):
            v = x.value
        elif isinstance(x, ast.Name) and x.id in self.env:
            v = self.env[x.id]
        elif isinstance(x, ast.UnaryOp) and isinstance(x.op, ast.USub):
            v = -self.number(x.operand)
        elif isinstance(x, ast.BinOp) and type(x.op) in OPS:
            v = OPS[type(x.op)](self.number(x.left), self.number(x.right))
        elif (
            isinstance(x, ast.Call)
            and isinstance(x.func, ast.Name)
            and x.func.id in MATH
            and not x.keywords
        ):
            v = MATH[x.func.id](*(self.number(a) for a in x.args))
        else:
            raise ValueError(
                "Use only numeric expressions and supported math functions"
            )
        if not -100000 <= v <= 100000:
            raise ValueError("Numeric limit")
        return v

    def value(self, x, depth=0):
        if isinstance(x, (ast.Tuple, ast.List)):
            if depth >= 2 or len(x.elts) > 32:
                raise ValueError("Vector limit")
            return [self.value(a, depth + 1) for a in x.elts]
        if (
            isinstance(x, ast.Constant)
            and type(x.value) in (bool, str)
            and len(str(x.value)) <= 16
        ):
            return x.value
        return self.number(x)

    def block(self, stmts, depth=0):
        for s in stmts:
            self.tick()
            if (
                isinstance(s, ast.Assign)
                and len(s.targets) == 1
                and isinstance(s.targets[0], ast.Name)
            ):
                self.env[s.targets[0].id] = self.number(s.value)
            elif (
                isinstance(s, ast.For)
                and isinstance(s.target, ast.Name)
                and not s.orelse
                and depth < 2
            ):
                r = s.iter
                if not (
                    isinstance(r, ast.Call)
                    and isinstance(r.func, ast.Name)
                    and r.func.id == "range"
                    and len(r.args) == 1
                    and not r.keywords
                ):
                    raise ValueError("Use range(n)")
                n = self.number(r.args[0])
                if type(n) is not int or not 1 <= n <= 60:
                    raise ValueError("Loop limit")
                for i in range(n):
                    self.env[s.target.id] = i
                    self.block(s.body, depth + 1)
            elif isinstance(s, ast.Expr) and isinstance(s.value, ast.Call):
                call = s.value
                if not (
                    isinstance(call.func, ast.Name)
                    and call.func.id == "part"
                    and not call.args
                    and len(call.keywords) <= 16
                    and len(self.parts) < 60
                ):
                    raise ValueError("Use at most 60 part calls with named fields")
                row = {}
                for k in call.keywords:
                    if not k.arg or k.arg in row or len(k.arg) > 12:
                        raise ValueError("Invalid field")
                    row[k.arg] = self.value(k.value)
                self.parts.append(row)
            else:
                raise ValueError("Only numeric assignment, for and part are supported")


if __name__ == "__main__":
    isolate()
    try:
        src = sys.stdin.buffer.read(16385)
        if len(src) > 16384:
            raise ValueError("Program too long")
        tree = ast.parse(src.decode("utf8"))
        p = Program()
        p.block(tree.body)
        out = json.dumps(p.parts, allow_nan=False)
        if len(out) > 65536:
            raise ValueError("Output limit")
        print(out)
    except (Exception, MemoryError):
        sys.exit(65)
