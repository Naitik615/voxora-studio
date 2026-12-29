from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace
import json
import tempfile
from PIL import Image
from pydantic import ValidationError
from engines.video_gen.hardware import Hardware, LARGE, SMALL
from engines.video_gen import production as gen


class HardwareTests(TestCase):
    def test_selection(self):
        with self.assertRaises(ValidationError):
            Hardware(gpu="RTX 4090", vram=32)
        self.assertEqual(
            Hardware(gpu="RTX 5090", vram=32, ram=16).profile()["repo"], SMALL
        )
        self.assertEqual(Hardware(gpu="Other CUDA", vram=24).profile()["repo"], LARGE)

    def test_profiles(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(gen.storage, "get_path", return_value=Path(tmp) / "image.png"),
        ):
            Image.new("RGB", (240, 120), "orange").save(Path(tmp) / "image.png")
            for name, gb, repo, offload in [
                ("T4", 16, SMALL, False),
                ("RTX 4090", 24, LARGE, True),
                ("RTX 5090", 32, LARGE, False),
            ]:
                hw = Hardware(gpu=name, vram=gb, ram=64).profile()
                order = dict(
                    hardware=hw,
                    folder=".",
                    product={},
                    storyboard={"scenes": [dict(seconds=4)]},
                )
                data = gen.payload(
                    order,
                    [
                        dict(
                            photo=0,
                            prompt="Dolly",
                            source="photo",
                            cast="",
                            keyframe="still",
                        )
                    ],
                )
                self.assertEqual(len(data["shots"]), 2 if name == "RTX 4090" else 1)
                files = {
                    k: gen.notebook(data, k == "colab") for k in ("colab", "jupyter")
                }
                gen.check_pair(data, files)
                for raw in files.values():
                    source = "".join(json.loads(raw)["cells"][1]["source"])
                    self.assertIn(repo, source)
                    self.assertEqual("bitsandbytes" in source, name == "T4")
                    code = source[
                        source.index("gpu = torch") : source.index("if large:\n    ram")
                    ]
                    cuda = SimpleNamespace(
                        get_device_properties=lambda _: SimpleNamespace(
                            total_memory=gb * 1024**3, major=8, name=name
                        ),
                        mem_get_info=lambda: [gb * 1024**3],
                        is_bf16_supported=lambda: True,
                    )
                    scope = dict(TARGET=hw, torch=SimpleNamespace(cuda=cuda))
                    exec(code, scope)
                    self.assertEqual(scope["OFFLOAD"], offload)
                    if repo == LARGE:
                        cuda.get_device_properties = lambda _: SimpleNamespace(
                            total_memory=15 * 1024**3, name="T4"
                        )
                        with self.assertRaises(RuntimeError):
                            exec(code, scope)

    def test_customer_quality_governs_model(self):
        from engines.video_gen.hardware import CINEMA

        for gpu, gb in [("RTX 4090", 24), ("RTX 5090", 32)]:
            card = Hardware(gpu=gpu, vram=gb, ram=64)
            self.assertEqual(card.profile("standard")["repo"], SMALL)
            self.assertEqual(card.profile("high")["repo"], LARGE)
            self.assertEqual(card.profile("cinema")["repo"], CINEMA)
        with self.assertRaises(ValueError):
            Hardware(gpu="RTX 4090", vram=24, ram=32).profile("cinema")
        with self.assertRaises(ValueError):
            Hardware(gpu="T4", vram=16).profile("high")
