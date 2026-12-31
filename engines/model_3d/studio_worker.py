"""One-shot Mac child. No program is read until isolation succeeds."""

import sys
import json
import os
import resource
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root))
    from engines.model_3d.geometry_worker import isolate
    import math
    import numpy as np
    import scipy
    import scipy.interpolate
    import trimesh

    sys.path.insert(0, str(root / ".local/geometry-libs"))
    import bpy
    import bmesh

    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    isolate(cpu=16)
    resource.setrlimit(resource.RLIMIT_NOFILE, (0, 0))
    rows = []

    def part(**kwargs):
        rows.append(kwargs)

    def mesh(material, obj):
        if isinstance(obj, bpy.types.Object):
            data = obj.data
            data.calc_loop_triangles()
            vs = [list(obj.matrix_world @ v.co) for v in data.vertices]
            fs = [list(t.vertices) for t in data.loop_triangles]
        else:
            vs = obj.vertices.tolist()
            fs = obj.faces.tolist()
        part(op="mesh", material=material, vertices=vs, faces=fs)

    def strut(a, b, r):
        # Return a world-space solid rod for custom frames without deferred imports.
        axis = np.asarray(b, dtype=float) - a
        length = np.linalg.norm(axis)
        if length < 0.001:
            raise ValueError("Zero-length strut")
        w = axis / length
        u = np.cross(w, np.eye(3)[np.argmin(abs(w))])
        u /= np.linalg.norm(u)
        v = np.cross(w, u)
        t = np.arange(16) * math.tau / 16
        ring = r * (np.outer(np.cos(t), u) + np.outer(np.sin(t), v))
        vertices = np.vstack([a + ring, b + ring, a, b])
        faces = []
        for i in range(16):
            j = (i + 1) % 16
            faces.extend(
                [[i, j, 16 + j], [i, 16 + j, 16 + i], [32, j, i], [33, i + 16, j + 16]]
            )
        return trimesh.Trimesh(vertices, faces, process=False)

    context = dict(
        strut=strut,
        part=part,
        mesh=mesh,
        np=np,
        scipy=scipy,
        bpy=bpy,
        bmesh=bmesh,
        trimesh=trimesh,
        tm=trimesh,
        math=math,
    )
    context.update(
        {k: getattr(math, k) for k in ("pi", "sin", "cos", "sqrt", "atan2", "radians")}
    )
    try:
        src = sys.stdin.buffer.read(16385).decode()
        exec(compile(src, "<design>", "exec"), context)
        payload = json.dumps(
            rows, allow_nan=False, default=lambda v: v.tolist()
        ).encode()
        sys.stdout.buffer.write(payload)
        sys.stdout.buffer.flush()
    except BaseException as exc:
        tb = exc.__traceback__
        line = 0
        while tb:
            if tb.tb_frame.f_code.co_filename == "<design>":
                line = tb.tb_lineno
            tb = tb.tb_next
        sys.stdout.buffer.write(json.dumps([type(exc).__name__, line]).encode())
        sys.stdout.buffer.flush()
        os._exit(65)
    os._exit(0)


if __name__ == "__main__":
    main()
