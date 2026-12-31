import sys
import unittest
import numpy as np
from unittest.mock import patch
from engines.model_3d import sandbox, composer as c, automatic as a
from engines.model_3d.finishing import component_fit


class StudioTests(unittest.TestCase):
    def test_crowding(self):
        from engines.model_3d.finishing import crowded_stones

        row = dict(op="gem", material="amber", size=[10, 10, 4])
        objs = c.compose(c.Plan(parts=[row, row]))
        self.assertEqual(crowded_stones(objs), 1)
        objs[0][1].apply_translation([11, 0, 0])
        self.assertEqual(crowded_stones(objs), 0)

    def test_rank(self):
        plan = c.Plan(parts=[dict(op="gem", material="amber", size=[10, 10, 4])])
        objs = c.compose(plan)
        desc = a.Reading(category="earring", style="gem", front=1)
        marks = dict(circular=[[0, 0, 10]], outer_arcs=[])
        perfect = component_fit(objs, marks, desc)
        objs[0][1].apply_translation([11, 0, 0])
        self.assertLess(component_fit(objs, marks, desc), perfect)

    @unittest.skipUnless(sys.platform == "darwin", "Native Mac worker")
    def test_worker(self):
        rows = sandbox.studio("""import os
assert not os.getenv('VELONA_API_KEY')
try:
    open('/etc/hosts','rb')
except OSError as e:
    assert e.errno in (1,13,24)
    pass
else:
    raise AssertionError
mesh('gold',tm.creation.box(extents=[10,5,1]))
data=bpy.data.meshes.new('sample')
data.from_pydata([(1,0,0),(0,1,0),(0,0,0)],[],[(0,1,2)])
mesh('silver',bpy.data.objects.new('test',data))
""")
        self.assertEqual(len(c.compose(c.Plan(parts=rows))), 2)

    def test_rewrite(self):
        src = "part(op='loop',material='silver',size=[100,100,8],wire=9)"
        rows = [dict(op="loop", material="silver", size=[100, 100, 8], wire=9)]
        image = np.asarray(c.render(c.compose(c.Plan(parts=rows))))
        desc = a.Reading(category="bangle", style="loop", front=1)
        review_ok = {
            "proportions": 5,
            "stones": 5,
            "settings": 5,
            "materials": 5,
            "side_back": 5,
            "defects": [],
            "uncertain": [],
            "accept": True,
        }
        review_fail = {**review_ok, "proportions": 3, "accept": False, "defects": ["Fix loop thickness"]}
        with (
            patch.object(sandbox, "studio", return_value=rows),
            patch.object(
                c, "ask", side_effect=[{"program": src}, review_fail, {"accept": True}]
            ) as ask,
            patch.object(a, "surface", side_effect=AssertionError),
        ):
            res = a.reconstruct(
                [image], desc, {"estimate_inr": 0}, 1, isolated=True, studio=True
            )
        self.assertIn(src, ask.call_args.args[0])
        self.assertTrue(res["info"]["studio"])
        self.assertNotIn(src, str(res["info"]))
        self.assertEqual(len(ask.call_args.args[1]), 4)
