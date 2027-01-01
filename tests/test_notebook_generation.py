import json
import base64
from contextlib import chdir
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from engines.video_gen import production as gen


class GeneratorTests(unittest.TestCase):
    def test_generic_planning(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(
                gen.storage, "get_path", side_effect=lambda key: Path(folder) / key
            ),
        ):
            product = Path(folder) / "product"
            product.mkdir()
            Image.new("RGB", (150, 100), "navy").save(product / "photo-0", "PNG")
            (product / "model.glb").write_bytes(b"test glb")
            order = dict(
                folder="product",
                photos=[dict(angle="side")],
                model=True,
                product={"name": "camera"},
                storyboard={
                    "scenes": [
                        {"seconds": 6, "visual": "Director checks watch"},
                        {"seconds": 2, "visual": "Camera closeup", "camera": "Orbit"},
                    ]
                },
            )
            shots = [
                dict(
                    photo=0,
                    source="person",
                    keyframe="A director",
                    cast="director",
                    prompt="Checks time",
                ),
                dict(photo=0, source="model", prompt="Orbit"),
            ]
            with patch.object(
                gen,
                "_complete_with_meta",
                return_value=(json.dumps(dict(shots=shots)), "vision"),
            ) as model:
                plan, _ = gen.direction(order)
                self.assertFalse(
                    any(
                        item["type"] == "image_url"
                        for item in model.call_args.args[1][0]["content"]
                    )
                )
            data = gen.payload(order, plan)
            self.assertEqual([s[2] for s in data["shots"]], [3, 3, 2])
            self.assertEqual(data["shots"][1][1], "scene01_end01")
            self.assertTrue(data["model"])
            for colab in (True, False):
                nb = json.loads(gen.notebook(data, colab))
                for cell in nb["cells"]:
                    if cell["cell_type"] == "code":
                        src = "".join(cell["source"])
                        compile(src, "cell", "exec")
                        self.assertNotIn("A director", src)
                        if not colab:
                            self.assertNotIn("google.colab", src)

    def test_composition(self):
        with tempfile.TemporaryDirectory() as tmp:
            orig = Path.cwd()
            self.addCleanup(os.chdir, orig)
            os.chdir(tmp)
            try:
                Path("takes").mkdir()
                clip = Path("takes/test.mp4")
                subprocess.run(
                    [
                        "ffmpeg",
                        "-loglevel",
                        "error",
                        "-f",
                        "lavfi",
                        "-i",
                        "color=c=blue:s=108x192:r=30:d=1",
                        str(clip),
                    ],
                    check=True,
                )
                ns = dict(
                    Path=Path,
                    subprocess=subprocess,
                    root=Path(tmp),
                    board={
                        "scenes": [
                            {"seconds": 1, "on_screen_text": "Coffee • 20%"},
                            {"seconds": 1, "on_screen_text": "Order now"},
                        ]
                    },
                    clips=[clip, clip],
                    shots=[1, 2],
                    json=json,
                    audit=[],
                    display=lambda v: None,
                    Video=lambda *args, **kwargs: None,
                )
                for cell in ["sound", "finish"]:
                    exec((gen.CELLS / (cell + ".py")).read_text(), ns)
                self.assertTrue(Path("silent-preview.mp4").exists())
                subprocess.run(
                    [
                        "ffmpeg",
                        "-loglevel",
                        "error",
                        "-f",
                        "lavfi",
                        "-i",
                        "anullsrc=d=2",
                        "mix.wav",
                    ],
                    check=True,
                )
                exec((gen.CELLS / "finish.py").read_text(), ns)
                self.assertEqual(ns["video"]["nb_frames"], "60")
                self.assertEqual(ns["output_name"], "commercial.mp4")
            finally:
                os.chdir(orig)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(
            patch.object(
                gen.storage, "get_path", side_effect=lambda key: Path(self.tmp) / key
            )
        )
        Image.new("RGB", (100, 120), "green").save(Path(self.tmp) / "photo-0", "PNG")
        self.order = dict(
            folder=".",
            product={"name": "bottle"},
            photos=[dict(angle="side")],
            storyboard=dict(scenes=[dict(seconds=6, visual="Runner holding bottle")]),
        )
        self.first = dict(photo=0, source="photo", prompt="Hold bottle")
        self.correct = dict(
            photo=0,
            source="scene",
            keyframe="Runner on track",
            cast="lead",
            prompt="Raise bottle",
        )
        self.passed = dict(approved=True, issues=[])
        self.reject = dict(
            approved=False, issues=["Missing athlete"], shots=[self.correct]
        )

    def test_model_and_board_guards(self):
        model = Path(self.tmp) / "model.glb"
        model.write_bytes(b"approved")
        self.order.update(model=True)
        scene = self.order["storyboard"]["scenes"][0]
        scene.update(
            product_role="isolated", visual="Bottle closeup", camera="Orbit", seconds=2
        )
        plan = gen.validate_plan(
            self.order, {"shots": [dict(self.correct, prompt="Fly over a city")]}
        )
        self.assertEqual(plan[0]["source"], "model")
        self.assertEqual(plan[0]["prompt"], "Bottle closeup Orbit")
        data = gen.payload(self.order, plan)
        self.order.update(model_digest=data["model_digest"])
        ns = dict(
            data=data,
            board=data["board"],
            shots=data["shots"],
            Path=Path,
            json=json,
            base64=base64,
        )
        with chdir(self.tmp):
            model.unlink()
            exec((gen.CELLS / "lock.py").read_text(), ns)
            self.assertEqual(model.read_bytes(), b"approved")
            model.write_bytes(b"replaced")
            with self.assertRaisesRegex(ValueError, "model.glb"):
                ns["verify_lock"]()
            with self.assertRaisesRegex(ValueError, "model changed"):
                gen.payload(self.order, plan)
            model.write_bytes(b"approved")
            scene["visual"] = "New action"
            with self.assertRaisesRegex(ValueError, "storyboard"):
                ns["verify_lock"]()
        scene.update(product_role="interaction")
        self.assertEqual(
            gen.validate_plan(
                self.order, {"shots": [dict(self.first, source="model")]}
            )[0]["source"],
            "scene",
        )

    def test_mesh_route_and_cut_checks(self):
        with chdir(self.tmp):
            Path("model.glb").write_bytes(b"mesh")
            self.order.update(model=True)
            self.order["storyboard"]["scenes"] = [
                dict(seconds=1, visual=v, product_role="isolated")
                for v in ("Front", "Side")
            ]
            data = gen.payload(
                self.order, gen.validate_plan(self.order, {"shots": [self.first] * 2})
            )
            ns = dict(
                data=data,
                board=data["board"],
                shots=data["shots"],
                Path=Path,
                json=json,
                base64=base64,
                cache=Path("takes"),
                subprocess=subprocess,
                TAKES=2,
                PICKS={},
                display=lambda v: None,
                Video=lambda *a, **k: None,
            )
            ns["cache"].mkdir()
            for cell in ("lock", "blender"):
                exec((gen.CELLS / (cell + ".py")).read_text(), ns)
            compile(ns["BLENDER"], "Blender", "exec")

            def fake_hero(scene, start, count, path):
                self.assertEqual((start, count), (0, 30))
                subprocess.run(
                    [
                        "ffmpeg",
                        "-loglevel",
                        "error",
                        "-f",
                        "lavfi",
                        "-i",
                        "color=blue:s=108x192:r=30:d=1",
                        str(path),
                    ],
                    check=True,
                )

            ns["hero"] = fake_hero
            exec((gen.CELLS / "render.py").read_text(), ns)
            ns["verify_cut"]()
            ns["clips"].reverse()
            with self.assertRaisesRegex(ValueError, "Reordered"):
                ns["verify_cut"]()
            ns["clips"].reverse()
            ns["clips"][0].write_bytes(b"substitution")
            with self.assertRaisesRegex(ValueError, "changed clip"):
                ns["verify_cut"]()

    def test_repair_then_fresh_review(self):
        self.order["model"] = True
        Path(self.tmp, "model.glb").write_bytes(b"fixture")
        answers = [dict(shots=[self.first]), self.reject, self.passed]
        with patch.object(
            gen,
            "_complete_with_meta",
            side_effect=[(json.dumps(v), "mock") for v in answers],
        ) as call:
            data, _, outputs, report = gen.reviewed_notebooks(self.order)
        self.assertEqual(call.call_count, 3)
        self.assertEqual(report["passes"], 2)
        self.assertEqual(data["plan"][0]["source"], "scene")
        for blob in outputs.values():
            self.assertIn(b"StableDiffusionXLPipeline", blob)
            self.assertIn(b"import bpy", blob)
        self.assertIn(
            "Runner holding bottle", call.call_args.args[1][0]["content"][-1]["text"]
        )

    def test_never_publish_on_repeated_rejection(self):
        self.order["model"] = True
        Path(self.tmp, "model.glb").write_bytes(b"fixture")
        answers = [dict(shots=[self.first]), self.reject, self.reject]
        with patch.object(
            gen,
            "_complete_with_meta",
            side_effect=[(json.dumps(v), "mock") for v in answers],
        ):
            with self.assertRaisesRegex(ValueError, "Missing athlete"):
                gen.reviewed_notebooks(self.order, limit=2)

    def test_invalid_selection_then_replan(self):
        self.order["model"] = True
        Path(self.tmp, "model.glb").write_bytes(b"fixture")
        answers = [
            dict(shots=[dict(self.first, photo=100)]),
            dict(shots=[self.first]),
            self.passed,
        ]
        with patch.object(
            gen,
            "_complete_with_meta",
            side_effect=[(json.dumps(v), "mock") for v in answers],
        ):
            data, _, outputs, report = gen.reviewed_notebooks(self.order)
        self.assertEqual(report["passes"], 2)
        self.assertNotIn(b"StableDiffusionXLPipeline", outputs["colab"])
        outputs["jupyter"] = outputs["colab"]
        with self.assertRaisesRegex(ValueError, "Jupyter"):
            gen.check_pair(data, outputs)


