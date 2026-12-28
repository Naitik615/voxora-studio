import unittest
import numpy as np
from engines.storyboard_chat.render_plan import render_plan


class ScenePlanTests(unittest.TestCase):
    def test_velvet_is_matte(self):
        p = render_plan(dict(surface="velvet", reflection=True, dust=True, light_shafts=True))
        self.assertFalse(p["planar_reflection"])
        self.assertFalse(p["particles"])
        self.assertEqual(p["haze"], 0)

    def test_motivated_light(self):
        p = render_plan(dict(surface="polished", reflection=True, visible_light_source=True,
                             emissive=True, dust=True, light_shafts=True, static_set=True))
        self.assertTrue(p["planar_reflection"] and p["particles"] and p["emissive"])
        self.assertGreater(p["haze"], 0)
        self.assertTrue(p["bake_static_light"])
        self.assertFalse(p["gpu_instancing"])

    def test_mesh(self):
        try:
            from engines.video_gen.jewel_stage import jewel_mesh
        except ModuleNotFoundError as exc:
            if exc.name != "cv2":
                raise
            self.skipTest("OpenCV required for product stage")
        data = jewel_mesh()
        self.assertTrue(np.isfinite(data).all())
        self.assertEqual(set(data[:,8]), {0,1})
        self.assertTrue(((data[:,6:8] >= 0) & (data[:,6:8] <= 1)).all())
        self.assertEqual(len(data)%3,0)
