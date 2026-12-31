import io
import unittest
from unittest.mock import patch
import base64
import trimesh
import numpy as np
from engines.model_3d import composer as c, automatic as auto


def loop():
    return dict(op="loop", material="gold", size=[100, 100, 8], wire=8)


class ComposerTests(unittest.TestCase):
    def test_operations(self):
        for op in (
            "bead",
            "gem",
            "square",
            "drop",
            "loop",
            "band",
            "plate",
            "dome",
            "wire",
            "link",
            "post",
            "engrave",
        ):
            with self.subTest(op=op):
                p = c.Part(
                    op=op,
                    material="rose",
                    size=(30, 20, 6),
                    points=[(-20, 0, 0), (0, 10, 0), (20, 0, 0)],
                )
                m = c.shape(p)
                self.assertTrue(np.isfinite(m.vertices).all())
                self.assertGreater(m.volume, 0)

    def test_boundaries(self):
        for part in [
            dict(loop(), op="exec"),
            dict(loop(), code="unsafe"),
            dict(loop(), repeat=400),
            dict(loop(), rotation=[float("nan"), 0, 0]),
            dict(loop(), size=[1, 2, 4]),
            dict(loop(), material="../../file"),
            dict(loop(), op="wire", points=[[1, 1, 1]] * 2),
        ]:
            with self.assertRaises(ValueError):
                c.Plan(parts=[part])
        with self.assertRaises(ValueError):
            c.Plan(parts=[dict(loop(), array="line", repeat=90, step=[1, 0, 0])] * 5)

    def test_instances(self):
        p = c.Part(
            op="bead",
            material="pearl",
            array="along",
            points=[(4, 0, 0), (25, 5, 0), (40, 0, 0)],
            repeat=6,
            mirror=True,
        )
        objects = c.compose(c.Plan(parts=[p]))
        self.assertEqual(len(objects), 12)
        self.assertTrue(np.allclose(objects[0][1].centroid, [4, 0, 0]))

    def test_refine_and_keep_best(self):
        original = c.Plan(parts=[loop()])
        ref = np.asarray(c.render(c.compose(original)))
        usage = {"estimate_inr": 0.03}
        info = auto.Reading(category="bangle", style="round", front=1)
        replies = iter(
            [
                {"parts": [dict(loop(), op="plate")]},
                original.model_dump(),
                {"parts": [dict(loop(), wire=2)]},
            ]
        )

        def ask(msg, images, calls):
            calls.append({"estimate_inr": 0.01})
            if len(calls) > 2:
                self.assertEqual(len(images), 4)
            return next(replies)

        with patch.object(c, "ask", side_effect=ask):
            result = auto.reconstruct([ref], info, usage, 2)
        report = result["info"]
        self.assertEqual(report["method"], "Dynamic procedural design")
        self.assertEqual(report["front_overlap"], max(report["fit_scores"]))
        self.assertEqual(usage["estimate_inr"], 0.06)
        glb = base64.b64decode(result["glb_base64"])
        scene = trimesh.load(io.BytesIO(glb), file_type="glb")
        self.assertTrue(len(scene.geometry))
        self.assertTrue(next(iter(scene.geometry.values())).is_watertight)

    def test_reject_invalid(self):
        ref = np.asarray(c.render(c.compose(c.Plan(parts=[loop()]))))
        info = auto.Reading(category="bangle", style="round", front=1)
        with patch.object(c, "ask", return_value={"parts": [{"op": "exec"}]}) as ask:
            result = auto.reconstruct([ref], info, {"estimate_inr": 0.03}, 1)
            self.assertEqual(ask.call_count, 2)
            self.assertEqual(
                result["info"]["method"], "Textured outline reconstruction"
            )

    def test_periodic_photo_and_radius_shorthand(self):
        wheel = c.Plan(
            parts=[
                dict(op="loop", material="gold", size=[84, 84, 5], wire=5),
                dict(op="gem", material="ruby", size=[23, 23, 9]),
                dict(
                    op="bead",
                    material="pearl",
                    repeat=12,
                    array="radial",
                    radius=40,
                    size=[12] * 3,
                ),
                dict(
                    op="wire",
                    material="gold",
                    points=[[0, 0, 0], [40, 0, 0]],
                    wire=3,
                    array="radial",
                    repeat=6,
                ),
            ]
        )
        ref = c.render(c.compose(wheel), size=480)
        guess = c.Plan(
            parts=[
                dict(
                    op="loop",
                    material="gold",
                    size=[97, 97, 6],
                    wire=6,
                    array="radial",
                    radius=48.5,
                ),
                dict(op="gem", material="ruby", size=[20, 20, 10]),
                dict(
                    op="bead",
                    material="pearl",
                    repeat=8,
                    array="radial",
                    radius=48.5,
                    size=[15] * 3,
                ),
                dict(
                    op="wire",
                    material="gold",
                    points=[[0, 0, 0], [0, 0, 0]],
                    radius=48.5,
                    array="radial",
                    repeat=8,
                ),
            ]
        )
        fitted = c.fit_repetitions(guess, ref)
        self.assertEqual([p.repeat for p in fitted.parts if p.op == "bead"], [12])
        self.assertEqual([p.repeat for p in fitted.parts if p.op == "wire"], [6])
        self.assertGreater(c.fit_plan(fitted, ref)[0], c.fit_plan(guess, ref)[0])


