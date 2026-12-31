"""Category-independent image landmarks and geometric constraints in front-view coordinates."""

import numpy as np
from scipy import ndimage as ndi
from scipy.optimize import linear_sum_assignment, least_squares
from skimage import feature, transform
from scipy.signal import find_peaks


def measure(ref):
    rgba = np.asarray(ref.resize((440, 440)))
    rgb = rgba[:, :, :3].astype(float)
    mask = rgba[:, :, 3] > 127
    gray = rgb.mean(axis=2)
    # Measure protrusions by fitting circles to contiguous silhouette arcs.
    ang = np.arange(720) * np.pi / 360
    dist = np.arange(0, 219)[:, None]
    x = np.rint(220 + dist * np.cos(ang)).astype(int)
    y = np.rint(220 - dist * np.sin(ang)).astype(int)
    hull = ndi.gaussian_filter1d(
        (mask[y, x] * dist).max(axis=0).astype(float), 3, mode="wrap"
    )
    peaks = find_peaks(np.tile(hull, 3), distance=20, prominence=9)[0]
    outer = []
    for peak in peaks[(peaks >= 720) & (peaks < 1440)] - 720:
        arc = (peak + np.arange(-18, 19)) % 720
        pts = np.c_[hull[arc] * np.cos(ang[arc]), -hull[arc] * np.sin(ang[arc])]
        cx, cy, rad = least_squares(
            lambda v: np.linalg.norm(pts - v[:2], axis=1) - v[2],
            [*(pts[18] * 0.8), 35],
            loss="soft_l1",
        ).x
        if (
            8 < rad < 75
            and np.linalg.norm([cx, cy]) > rad
            and np.median(abs(np.linalg.norm(pts - [cx, cy], axis=1) - rad)) < 2
        ):
            outer.append((cx + 220, cy + 220, rad))
    edges = feature.canny(gray, 1.65, low_threshold=14, high_threshold=40)
    r = np.arange(14, 58, 2)
    scores, xs, ys, rs = transform.hough_circle_peaks(
        transform.hough_circle(edges, r),
        r,
        threshold=0.32,
        total_num_peaks=90,
        min_xdistance=14,
        min_ydistance=14,
    )
    interior = []
    for score, x, y, radius in sorted(
        zip(scores, xs, ys, rs), key=lambda p: p[0] * p[3] ** 0.55, reverse=True
    ):
        if (
            radius < 24
            or not mask[y, x]
            or any(
                np.hypot(x - u, y - v) < 0.79 * (radius + rad)
                for u, v, rad in outer + interior
            )
        ):
            continue
        interior.append([x, y, radius])

    def coords(points):
        return [
            [round(float(v), 1) for v in ((x - 220) / 4, (220 - y) / 4, r / 2)]
            for x, y, r in points[:32]
        ]

    return {"outer_arcs": coords(outer), "circular": coords(interior)}


def register(objects, measurements):
    """One-to-one assignment, then regularized fitting of position and scale.
    Coaxial supports move with a gem; unrelated layers stay fixed.
    """
    fitted = [(name, m.copy()) for name, m in objects]
    centers = np.array([m.bounds.mean(0)[:2] for _, m in objects])
    widths = np.array([max(m.extents[:2]) for _, m in objects])
    adjusted = set()
    for kind, ops in [("outer_arcs", ("bead",)), ("circular", ("gem",))]:
        targets = np.array(measurements[kind])
        ids = [
            i
            for i, (mat, m) in enumerate(objects)
            if m.metadata.get("op") in ops and widths[i] > 3
        ]
        if not ids or not len(targets):
            continue
        if kind == "circular":
            targets = ring_targets(centers[ids], targets)
        distances = np.linalg.norm(centers[ids, None, :] - targets[None, :, :2], axis=2)
        cost = distances + 0.25 * np.abs(widths[ids, None] - targets[None, :, 2])
        rows, cols = linear_sum_assignment(cost)
        for row, col in zip(rows, cols):
            i = ids[row]
            if distances[row, col] > min(12, widths[i] * 0.65):
                continue
            target = targets[col].copy()
            if kind == "circular":
                target[2] = widths[i]
            prior = np.r_[centers[i], widths[i]]
            if not 0.58 < target[2] / prior[2] < 1.65:
                continue
            x = least_squares(
                lambda v: np.r_[v - target, 0.5 * (v - prior)],
                prior,
                loss="soft_l1",
                f_scale=4,
            ).x
            for j, (_, mesh) in enumerate(fitted):
                if j in adjusted:
                    continue
                if j != i and (
                    mesh.metadata.get("op") not in ("loop", "band", "plate")
                    or np.linalg.norm(centers[j] - prior[:2]) > 1.4
                    or widths[j] > widths[i] * 1.65
                ):
                    continue
                pivot = mesh.bounds.mean(0)
                mesh.apply_translation(-pivot)
                mesh.apply_scale(np.clip(x[2] / prior[2], 0.84, 1.18))
                mesh.apply_translation(pivot + np.r_[x[:2] - prior[:2], 0])
                adjusted.add(j)
    return fitted, len(adjusted)


