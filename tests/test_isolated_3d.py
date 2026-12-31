import ast
import json
import unittest
import sys
from unittest.mock import patch
import numpy as np
from fastapi import HTTPException
from engines.model_3d import (
    automatic as auto,
    composer as c,
    sandbox,
    geometry_worker as worker,
    isolated_jobs as jobs,
)
from engines.model_3d.landmarks import ring_targets


class IsolatedGeometryTests(unittest.TestCase):
    def test_limits(self):
        for text in [
            "import os",
            'open("key")',
            "while True: pass",
            "x=2**100000",
            "x=pi.real",
            "part(**{})",
            'for i in range(61):\n part(op="gem")',
            "x=1e999",
            'x="string"*90000',
        ]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                worker.Program().block(ast.parse(text).body)

    def test_closed_if_unavailable(self):
        with (
            patch.object(
                sandbox, "check", side_effect=sandbox.Unavailable("Unavailable")
            ),
            patch.object(auto, "describe") as review,
        ):
            with self.assertRaises(HTTPException) as error:
                auto.automatic(auto.Upload(photos=["AAAA"], isolated=True))
            self.assertEqual(error.exception.status_code, 503)
            review.assert_not_called()

    def test_periodic(self):
        a = np.arange(6) * np.pi / 3
        centers = np.c_[np.cos(a), np.sin(a)] * 24
        points = np.c_[centers * 1.1, np.ones(6) * 10]
        fitted = ring_targets(centers, points[:-1])
        self.assertTrue(np.allclose(fitted, points))

    def test_cleanup(self):
        jobs._results["test"] = dict(state="done")
        jobs.release("test")
        with self.assertRaises(HTTPException):
            jobs.poll("test")

    @unittest.skipUnless(sys.platform == "darwin", "Native Mac sandbox")
    def test_native(self):
        sandbox.check()
        command = "for i in range(3):\n    part(op='gem',material='gold',at=[i*10,0,0])"
        self.assertEqual(sandbox.generate(command)[2]["at"], [20, 0, 0])
        for code in ["import os", "x=1/0", "x=9" * 9000, 'part(op=open("secret"))']:
            with self.assertRaises(ValueError):
                sandbox.generate(code)

    @unittest.skipUnless(sys.platform == "darwin", "Native Mac sandbox")
    def test_review_and_no_source_retained(self):
        cmd = "part(op='loop',material='gold',size=[100,100,5],wire=10)"
        image = np.asarray(c.render(c.compose(c.Plan(parts=sandbox.generate(cmd)))))
        desc = auto.Reading(category="bangle", style="round", front=1)
        with (
            patch.object(
                c, "ask", side_effect=[{"program": cmd}, {"accept": True}]
            ) as ask,
            patch.object(auto, "surface", side_effect=AssertionError),
        ):
            result = auto.reconstruct(
                [image], desc, {"estimate_inr": 0}, 1, isolated=True
            )
            self.assertTrue(result["info"]["sandbox"])
            self.assertEqual(len(ask.call_args.args[1]), 4)
            self.assertNotIn(cmd, json.dumps(result))
            self.assertNotIn("design", result["info"])
        with patch.object(
            c, "ask", side_effect=[{"program": cmd}, {"program": "import os"}]
        ):
            with self.assertRaises(HTTPException):
                auto.reconstruct([image], desc, {"estimate_inr": 0}, 1, isolated=True)
