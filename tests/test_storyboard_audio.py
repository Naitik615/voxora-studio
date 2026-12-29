import json
import unittest
from unittest.mock import patch, MagicMock
from uuid import uuid4

from engines.storyboard_chat.audio import normalize_audio
from engines.storyboard_chat.engine import build_storyboard
from gateway.studio.router import StoryboardIn, update_storyboard
from engines.video_gen.audio_mix import mix_storyboard


class TestAudio(unittest.TestCase):
    def test_role_and_timing(self):
        scenes = [dict(seconds=2,audio=dict(dialogue=[
            dict(speaker="Wife",voice="female",text="Almost",start=-1,end=3),
            dict(speaker="Husband",voice="male",text="Hi",start=3,end=4)])),
            dict(seconds=4,audio=dict(dialogue=[
                dict(speaker="wife",voice="male",text="Ready",start=.5,end=2)],
                effects=[dict(cue="click",start=.4,end=.7)],duck_db=3))]
        normalize_audio(scenes)
        self.assertEqual(len(scenes[0]["audio"]["dialogue"]),1)
        self.assertEqual(scenes[0]["audio"]["dialogue"][0]["end"],2)
        self.assertEqual(scenes[1]["audio"]["dialogue"][0]["voice"],"female")
        self.assertEqual(scenes[1]["audio"]["duck_db"],-10)
        self.assertEqual(scenes[1]["audio"]["effects"][0]["start"],.4)

    def test_generate_and_save(self):
        scene=dict(seconds=5,visual="Husband reacts",audio=dict(music="silence",dialogue=[
            dict(speaker="Husband",voice="male",text="Wow",start=1,end=2)]))
        with patch("engines.storyboard_chat.engine._complete",return_value=json.dumps(dict(scenes=[scene],music_style="Strings"))):
            board=build_storyboard({},dict(duration_seconds=5),[])
        with patch("gateway.studio.router.db",return_value=MagicMock()),patch("gateway.studio.router.require_project"),patch("gateway.studio.router.compute_quote"):
            saved=update_storyboard(uuid4(),StoryboardIn(**board),uuid4())["storyboard"]
        self.assertEqual(saved,board)
        with self.assertRaisesRegex(ValueError,"Missing recorded asset"):
            mix_storyboard(board,{},'unused')

    def test_legacy(self):
        self.assertEqual(normalize_audio([{"seconds":2}]),[{"seconds":2}])
