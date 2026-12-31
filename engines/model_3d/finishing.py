"""Material and milgrain finishing, independent of the arrangement of stones."""

import numpy as np
import trimesh as tm

PALETTE = {
    "nacre": ("#f8db96", 0.37, 0.215),
    "polished": ("#f3c878", 0.96, 0.185),
    "recess": ("#553019", 0.93, 0.32),
}
for i, color in enumerate(
    ("6a5128", "caaa67", "35281a", "8b6329", "e6c986", "3d3732", "87867d", "241913")
):
    PALETTE[f"champagne{i}"] = ("#" + color, 0.88, 0.085)
    v = round(255 * (0.14 + i * 0.11))
    PALETTE[f"crystal{i}"] = ("#" + f"{v:02x}" * 3, 0.80, 0.09)


def finish(objects, metal):
    from .composer import tube

    out = []
    budget = 850
    bead = tm.creation.icosphere(subdivisions=1)
    for idx, (name, m) in enumerate(objects):
        op = m.metadata.get("op")
        if op not in ("gem", "square"):
            out.append(("nacre" if name == "pearl" else name, m))
            continue
        if name in ("amber", "clear"):
            palette = "champagne" if name == "amber" else "crystal"
            tone = (np.arange(len(m.faces)) * 3 + idx) % 8
            for i in range(8):
                chunk = m.submesh([np.where(tone == i)[0]], append=True, repair=False)
                out.append((palette + str(i), chunk))
        else:
            out.append((name, m))
        if not m.metadata.get("milgrain") or budget < 20:
            continue
        hull = m.vertices
        from scipy.spatial import ConvexHull, QhullError

        try:
            pts = hull[ConvexHull(hull[:, :2]).vertices]
        except (ValueError, QhullError):
            continue
        center = m.bounds.mean(0)
        width = min(m.extents[:2])
        if width < 5 or len(pts) < 4:
            continue
        pts = center + (pts - center) * 1.05
        pts[:, 2] = center[2] + m.extents[2] * 0.18
        if op == "gem":
            from scipy.interpolate import CubicSpline

            pts = CubicSpline(
                np.arange(len(pts) + 1), np.vstack([pts, pts[0]]), bc_type="periodic"
            )(np.linspace(0, len(pts), 96, endpoint=False))
        r = min(0.56, width * 0.028)
        out.append(
            ("recess" if metal == "gold" else "silver", tube(pts, r * 1.55, True))
        )
        path = np.vstack([pts, pts[0]])
        lengths = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
        n = min(budget, round(lengths[-1] / (r * 2.25)), 100)
        budget -= n
        samples = np.linspace(0, lengths[-1], n, endpoint=False)
        positions = np.array([np.interp(samples, lengths, col) for col in path.T]).T
        positions[:, 2] += r * 1.32
        vertices = bead.vertices[None, :, :] * r + positions[:, None, :]
        faces = bead.faces[None, :, :] + np.arange(n)[:, None, None] * len(
            bead.vertices
        )
        out.append(
            (
                "polished" if metal == "gold" else "silver",
                tm.Trimesh(
                    vertices.reshape(-1, 3), faces.reshape(-1, 3), process=False
                ),
            )
        )
    return out


def component_fit(objects, landmarks, desc):
    """Match components one-to-one. Interior circle evidence can be incomplete."""
    from scipy.optimize import linear_sum_assignment

    scores = []
    for op, key in (("bead", "outer_arcs"), ("gem", "circular")):
        targets = np.asarray(landmarks[key])
        found = [
            [*m.bounds.mean(0)[:2], max(m.extents[:2])]
            for _, m in objects
            if m.metadata.get("op") == op and max(m.extents[:2]) > 4
        ]
        if not len(targets) or not found:
            continue
        delta = np.asarray(found)[:, None, :] - targets[None, :, :]
        cost = np.linalg.norm(delta[:, :, :2], axis=2) + 0.3 * np.abs(delta[:, :, 2])
        i, j = linear_sum_assignment(cost)
        scores.append(
            float(np.exp(-cost[i, j] / 10).sum() / max(len(found), len(targets)))
        )
    if desc.square_center:
        scores.append(float(any(m.metadata.get("op") == "square" for _, m in objects)))
    if desc.post:
        scores.append(float(any(m.metadata.get("op") == "post" for _, m in objects)))
    if desc.metal in ("gold", "silver", "rose"):
        scores.append(float(any(name == desc.metal for name, _ in objects)))
    return float(np.mean(scores)) if scores else 0.0


def crowded_stones(objects):
    """Count substantial front-view overlap between round stones at similar depths."""
    stones = [mesh for _, mesh in objects if mesh.metadata.get("op") == "gem"]
    count = 0
    for i, stone in enumerate(stones):
        for other in stones[:i]:
            delta = stone.bounds.mean(0) - other.bounds.mean(0)
            if (
                abs(delta[2]) < 0.5 * (stone.extents[2] + other.extents[2])
                and np.linalg.norm(delta[:2])
                < 0.88 * (min(stone.extents[:2]) + min(other.extents[:2])) / 2
            ):
                count += 1
    return count
