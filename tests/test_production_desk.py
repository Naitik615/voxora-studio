import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image

from gateway.main import app
from gateway.core.db import db
from gateway.auth.router import current_user
from engines.storyboard_chat import engine
from engines.video_gen import production


class StudioTests(unittest.TestCase):
    def test_confirm(self):
        slots = dict.fromkeys(engine.REQUIRED_SLOTS, "known")
        slots["duration"] = "30s"
        raw = (
            chr(96) * 3
            + "json\n"
            + json.dumps(
                dict(
                    reply="OK",
                    intent="explore",
                    slots={"theme": None},
                    auto_generate=True,
                )
            )
            + "\n"
            + chr(96) * 3
        )
        with patch.object(engine, "_complete", return_value=raw):
            for msg in [
                "don't generate",
                "yesterday",
                "yes?",
                "please change the theme",
            ]:
                t = engine.creative_turn(
                    {}, dict(slots=slots, duration_seconds=15), [], msg
                )
                self.assertFalse(t["auto_generate"])
                self.assertEqual(t["slots"], slots)
            self.assertTrue(
                engine.creative_turn({}, dict(slots=slots), [], "yes, generate")[
                    "auto_generate"
                ]
            )

    def test_plan_and_duration(self):
        with patch.object(
            engine,
            "_complete",
            return_value='{"scenes":[{"seconds":1,"visual":"Hero shot"}]}',
        ):
            board = engine.build_storyboard(
                {}, {"slots": {"duration": "3 minutes"}}, []
            )
            self.assertEqual(board["scenes"][0]["seconds"], 180)
        with patch.object(
            production,
            "_complete_with_meta",
            return_value=('{"shots":[{"photo":2,"prompt":"ok"}]}', "fake"),
        ):
            with self.assertRaises(ValueError):
                production.direction(
                    dict(product={}, storyboard=board, photos=[dict(angle="front")])
                )