class ModelOnlyTests(unittest.TestCase):
    def test_model_notebook_excludes_photos_and_compiles(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(
                gen.storage, "get_path", side_effect=lambda key: Path(tmp) / key
            ),
        ):
            Path(tmp, "model.glb").write_bytes(b"fixture")
            order = dict(
                folder="",
                model=True,
                photos=[dict(angle="front")],
                product={"name": "ring"},
                storyboard={
                    "scenes": [
                        dict(
                            seconds=2,
                            visual="Ring hero",
                            camera="Orbit",
                            product_role="isolated",
                        )
                    ]
                },
            )
            # No photo files exist, so embedding or opening one here fails.
            order["folder"] = "."
            plan = gen.validate_plan(
                order,
                {"shots": [dict(photo=0, source="model", prompt="invented direction")]},
            )
            data = gen.payload(order, plan)
            self.assertEqual(data["refs"], {})
            self.assertEqual(data["plan"][0]["keyframe"], "Ring hero")
            files = {k: gen.notebook(data, k == "colab") for k in ("colab", "jupyter")}
            gen.check_pair(data, files)
            data["refs"] = {"ref0": "AAAA"}
            with self.assertRaisesRegex(ValueError, "photographs"):
                gen.check_pair(data, files)

    def test_missing_model_fails_before_paid_review(self):
        with patch.object(gen, "planning_input") as planner:
            with self.assertRaisesRegex(ValueError, "GLB"):
                gen.reviewed_notebooks({"model": False})
            planner.assert_not_called()