class ProTests(unittest.TestCase):
    def test_pro_bypasses_specialized_and_surface(self):
        ref = np.asarray(c.render(c.compose(c.Plan(parts=[loop()]))))
        desc = auto.Reading(category="earring", style="stud", front=1)
        with (
            patch.object(auto, "rosette_fit", side_effect=AssertionError),
            patch.object(auto, "surface", side_effect=AssertionError),
            patch.object(c, "ask", return_value={"parts": [loop()]}),
        ):
            info = auto.reconstruct([ref], desc, {"estimate_inr": 1}, 0, True)["info"]
            self.assertEqual(info["usage"]["calls"][0]["model"], c.PRO_MODEL)
            self.assertEqual(info["method"], "Dynamic procedural design")
        with (
            patch.object(auto, "surface", side_effect=AssertionError),
            patch.object(c, "ask", return_value={"parts": []}),
        ):
            with self.assertRaises(auto.HTTPException):
                auto.reconstruct([ref], desc, {"estimate_inr": 1}, 0, True)

    def test_landmarks_and_contacts(self):
        from engines.model_3d.landmarks import register, join_nearby

        parts = [
            dict(op="bead", material="pearl", size=(10, 10, 10)),
            dict(op="bead", material="gold", at=(12, 0, 0), size=(10, 10, 10)),
        ]
        objects = c.compose(c.Plan(parts=parts))
        aligned, count = register(objects, dict(outer_arcs=[[2, 0, 10]], circular=[]))
        self.assertEqual(count, 1)
        self.assertGreater(aligned[0][1].centroid[0], 1)
        bridges, groups = join_nearby(objects)
        self.assertEqual((len(bridges), groups), (1, 1))
        objects[1][1].apply_translation([10, 0, 0])
        self.assertEqual(join_nearby(objects), ([], 2))

    def test_radial_fit_uses_photo_count(self):
        from engines.model_3d.landmarks import radial_fit, post_fraction

        pts = [[40 * np.cos(a), 40 * np.sin(a), 16] for a in np.arange(6) * np.pi / 3]
        plan = c.Plan(
            parts=[
                dict(
                    op="bead",
                    material="pearl",
                    array="radial",
                    radius=40,
                    repeat=7,
                    size=(16, 16, 16),
                )
            ]
        )
        fitted = radial_fit(plan, dict(outer_arcs=pts, circular=[]))
        self.assertEqual(fitted.parts[0].repeat, 6)
        self.assertEqual(plan.parts[0].repeat, 7)
        mask = np.zeros((140, 140), bool)
        mask[10:130, 30:60] = True
        self.assertIsNone(post_fraction(mask))
        mask[68:72, 60:110] = True
        self.assertAlmostEqual(post_fraction(mask), 0.42, delta=0.05)