def join_nearby(objects):
    """Minimum spanning forest of short candidate contacts. Never weld moving links."""
    from scipy.spatial import cKDTree
    import trimesh as tm

    n = len(objects)
    if n > 110 or n < 2 or any(m.metadata.get("op") == "link" for _, m in objects):
        return [], None
    boxes = np.array([m.bounds for _, m in objects])
    trees = [cKDTree(m.vertices) for _, m in objects]
    edges = []
    metals = ("gold", "silver", "rose")
    for i, (a, mi) in enumerate(objects):
        for j in range(i):
            b, mj = objects[j]
            delta = np.maximum(boxes[i, 0] - boxes[j, 1], boxes[j, 0] - boxes[i, 1])
            if max(delta) > 5:
                continue
            if sum(delta > 0) == 0 and (
                "post" in (mi.metadata.get("op"), mj.metadata.get("op"))
                or min(mi.extents[2], mj.extents[2]) < 0.15
            ):
                edges.append((0.0, i, j, None, None))
                continue
            ds, ids = trees[i].query(mj.vertices)
            k = ds.argmin()
            if ds[k] <= 5:
                edges.append((float(ds[k]), i, j, mi.vertices[ids[k]], mj.vertices[k]))
    parent = list(range(n))

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i

    bridges = []
    for gap, i, j, a, b in sorted(edges, key=lambda e: e[0]):
        if root(i) == root(j):
            continue
        metal = next((objects[v][0] for v in (i, j) if objects[v][0] in metals), None)
        if gap > 0.9:
            if not metal:
                continue
            direction = (b - a) / gap
            pin = tm.creation.cylinder(
                radius=0.58,
                sections=12,
                segment=[a - 0.65 * direction, b + 0.65 * direction],
            )
            bridges.append((metal, pin))
        parent[root(i)] = root(j)
    return bridges, len({root(i) for i in range(n)})


def radial_fit(plan, measurements):
    """Constrain a single full rim array only if arcs agree on count and phase."""
    pts = np.asarray(measurements["outer_arcs"])
    n = len(pts)
    if n < 4:
        return None
    radii = np.linalg.norm(pts[:, :2], axis=1)
    angles = np.arctan2(pts[:, 1], pts[:, 0])
    phase = np.mean(np.exp(1j * n * angles))
    if abs(phase) < 0.55 or np.std(radii) > 3 or np.std(pts[:, 2]) > 4:
        return None

    def radial(p):
        return (
            p.array == "radial"
            and p.sweep == 360
            and not p.mirror
            and np.linalg.norm(p.at[:2]) < 3
        )

    rims = [
        p
        for p in plan.parts
        if radial(p)
        and p.op == "bead"
        and abs(p.radius - np.median(radii)) < 7
        and abs(p.size[0] - np.median(pts[:, 2])) < 6
    ]
    if len(rims) != 1:
        return None
    rim = rims[0]
    start = float(np.degrees(np.angle(phase)) / n)
    parts = []
    for p in plan.parts:
        if p is rim:
            d = float(np.median(pts[:, 2]))
            p = p.model_copy(
                update=dict(
                    start=start,
                    radius=float(np.median(radii)),
                    repeat=n,
                    size=(d, d, p.size[2]),
                )
            )
        elif (
            radial(p)
            and p.op == "wire"
            and p.repeat == rim.repeat
            and not p.radius
            and len(p.points) == 2
        ):
            tip = max(p.points, key=lambda v: np.linalg.norm(v[:2]))
            if abs(np.linalg.norm(tip[:2]) - rim.radius) < 4:
                p = p.model_copy(
                    update=dict(
                        start=start - float(np.degrees(np.arctan2(tip[1], tip[0]))),
                        repeat=n,
                    )
                )
        elif radial(p) and p.op in ("band", "gem", "loop") and p.repeat >= 4:
            centers = np.array(
                [
                    v[:2]
                    for v in measurements["circular"]
                    if abs(np.linalg.norm(v[:2]) - p.radius) < 10
                ]
            )
            if len(centers) >= 0.7 * p.repeat:
                angle = np.mean(
                    np.exp(1j * p.repeat * np.arctan2(centers[:, 1], centers[:, 0]))
                )
                if abs(angle) > 0.75:
                    p = p.model_copy(
                        update=dict(start=float(np.degrees(np.angle(angle)) / p.repeat))
                    )
        parts.append(p)
    try:
        return type(plan)(parts=parts, inferred=plan.inferred)
    except ValueError:
        return None


