import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import uuid4

from gateway import main
from gateway.core import jobs, remote_engines
from engines.video_gen.engine import _gpu_generate


class EngineRoutingTests(unittest.TestCase):
    def test_production_rejects_every_local_engine_entrypoint(self):
        with patch.object(remote_engines, "mac_engine_url", return_value=""), patch.object(remote_engines, "test_mode", return_value=False):
            for call in (
                lambda: remote_engines.run_build_3d([], Path("unused")),
                lambda: remote_engines.run_edit_3d(Path("unused"), "edit"),
                lambda: remote_engines.run_pixel_preview({}, [], Path("unused"), "bw"),
                lambda: remote_engines.run_video_gen({}, Path("unused"), Path("unused-preview")),
            ):
                with self.assertRaisesRegex(RuntimeError, "MAC_ENGINE_URL"):
                    call()

    def test_test_mode_preserves_local_execution(self):
        with patch.object(remote_engines, "mac_engine_url", return_value=""), patch.object(remote_engines, "test_mode", return_value=True), patch("engines.pixel_preview.engine.render_pixel_preview", return_value={"ok": True}) as render:
            self.assertEqual(remote_engines.run_pixel_preview({}, [], Path("unused"), "bw"), {"ok": True})
            render.assert_called_once()


class HealthTests(unittest.TestCase):
    def check_health(self, remote_url, response=None, offline=False, test=False):
        client = MagicMock()
        if offline:
            client.side_effect = RuntimeError("offline")
        else:
            client.return_value.status_code = 200
            client.return_value.json.return_value = response or {}
        with patch.object(main, "db") as db, patch.object(main, "setting", side_effect=lambda key: remote_url if key == "MAC_ENGINE_URL" else ""), patch.object(main, "test_mode", return_value=test), patch.object(main, "media_root", return_value=Path("/unused")), patch.object(main, "local_capabilities", return_value={"realitykit_ready": True, "ffmpeg_ready": True}) as local, patch("httpx.get", client):
            db.return_value.__enter__.return_value = MagicMock()
            result = main.health()
            if remote_url or not test:
                local.assert_not_called()
            return result

    def test_offline_remote_does_not_fall_back_to_local_readiness(self):
        result = self.check_health("http://engine", offline=True, test=True)
        self.assertFalse(result["mac_engine_node"]["online"])
        for engine in ("model_3d", "pixel_preview", "video_gen"):
            self.assertFalse(result["engines"][engine]["ready"])

    def test_online_node_is_not_proof_realitykit_is_available(self):
        result = self.check_health("http://engine", {"ok": True, "realitykit_ready": False, "ffmpeg_ready": True})
        self.assertFalse(result["engines"]["model_3d"]["ready"])
        self.assertTrue(result["engines"]["pixel_preview"]["ready"])

    def test_unconfigured_production_is_not_ready(self):
        self.assertFalse(self.check_health("")["engines"]["model_3d"]["ready"])

    def test_local_test_mode_uses_local_capabilities(self):
        self.assertTrue(self.check_health("", test=True)["engines"]["model_3d"]["ready"])


class DispatcherTests(unittest.TestCase):
    def test_unknown_kind_does_not_create_job(self):
        with patch.object(jobs, "db") as db:
            with self.assertRaises(ValueError):
                jobs.enqueue("typo", uuid4(), uuid4(), {}, MagicMock())
            db.assert_not_called()

    def run_failure(self, submission_failure=False, transition_failure=False):
        conn = MagicMock()
        if transition_failure:
            conn.execute.side_effect = [None, RuntimeError("transition failed"), None, None]
        pool = MagicMock()
        if submission_failure:
            pool.submit.side_effect = RuntimeError("executor unavailable")
        else:
            pool.submit.side_effect = lambda run: run()
        runner = MagicMock(side_effect=RuntimeError("render failed"))
        with patch.object(jobs, "db") as db, patch.dict(jobs._executors, {"video_gen": pool}), patch.object(jobs.logging, "exception"):
            db.return_value.__enter__.return_value = conn
            if submission_failure:
                with self.assertRaisesRegex(RuntimeError, "executor unavailable"):
                    jobs.enqueue("video_gen", uuid4(), uuid4(), {}, runner)
            else:
                jobs.enqueue("video_gen", uuid4(), uuid4(), {}, runner)
        statements = [call.args[0] for call in conn.execute.call_args_list]
        self.assertTrue(any("jobs SET state='failed'" in sql for sql in statements))
        self.assertTrue(any("production_orders SET state='failed'" in sql and "state IN ('queued', 'rendering')" in sql for sql in statements))
        if submission_failure or transition_failure:
            runner.assert_not_called()

    def test_rejected_submission_marks_job_and_order_failed(self):
        self.run_failure(submission_failure=True)

    def test_failed_running_transition_marks_job_and_order_failed(self):
        self.run_failure(transition_failure=True)

    def test_failed_runner_marks_job_and_order_failed(self):
        self.run_failure()


class VideoMetadataTests(unittest.TestCase):
    def test_remote_slideshow_is_not_reported_as_ai_video(self):
        import base64
        import tempfile

        response = MagicMock()
        response.json.return_value = {"video_base64": base64.b64encode(b"test-video").decode(), "renderer": "local_photo_motion", "ai_generation": False}
        with tempfile.TemporaryDirectory() as folder, patch("engines.video_gen.engine.setting", side_effect=lambda key: "https://worker/generate" if key == "GPU_URL" else "test-token"), patch("engines.video_gen.engine.httpx.Client") as client, patch("engines.video_gen.engine.subprocess.run"):
            client.return_value.__enter__.return_value.post.return_value = response
            info = _gpu_generate({"photos": [], "project_id": "test", "product": {}, "storyboard": {}}, Path(folder) / "video.mp4")
        self.assertEqual(info["kind"], "local_photo_motion")
        self.assertFalse(info["ai_generation"])


if __name__ == "__main__":
    unittest.main()
