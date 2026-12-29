import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from engines.storyboard_chat import engine


class Conversation(unittest.TestCase):
    def setUp(self):
        self.slots = dict(
            video_type="Reel",
            duration="15s",
            theme="Calm",
            audience="Gift buyers",
            goal="Visits",
            key_angles="Unbox then close-up",
            cta="Visit us",
            direction="Hindi dialogue. No music.",
        )
        self.brief = dict(slots=self.slots)

    def turn(self, message, **response):
        with patch.object(
            engine, "_complete", return_value=json.dumps(dict(reply="OK", **response))
        ):
            return engine.creative_turn({}, self.brief, [], message)

    def test_exploration_and_approval_are_separate(self):
        for text in [
            "Would blue work?",
            "Yes",
            "perfect",
            "not yet",
            "generate?",
            "generate but change the end",
        ]:
            turn = self.turn(
                text,
                intent="explore",
                slots={"theme": "Blue"},
                evidence={"theme": text},
                auto_generate=True,
            )
            self.assertEqual(turn["slots"], self.slots)
            self.assertFalse(turn["auto_generate"])
        self.assertTrue(self.turn("please generate the storyboard")["auto_generate"])
        self.slots.pop("audience")
        self.assertFalse(self.turn("generate", intent="explore")["auto_generate"])

    def test_corrections_need_evidence(self):
        result = self.turn(
            "Bro 1 min 30 sec, CTA nahi",
            intent="decide",
            slots=dict(
                duration="1 min 30 sec", cta="none", theme="Warm", audience="Everyone"
            ),
            evidence=dict(duration="1 min 30 sec", cta="CTA nahi", theme="warm"),
        )
        self.assertEqual(
            result["slots"], dict(self.slots, duration="90s", cta="No CTA")
        )
        self.assertIn("theme", result["reply"])
        self.assertEqual(result["understanding_pct"], 100)

    def test_clear_field_and_retain_other_choices(self):
        slots, pct = engine.compute_understanding(dict(theme="  "), self.slots)
        self.assertNotIn("theme", slots)
        self.assertEqual(slots["direction"], self.slots["direction"])
        self.assertEqual(pct, 86)
        for value in ("30 or 60", "0", "9:16", "4 min", "-12", "30fps"):
            result = self.turn(
                value,
                intent="decide",
                slots={"duration": value},
                evidence={"duration": value},
            )
            self.assertEqual(result["slots"]["duration"], "15s")
        self.assertEqual(engine.duration_seconds("1:30", 15), 90)

    def test_retry_preserves_decision_context_and_previous_storyboard(self):
        history = [dict(role="user", content="Never show hands")] + [
            dict(role="assistant", content="OK")
        ] * 26
        board = dict(scenes=[dict(visual="Bottle", seconds=15)])
        raw = json.dumps(
            dict(
                reply="Which shot?",
                intent="explore",
                choices=["Front", "Top", "Top", None],
            )
        )
        with patch.object(engine, "_complete", side_effect=["bad json", raw]) as call:
            result = engine.creative_turn(
                {}, self.brief, history, "What about shot one?", previous_board=board
            )
        self.assertEqual(call.call_count, 2)
        context = json.loads(call.call_args.args[1][0]["content"])
        self.assertEqual(context["previous_storyboard"], board)
        self.assertIn(history[0], context["conversation"])
        self.assertEqual(result["choices"], ["Front", "Top"])
        self.assertIn("2. Top", result["reply"])

    def test_incomplete_board_retried_without_losing_audio(self):
        scene = dict(
            visual="Bottle",
            seconds=30,
            audio=dict(dialogue=[dict(text="Hello", start=24, end=30)]),
        )
        with patch.object(
            engine,
            "_complete",
            side_effect=['{"scenes":[{}]}', json.dumps(dict(scenes=[scene]))],
        ) as call:
            board = engine.build_storyboard(
                {}, self.brief, [], previous_board={"summary": "Prior"}
            )
        self.assertEqual(call.call_count, 2)
        self.assertEqual(
            json.loads(call.call_args.args[1][0]["content"])["previous_storyboard"][
                "summary"
            ],
            "Prior",
        )
        cue = board["scenes"][0]["audio"]["dialogue"][0]
        self.assertEqual((cue["start"], cue["end"]), (12, 15))

    def test_whole_ad_exclusions_survive_model_omissions(self):
        turn = self.turn(
            "Handle then full reveal. No voices. No music.", intent="decide"
        )
        self.assertEqual(turn["slots"]["speech"], "off")
        self.assertEqual(turn["slots"]["music"], "off")
        scene = dict(
            visual="Mug",
            seconds=15,
            audio=dict(
                music="Jazz", dialogue=[dict(text="Buy")], effects=[dict(cue="clink")]
            ),
        )
        with patch.object(
            engine, "_complete", return_value=json.dumps(dict(scenes=[scene]))
        ):
            audio = engine.build_storyboard({}, turn, [])["scenes"][0]["audio"]
        self.assertEqual(audio["dialogue"], [])
        self.assertEqual(audio["music"], "silence")
        self.assertEqual(audio["effects"][0]["cue"], "clink")

    def test_repeated_failure_stops_without_partial_board(self):
        for scenes in [
            [dict(seconds=5)],
            [dict(seconds=1, visual="Watch")] * 13,
            [None],
        ]:
            with patch.object(
                engine, "_complete", return_value=json.dumps(dict(scenes=scenes))
            ) as call:
                with self.assertRaises(HTTPException):
                    engine.build_storyboard({}, self.brief, [])
                self.assertEqual(call.call_count, 2)