@unittest.skipUnless(
    os.getenv("VOXORA_ISOLATED_TEST_DB"), "requires a disposable PostgreSQL database"
)
class DeskIntegration(unittest.TestCase):
    def test_delivery(self):
        owner, admin, prod, pid = [uuid4() for _ in range(4)]
        acting = owner
        app.dependency_overrides[current_user] = lambda: acting
        self.addCleanup(app.dependency_overrides.pop, current_user)
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(
            patch.dict(
                os.environ,
                DATABASE_URL=os.environ["VOXORA_ISOLATED_TEST_DB"],
                VOXORA_ADMIN_IDS=str(admin),
                VOXORA_MEDIA_DIR=tmp,
                VOXORA_TEST_MODE="true",
            )
        )
        mail = self.enterContext(
            patch("gateway.orders.router.send_email", return_value=True)
        )
        llm = self.enterContext(
            patch.object(
                production,
                "_complete_with_meta",
                return_value=(
                    json.dumps(
                        {"shots": [{"photo": 0, "prompt": "Push in.\nUNTRUSTED_CODE"}]}
                    ),
                    "mock",
                ),
            )
        )
        llm.side_effect = (
            lambda system, *a, **kw: ('{"approved":true,"issues":[]}', "review")
            if system.startswith("Independently")
            else llm.return_value
        )
        api = self.enterContext(TestClient(app))
        with db() as c:
            for uid in (owner, admin):
                email = str(uid) + "@example.invalid"
                c.execute(
                    "INSERT INTO voxora_v2.users(id,email,canonical_email,password_hash) VALUES (%s,%s,%s,'x')",
                    (uid, email, email),
                )
            c.execute(
                "INSERT INTO voxora_v2.products(id,name,user_id) VALUES (%s,'ring',%s)",
                (prod, owner),
            )
            c.execute(
                "INSERT INTO voxora_v2.projects(id,name,user_id,product_id,product_verified) VALUES (%s,'ad',%s,%s,true)",
                (pid, owner, prod),
            )
        photo = io.BytesIO()
        Image.new("RGB", (48, 64), "silver").save(photo, "JPEG")
        raw = photo.getvalue()
        self.assertEqual(
            api.post(
                f"/api/products/{prod}/photos", files={"file": ("ring.jpg", raw)}
            ).status_code,
            200,
        )
        path = f"/api/projects/{pid}/"
        desk = f"/api/production/{pid}/"
        self.assertEqual(api.get("/api/production").status_code, 403)
        self.assertEqual(
            api.post(path + "chat", json={"message": "  "}).status_code, 422
        )
        self.assertEqual(api.post(path + "storyboard").status_code, 409)
        brief = dict(
            video_type="Reel",
            theme="Warm",
            duration_seconds=15,
            audience="Locals",
            goal="Visit",
        )
        self.assertEqual(api.put(path + "brief", json=brief).status_code, 200)
        turn = dict(
            reply="Ready",
            intent="decide",
            slots=dict(
                duration="30s", cta="Visit us", key_angles="Front", theme="Cool"
            ),
            evidence=dict(
                duration="30 seconds", cta="Visit us", key_angles="Front", theme="Cool"
            ),
        )
        with patch.object(engine, "_complete", return_value=json.dumps(turn)):
            result = api.post(
                path + "chat",
                json={"message": "Make it 30 seconds. Front. Cool. Visit us."},
            )
            self.assertEqual(result.json()["understanding_pct"], 100)
        story = api.get(path + "story").json()
        self.assertEqual(story["brief"]["duration_seconds"], 30)
        self.assertEqual(len(story["messages"]), 2)
        self.assertEqual(story["brief"]["theme"], "Cool")
        revision = story["revision"]
        self.assertEqual(
            api.put(
                path + "brief", json={"goal": "Book", "revision": revision}
            ).status_code,
            200,
        )
        self.assertEqual(api.get(path + "story").json()["brief"]["theme"], "Cool")
        self.assertEqual(
            api.put(
                path + "brief", json={"theme": "Lost", "revision": revision}
            ).status_code,
            409,
        )

        def concurrent_edit(*args, **kwargs):
            self.assertEqual(
                api.put(path + "brief", json={"theme": "Sunset"}).status_code, 200
            )
            return json.dumps(turn)

        with patch.object(engine, "_complete", side_effect=concurrent_edit):
            self.assertEqual(
                api.post(path + "chat", json={"message": "Cool"}).status_code, 409
            )
        self.assertEqual(api.get(path + "story").json()["brief"]["theme"], "Sunset")
        board = {"scenes": [{"title": "Hero", "visual": "test", "seconds": 5}]}
        with patch.object(engine, "_complete", return_value=json.dumps(board)):
            self.assertEqual(api.post(path + "storyboard").status_code, 200)
        self.assertEqual(
            api.put(path + "brief", json=brief).json()["slots"]["cta"], "Visit us"
        )
        self.assertTrue(api.get(path + "story").json()["storyboard_stale"])
        selection = dict(quality="cinema", storyboard_hash="stale")
        self.assertEqual(api.post(path + "finalize", json=selection).status_code, 409)
        saved = api.put(path + "storyboard", json=board).json()
        selection["storyboard_hash"] = saved["storyboard_hash"]
        prices = api.get(path + "story").json()["quality_quotes"]
        self.assertLess(
            prices["standard"]["amount_paise"], prices["high"]["amount_paise"]
        )
        self.assertLess(
            prices["high"]["amount_paise"], prices["cinema"]["amount_paise"]
        )
        first = api.post(path + "finalize", json=dict(selection, quality="high")).json()
        quote = api.post(path + "finalize", json=selection).json()
        self.assertEqual(quote["amount_paise"], prices["cinema"]["amount_paise"])
        self.assertEqual(
            api.post(
                path + "submit",
                json=dict(quote_id=first["details"]["quote_id"], confirmed=True),
            ).status_code,
            409,
        )
        with patch.object(
            engine,
            "_complete",
            return_value=json.dumps(dict(intent="explore", reply="Try softer light.")),
        ):
            self.assertEqual(
                api.post(
                    path + "chat", json={"message": "What if we change the light?"}
                ).status_code,
                200,
            )
        self.assertFalse(api.get(path + "story").json()["storyboard_stale"])
        consent = dict(quote_id=quote["details"]["quote_id"], confirmed=False)
        self.assertEqual(api.post(path + "submit", json=consent).status_code, 422)
        self.assertEqual(
            api.post(path + "submit", json=dict(consent, confirmed=True)).json()[
                "state"
            ],
            "submitted",
        )
        self.assertTrue(api.get(path + "order").json()["details"]["confirmed_at"])
        self.assertEqual(api.put(path + "storyboard", json=board).status_code, 409)
        self.assertEqual(api.post(desk + "approve").status_code, 403)
        llm.assert_not_called()
        acting = admin
        self.assertEqual(api.get("/api/production").status_code, 200)
        self.assertEqual(api.get(desk + "files/original-0").content, raw)
        self.assertEqual(api.post(desk + "approve").status_code, 422)
        t4 = {"gpu": "T4", "vram": 16}
        high = {"gpu": "RTX 5090", "vram": 32, "ram": 64}
        self.assertEqual(
            api.post("/api/production/hardware", json=high).json()["fps"], 24
        )
        self.assertEqual(api.post(desk + "approve", json=t4).status_code, 422)
        self.assertEqual(
            api.post(desk + "hardware", json=high).json()["quality"], "cinema"
        )
        self.assertEqual(api.post(desk + "approve", json=high).status_code, 200)
        self.assertEqual(api.get(desk[:-1]).json()["hardware"]["gpu"], "RTX 5090")
        self.assertEqual(api.get(desk[:-1]).json()["state"], "production")
        for name in ["colab", "jupyter"]:
            nb = api.get(desk + "files/" + name + ".ipynb").json()
            self.assertIn(
                "Wan2.2-I2V-A14B-Diffusers", "".join(nb["cells"][1]["source"])
            )
            for cell in nb["cells"]:
                if cell["cell_type"] == "code":
                    src = "".join(cell["source"])
                    compile(src, "test", "exec")
                    self.assertNotIn("UNTRUSTED_CODE", src)
        version = api.get(desk[:-1]).json()["edition"]
        self.assertEqual(
            api.post(desk + "approve?rebuild=true", json=high).status_code, 200
        )
        self.assertNotEqual(api.get(desk[:-1]).json()["edition"], version)
        self.assertEqual(api.get(desk + "files/colab.ipynb").status_code, 200)
        current = api.get(desk[:-1]).json()
        self.assertEqual(current["review"]["reviewer"], "review")
        old = api.get(desk + "files/colab.ipynb").content
        with patch.object(
            production,
            "review_pair",
            return_value=({"approved": False, "issues": ["bad runtime"]}, "review"),
        ):
            self.assertEqual(
                api.post(desk + "approve?rebuild=true", json=high).status_code, 200
            )
        self.assertEqual(api.get(desk + "files/colab.ipynb").content, old)
        self.assertEqual(api.get(desk[:-1]).json()["hardware"]["gpu"], "RTX 5090")
        path_mp4 = Path(tmp) / "ad.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=blue:s=108x192:r=30:d=5",
                str(path_mp4),
            ],
            check=True,
        )
        master = path_mp4.read_bytes()
        self.assertEqual(
            api.post(desk + "upload", files={"file": ("bad.mp4", b"bad")}).status_code,
            422,
        )
        r = api.post(desk + "upload", files={"file": ("ad.mp4", master)})
        self.assertEqual(r.status_code, 200, r.text)
        draft = api.get(desk[:-1]).json()["draft"]
        self.assertEqual(api.post(desk + "send?draft=stale").status_code, 409)
        acting = owner
        self.assertEqual(api.get(path + "preview").status_code, 404)
        self.assertEqual(api.get(desk + "files/master").status_code, 403)
        self.assertNotIn("folder", api.get(path + "order").text)
        acting = admin
        send = desk + "send?draft=" + draft
        self.assertEqual(api.post(send).status_code, 422)
        self.assertEqual(
            api.post(send, json={"product": True, "scenes": []}).status_code, 422
        )
        self.assertEqual(
            api.post(send, json={"product": False, "scenes": [1]}).status_code, 422
        )
        self.assertEqual(
            api.post(send, json={"product": True, "scenes": [1]}).status_code, 200
        )
        self.assertEqual(api.post(desk + "send?draft=" + draft).status_code, 409)
        self.assertEqual(mail.call_count, 2)
        acting = owner
        self.assertEqual(api.get(path + "preview").status_code, 200)
        self.assertNotEqual(api.get(path + "preview").content, master)
        self.assertNotEqual(api.get(path + "final").status_code, 200)
        self.assertEqual(api.post(path + "accept").status_code, 200)
        self.assertEqual(api.post(path + "test-pay").status_code, 200)
        self.assertEqual(api.get(path + "final").content, master)