def post_fraction(mask):
    """Find a narrow, one-sided extension perpendicular to a wide body."""
    if mask is None or mask.sum() < 300:
        return None
    p = np.column_stack(np.where(mask))
    short, long = (p @ np.linalg.eigh(np.cov(p.T))[1]).T
    span = np.ptp(long)
    lo, body_lo, body_hi, hi = np.percentile(short, [0.1, 5, 95, 99.9])
    if span < 60 or body_hi - body_lo > 0.45 * span:
        return None
    left = body_lo - lo > hi - body_hi
    length = max(body_lo - lo, hi - body_hi)
    if not 0.18 * span < length < 0.85 * span:
        return None
    depth = body_lo - short if left else short - body_hi
    tail = long[depth > 0.25 * length]
    if (
        len(tail) < 12
        or np.ptp(tail) > 0.20 * span
        or abs(np.median(tail) - np.median(long)) > 0.25 * span
    ):
        return None
    return round(float(length / span), 4)


def fit_post(objects, fraction):
    posts = [mesh for _, mesh in objects if mesh.metadata.get("op") == "post"]
    if not fraction or len(posts) != 1:
        return
    m = posts[0]
    if max(m.extents[:2]) > 0.35 * m.extents[2]:
        return
    pts = np.vstack([obj.bounds for _, obj in objects if obj is not m])
    end = m.bounds[1, 2]
    length = fraction * max(np.ptp(pts, axis=0)[:2])
    m.apply_translation([0, 0, -end])
    m.apply_scale([1, 1, length / m.extents[2]])
    m.apply_translation([0, 0, end])


def ring_targets(centers, targets):
    """Complete a partially observed periodic row using its opposite positions."""
    n = len(centers)
    if n < 4 or not 0.7 * n <= len(targets) <= n:
        return targets
    radii = np.linalg.norm(centers, axis=1)
    if min(radii) < 10 or np.std(radii) > 3:
        return targets
    observed = np.linalg.norm(targets[:, :2], axis=1)
    if abs(np.median(radii) - np.median(observed)) > 10:
        return targets
    phases = []
    for pts in (centers, targets):
        angles = np.arctan2(pts[:, 1], pts[:, 0])
        phase = np.mean(np.exp(1j * n * angles))
        if abs(phase) < 0.72:
            return targets
        phases.append(np.angle(phase) / n)
    angles = phases[-1] + np.arange(n) * 2 * np.pi / n
    axes = np.c_[np.cos(angles), np.sin(angles)]
    slots = (targets[:, :2] @ axes.T).argmax(axis=1)
    if len(set(slots)) != len(targets):
        return targets
    radius = np.full(n, np.median(observed))
    radius[slots] = observed
    if n % 2 == 0:
        for i in set(range(n)) - set(slots):
            radius[i] = radius[(i + n // 2) % n]
    return np.c_[axes * radius[:, None], np.full(n, np.median(targets[:, 2]))]
