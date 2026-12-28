import io
import os
import json
import tempfile
import unittest
import render_video
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from render_video import (
    create_fallback_visual,
    get_visual,
    curiosity_curated_video,
    extract_nasa_plus_spacewalk_archive_items,
    resolve_nasa_plus_stream_url,
    nasa_plus_spacewalk_video,
    select_nasa_plus_spacewalk_page,
    curiosity_photo_source_order,
    is_curiosity_topic,
    is_iss_spacewalk_topic,
    iss_spacewalk_visual_queries,
    iss_spacewalk_context_visual_queries,
    iss_spacewalk_context_visual_brief,
    is_iss_archive_motion_eligible,
    iss_archive_source_order,
    iss_archive_segment_start,
    iss_curated_archive_video,
    remote_video_duration,
    render_remote_video_excerpt,
    is_verified_pixabay_credit,
    local_source_relevance_score,
    local_source_visual_gate,
    local_visual_quality_score,
    normalize_visual_qa_verdict,
    normalize_multiframe_visual_qa_verdict,
    configured_visual_qa_models,
    is_disallowed_iss_training_asset,
    visual_label_for_asset,
    openverse_tag_match_score,
    pixabay_tag_match_score,
    visual_query_variants,
    visual_matches_narration,
    is_mission_control_virtual_tour_mismatch,
    pixabay_video,
    validate_cinematic_motion_coverage,
    iss_visual_metadata_rejection_reason,
    select_thumbnail_visual,
)


class VisualSearchTests(unittest.TestCase):
    def test_rejects_generic_mission_control_virtual_tour_for_flight_controller_shot(self):
        candidate = Path("nasa_scene_06_shot_02.mp4")
        credit = {
            "filename": candidate.name,
            "source": "NASA Image and Video Library",
            "creator": "JSC",
            "source_url": "https://images.nasa.gov/details/jsc2021m000790_JSC_MCC",
            "notes": (
                "NASA library title: Johnson Space Center Mission Control Center Capabilities. "
                "A virtual tour of the JSC Mission Control Center."
            ),
        }
        shot = {
            "narration": "Ground controllers review ISS repair telemetry at their consoles.",
            "search_query": "NASA ISS flight controllers mission control consoles",
            "visual_prompt": "Visible flight controllers at active consoles, not a map-only display.",
        }
        with patch("render_video.CREDITS", [credit]):
            self.assertTrue(is_mission_control_virtual_tour_mismatch(candidate, shot))

    def test_allows_mission_control_clip_with_item_specific_operational_source(self):
        candidate = Path("nasa_live_iss_controller_test.mp4")
        credit = {
            "filename": candidate.name,
            "source": "NASA Image and Video Library",
            "creator": "NASA",
            "source_url": "https://images.nasa.gov/details/iss-motor-test-live",
            "notes": "ISS flight controllers monitor a documented pump motor spin-up test.",
        }
        shot = {
            "narration": "Ground controllers briefly spin up the spare pump module motors.",
            "search_query": "ISS flight controllers pump motor spin up test",
            "visual_prompt": "NASA controllers monitoring the actual pump test at consoles.",
        }
        with patch("render_video.CREDITS", [credit]):
            self.assertFalse(is_mission_control_virtual_tour_mismatch(candidate, shot))

    def setUp(self):
        render_video._VISION_DISABLED_REASON = ""
        render_video._VISION_DISABLED_MODELS.clear()
        render_video._VISION_CLIENT = None

    def test_black_hole_search_expands_to_cinematic_subject_terms(self):
        variants = visual_query_variants({
            "search_query": "Black hole accretion disk and event horizon"
        })
        joined = " | ".join(variants).lower()
        self.assertIn("black hole", joined)
        self.assertIn("accretion disk", joined)
        self.assertIn("gravitational lensing", joined)
        self.assertIn("event horizon", joined)

    def test_pixabay_fused_blackhole_tag_matches_two_word_search(self):
        score = pixabay_tag_match_score(
            "black hole accretion disk",
            "blackhole, accretion, disk, deep space",
        )
        self.assertGreaterEqual(score, 4)

    def test_unrelated_pixabay_tags_do_not_match_black_hole_search(self):
        score = pixabay_tag_match_score(
            "black hole accretion disk",
            "forest, landscape, mountain, sunset",
        )
        self.assertLess(score, 2)


    def test_openverse_scores_direct_black_hole_metadata(self):
        score = openverse_tag_match_score(
            "M87 black hole event horizon",
            {
                "title": "Event Horizon Telescope image of M87",
                "tags": [{"name": "black hole"}, {"name": "accretion disk"}],
            },
        )
        self.assertGreaterEqual(score, 3)

    def test_visual_qa_accepts_a_list_containing_one_verdict(self):
        verdict = normalize_visual_qa_verdict(
            '[{"relevant": true, "score": 0.94, "visual_quality": 0.88, "depicted": "black hole"}]'
        )
        self.assertTrue(verdict["relevant"])
        self.assertEqual(verdict["score"], 0.94)
        self.assertEqual(verdict["visual_quality"], 0.88)

    def test_visual_qa_list_fails_closed_if_any_frame_is_irrelevant(self):
        verdict = normalize_visual_qa_verdict([
            {"relevant": True, "score": 0.91, "visual_quality": 0.9},
            {"relevant": False, "score": 0.20, "visual_quality": 0.8},
        ])
        self.assertFalse(verdict["relevant"])
        self.assertEqual(verdict["score"], 0.20)

    def test_multiframe_visual_qa_requires_one_object_for_every_frame(self):
        with self.assertRaisesRegex(ValueError, "4 separate frame verdicts"):
            normalize_multiframe_visual_qa_verdict([
                {"relevant": True, "score": 0.92, "visual_quality": 0.9},
            ], expected_frames=4)
        with self.assertRaisesRegex(ValueError, "every sampled frame"):
            normalize_multiframe_visual_qa_verdict([
                {"relevant": True, "score": 0.92, "visual_quality": 0.9},
                "not-a-verdict",
                {"relevant": True, "score": 0.91, "visual_quality": 0.9},
                {"relevant": True, "score": 0.91, "visual_quality": 0.9},
            ], expected_frames=4)

    def test_multiframe_visual_qa_rejects_a_clip_if_any_sample_is_irrelevant(self):
        verdict = normalize_multiframe_visual_qa_verdict([
            {"relevant": True, "score": 0.94, "visual_quality": 0.92, "depicted": "ISS EVA"},
            {"relevant": True, "score": 0.91, "visual_quality": 0.90, "depicted": "ISS EVA"},
            {"relevant": False, "score": 0.12, "visual_quality": 0.88, "depicted": "studio host"},
            {"relevant": True, "score": 0.93, "visual_quality": 0.91, "depicted": "ISS EVA"},
        ], expected_frames=4)
        self.assertFalse(verdict["relevant"])
        self.assertEqual(verdict["score"], 0.12)

    def test_curiosity_topic_uses_curated_mars_media(self):
        self.assertTrue(is_curiosity_topic(
            "Scientific exploration and operations of the Curiosity Mars rover"
        ))
        self.assertFalse(is_curiosity_topic("Perseverance rover finds an ancient lake"))

    def test_curiosity_boxwork_queries_prioritize_nasa_boxwork_panoramas(self):
        choices = curiosity_photo_source_order("Curiosity boxwork ridges and geological patterns")
        self.assertEqual(choices[0], "PIA26696")
        self.assertIn("PIA26559", choices)

    def test_curiosity_gale_crater_queries_prioritize_the_2026_panorama(self):
        choices = curiosity_photo_source_order("Gale crater valley panorama and Mount Sharp")
        self.assertEqual(choices[0], "PIA26781")

    def test_curiosity_track_queries_prioritize_the_rover_tracks_panorama(self):
        choices = curiosity_photo_source_order("Curiosity rover tracks while driving across Mars")
        self.assertEqual(choices[0], "PIA26471")

    def test_curiosity_motion_streams_a_bounded_six_second_cut_without_full_download(self):
        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory) / "assets"
            output = Path(directory) / "output"
            assets.mkdir()
            output.mkdir()

            def fake_ffmpeg(command):
                Path(command[-1]).write_bytes(b"valid NASA motion clip" * 1000)

            with (
                patch("render_video.ASSETS", assets),
                patch("render_video.OUT", output),
                patch("render_video._CURIOSITY_VIDEO_COUNT", 0),
                patch("render_video._CURIOSITY_VIDEO_SCENES_USED", set()),
                patch("render_video._curiosity_cached_source", side_effect=AssertionError("full master must not be downloaded")),
                patch("render_video.run", side_effect=fake_ffmpeg) as ffmpeg,
                patch("render_video.media_duration", return_value=6.0),
                patch("render_video.add_credit") as add_credit,
            ):
                result = curiosity_curated_video("Curiosity Mars rover landscape", 1, 1)
                self.assertIsNotNone(result)
                self.assertTrue(result.is_file())
                command = ffmpeg.call_args.args[0]
                self.assertIn("-ss", command)
                self.assertIn("-rw_timeout", command)
                self.assertIn("-t", command)
                self.assertIn("https://assets.science.nasa.gov/content/dam/science/cds/svs/a030000/a031300/a031343/mars_PIA26552_zoom_and_pan_1080p30.mp4", command)
                self.assertEqual(add_credit.call_count, 1)

    def test_curiosity_motion_stream_failure_is_skipped_and_does_not_leave_a_partial_file(self):
        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory) / "assets"
            output = Path(directory) / "output"
            assets.mkdir()
            output.mkdir()
            with (
                patch("render_video.ASSETS", assets),
                patch("render_video.OUT", output),
                patch("render_video._CURIOSITY_VIDEO_COUNT", 0),
                patch("render_video.run", side_effect=RuntimeError("remote source timed out")),
                patch("render_video.add_credit") as add_credit,
            ):
                result = curiosity_curated_video("Curiosity Mars rover landscape", 1, 1)

        self.assertIsNone(result)
        self.assertEqual(list(assets.glob("*.mp4")), [])
        add_credit.assert_not_called()

    def test_iss_spacewalk_topic_is_detected_for_mission_specific_visuals(self):
        self.assertTrue(is_iss_spacewalk_topic(
            "Astronauts Complete First Spacewalk for Thermal Repairs"
        ))
        self.assertFalse(is_iss_spacewalk_topic("NASA Webb Little Red Dots and QSO1"))

    def test_broad_iss_spacewalk_topic_uses_mission_specific_visuals(self):
        self.assertTrue(is_iss_spacewalk_topic("International Space Station spacewalk repairs"))
        self.assertTrue(is_iss_spacewalk_topic("ISS spacewalk maintenance"))
        self.assertFalse(is_iss_spacewalk_topic("NASA Webb Little Red Dots and QSO1"))

    def test_spacewalk_queries_target_the_stuck_pump_connector(self):
        queries = iss_spacewalk_visual_queries({
            "search_query": "ISS ammonia quick disconnect fluid line pump module",
            "narration": "A stubborn spool positioning clamp blocked the fluid line.",
        })
        self.assertTrue(any("quick disconnect" in item.lower() for item in queries))
        self.assertTrue(any("pump module" in item.lower() for item in queries))

    def test_local_source_gate_matches_actual_source_metadata_not_query_echo(self):
        credit = {
            "type": "NASA image",
            "source": "NASA Image and Video Library",
            "creator": "NASA/JSC",
            "source_url": "https://images.nasa.gov/details/example",
            "notes": "NASA library title: NASA astronaut Anil Menon outside the International Space Station during a spacewalk.",
        }
        shot = {"search_query": "Anil Menon ISS spacewalk handrail"}
        self.assertGreaterEqual(local_source_relevance_score(credit, shot), 3)

    def test_iss_spacewalk_visual_fallback_creates_labelled_original_art(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("render_video.ASSETS", Path(directory)), patch(
                "render_video._CURRENT_TOPIC", "Christmas Eve ISS spacewalk repairs"
            ), patch("render_video.add_credit") as add_credit:
                path = create_fallback_visual(
                    {"search_query": "ISS spacewalk astronaut ammonia fluid line"},
                    1,
                    1,
                )
                self.assertTrue(path.is_file())
                with Image.open(path) as image:
                    self.assertEqual(image.size, (1080, 1920))
                self.assertIn("original iss explanatory reconstruction", add_credit.call_args.args[0].lower())
                notes = add_credit.call_args.args[-1].lower()
                self.assertIn("not archival footage", notes)
                self.assertIn("station truss", notes)
                self.assertIn("solar arrays", notes)
                self.assertIn("iss extravehicular-activity reconstruction", notes)
                self.assertIn("external fluid-line service point", notes)
                self.assertIn("illustrative reconstruction", notes)
                self.assertIn("not a nasa photograph", notes)

    def test_local_source_gate_rejects_unrelated_asset_metadata(self):
        credit = {
            "type": "NASA image",
            "source": "NASA Image and Video Library",
            "creator": "NASA/JPL",
            "source_url": "https://images.nasa.gov/details/landscape",
            "notes": "NASA library title: Curiosity rover panorama of Gale Crater.",
        }
        shot = {"search_query": "ISS ammonia pump module cooling loop"}
        self.assertLess(local_source_relevance_score(credit, shot), 2)


    @staticmethod
    def _pixabay_video_credit(**updates):
        credit = {
            "type": "Pixabay stock video",
            "filename": "pixabay_scene_01_shot_01.mp4",
            "source": "Pixabay",
            "creator": "SpaceMediaCreator",
            "license": "Pixabay Content License; verify current license and item page before publication",
            "source_url": "https://pixabay.com/videos/id-1234567/",
            "notes": (
                "Pixabay API tags: ISS, astronaut, solar array, pump connector. "
                "Video dimensions: 1920x1080; duration: 18 seconds."
            ),
        }
        credit.update(updates)
        return credit

    def test_verified_pixabay_video_item_page_is_approved(self):
        self.assertTrue(is_verified_pixabay_credit(self._pixabay_video_credit()))

    def test_verified_pixabay_image_item_page_is_approved(self):
        credit = {
            "type": "Pixabay stock image",
            "filename": "pixabay_image_scene_01_shot_01.jpg",
            "source": "Pixabay",
            "creator": "SpaceMediaCreator",
            "license": "Pixabay Content License",
            "source_url": "https://pixabay.com/photos/space-station-iss-1234567/",
            "notes": "Pixabay API tags: ISS, astronaut, solar array.",
        }
        self.assertTrue(is_verified_pixabay_credit(credit))

    def test_pixabay_search_pages_are_not_valid_item_attribution(self):
        for url in (
            "https://pixabay.com/videos/search/space/",
            "https://pixabay.com/images/search/astronaut/",
            "https://evil.example/videos/id-1234567/",
            "http://pixabay.com/videos/id-1234567/",
        ):
            with self.subTest(url=url):
                self.assertFalse(
                    is_verified_pixabay_credit(self._pixabay_video_credit(source_url=url))
                )

    def test_pixabay_credit_requires_named_creator_and_content_license(self):
        cases = (
            {"creator": ""},
            {"creator": "Pixabay contributor"},
            {"creator": "Unknown"},
            {"license": "Pixabay media"},
            {"source": "Unknown stock site"},
            {"type": "Unverified video"},
        )
        for changes in cases:
            with self.subTest(changes=changes):
                self.assertFalse(
                    is_verified_pixabay_credit(self._pixabay_video_credit(**changes))
                )

    def test_pixabay_api_tags_support_real_metadata_relevance_without_query_echo(self):
        credit = self._pixabay_video_credit()
        score = local_source_relevance_score(
            credit, {"search_query": "ISS astronaut solar array"}
        )
        self.assertGreaterEqual(score, 3)
        unrelated = self._pixabay_video_credit(
            notes="Pixabay API tags: forest, mountain, river, sunset."
        )
        self.assertLess(
            local_source_relevance_score(
                unrelated, {"search_query": "ISS astronaut solar array"}
            ),
            2,
        )

    def test_local_visual_quality_score_accepts_normalized_360x640_qa_frame(self):
        frame = Image.new("RGB", (360, 640), (8, 18, 34))
        draw = ImageDraw.Draw(frame)
        for x in range(0, 360, 24):
            draw.line((x, 0, x, 640), fill=(80, 135, 190), width=4)
        for y in range(0, 640, 24):
            draw.line((0, y, 360, y), fill=(55, 110, 170), width=3)
        draw.ellipse(
            (90, 180, 270, 360),
            fill=(245, 185, 90),
            outline=(255, 240, 210),
            width=5,
        )
        self.assertGreaterEqual(local_visual_quality_score([frame]), 0.42)

    def test_local_source_gate_rejects_video_when_semantic_review_is_offline(self):
        credit = self._pixabay_video_credit()
        with patch("render_video.CREDITS", [credit]), patch(
            "render_video._VISION_DISABLED_REASON", "Gemini review unavailable"
        ), patch("render_video.local_source_relevance_score", return_value=4), patch(
            "render_video.local_visual_quality_score", return_value=0.83
        ) as quality:
            accepted = local_source_visual_gate(
                Path(credit["filename"]),
                {"search_query": "ISS astronaut solar array"},
                [],
                1,
                1,
            )
        self.assertFalse(accepted)
        quality.assert_not_called()

    def test_local_source_gate_rejects_pixabay_search_page_even_when_quality_is_high(self):
        credit = self._pixabay_video_credit(
            source_url="https://pixabay.com/videos/search/space/"
        )
        with patch("render_video.CREDITS", [credit]), patch(
            "render_video._VISION_DISABLED_REASON", "Gemini review unavailable"
        ), patch("render_video.local_source_relevance_score", return_value=4), patch(
            "render_video.local_visual_quality_score", return_value=0.99
        ) as quality:
            accepted = local_source_visual_gate(
                Path(credit["filename"]),
                {"search_query": "ISS astronaut solar array"},
                [],
                1,
                1,
            )
        self.assertFalse(accepted)
        quality.assert_not_called()


    def test_iss_moving_footage_is_tried_before_any_nasa_still(self):
        events = []
        clip = Path("pixabay_scene_01_shot_01.mp4")
        with patch("render_video._CURRENT_TOPIC", "ISS spacewalk pump repairs"), patch(
            "render_video.is_iss_spacewalk_topic", return_value=True
        ), patch(
            "render_video.iss_spacewalk_visual_queries",
            return_value=["NASA ISS astronaut spacewalk pump connector", "NASA ISS fluid line repair"],
        ), patch(
            "render_video.visual_query_variants", return_value=["ISS astronaut pump connector"]
        ), patch(
            "render_video.nasa_video", side_effect=lambda *args: events.append("nasa-video") or None
        ), patch(
            "render_video.pixabay_video", side_effect=lambda *args: events.append("pixabay-video") or clip
        ), patch(
            "render_video.visual_matches_narration", return_value=True
        ), patch("render_video.nasa_image") as nasa_image:
            selected, kind = get_visual(
                {"search_query": "ISS astronaut pump connector"}, 1, 1
            )

        self.assertEqual(selected, clip)
        self.assertEqual(kind, "video")
        self.assertEqual(events, ["nasa-video", "nasa-video", "pixabay-video"])
        nasa_image.assert_not_called()


    def test_contextual_archive_motion_is_used_only_after_exact_shots_fail(self):
        events = []
        context_clip = Path("pixabay_scene_02_shot_01.mp4")
        with (
            patch("render_video._CURRENT_TOPIC", "ISS spacewalk ammonia pump repair"),
            patch("render_video._ISS_MOTION_SCENES_USED", set()),
            patch("render_video.is_iss_spacewalk_topic", return_value=True),
            patch("render_video.iss_spacewalk_visual_queries", return_value=["NASA exact mission spacewalk"]),
            patch("render_video.iss_spacewalk_context_visual_queries", return_value=["ISS astronaut spacewalk exterior"]),
            patch("render_video.iss_spacewalk_context_visual_brief", return_value="CONTEXTUAL ARCHIVE B-ROLL ONLY: astronaut performing an EVA outside the ISS."),
            patch("render_video.nasa_plus_spacewalk_video", return_value=None),
            patch("render_video.nasa_video", side_effect=lambda *args, **kwargs: events.append(("nasa", kwargs.get("context_only", False))) or None),
            patch("render_video.visual_query_variants", return_value=["ISS spacewalk"]),
            patch("render_video.pixabay_video", side_effect=lambda *args, **kwargs: (
                events.append(("pixabay", kwargs.get("context_only", False))) or
                (context_clip if kwargs.get("context_only") else None)
            )),
            patch("render_video.visual_matches_narration", return_value=True) as visual_qa,
            patch("render_video.nasa_image") as nasa_image,
        ):
            selected, kind = get_visual({"search_query": "ISS pump repair"}, 2, 1)

        self.assertEqual((selected, kind), (context_clip, "video"))
        self.assertEqual(events[-1], ("pixabay", True))
        self.assertEqual(visual_qa.call_args.args[1]["visual_role"], "contextual_archive")
        self.assertIn("contextual archive", visual_qa.call_args.args[1]["narration"].lower())
        nasa_image.assert_not_called()

    def test_general_topics_try_nasa_motion_before_pixabay_motion(self):
        clip = Path("nasa_scene_01_shot_01.mp4")
        with patch("render_video._CURRENT_TOPIC", "A new exoplanet atmosphere discovered"), patch(
            "render_video.is_iss_spacewalk_topic", return_value=False
        ), patch("render_video.is_curiosity_topic", return_value=False), patch(
            "render_video.visual_query_variants", return_value=["exoplanet atmosphere telescope spectrum"]
        ), patch(
            "render_video.nasa_video", return_value=clip
        ) as nasa_video, patch(
            "render_video.pixabay_video"
        ) as pixabay_video, patch(
            "render_video.visual_matches_narration", return_value=True
        ):
            selected, kind = get_visual(
                {"search_query": "exoplanet atmosphere telescope spectrum"}, 1, 1
            )

        self.assertEqual(selected, clip)
        self.assertEqual(kind, "video")
        nasa_video.assert_called_once()
        pixabay_video.assert_not_called()

    def test_qso1_curated_still_searches_relevant_stock_video_before_returning_image(self):
        events = []
        curated = Path("nasa_curated_scene_01_shot_01.jpg")
        clip = Path("pixabay_scene_01_shot_01.mp4")
        with patch("render_video._CURRENT_TOPIC", "nasa webb little red dots and qso1"), patch(
            "render_video.curated_lrd_visual", return_value=(curated, "image")
        ), patch("render_video.ENABLE_AI_VIDEO", False), patch(
            "render_video.visual_query_variants",
            return_value=["QSO1 Webb deep field black hole", "NASA black hole accretion disk"],
        ), patch(
            "render_video.nasa_video",
            side_effect=lambda query, *args: events.append(("nasa", query)) or None,
        ), patch(
            "render_video.pixabay_video",
            side_effect=lambda query, *args: events.append(("pixabay", query))
            or (clip if query == "NASA black hole accretion disk" else None),
        ), patch(
            "render_video.visual_matches_narration", return_value=True
        ), patch("render_video.discard_visual") as discard:
            selected, kind = get_visual(
                {
                    "search_query": "QSO1 Webb deep field black hole",
                    "visual_prompt": "A red compact galaxy and black hole in a Webb deep field",
                },
                1,
                1,
            )

        self.assertEqual(selected, clip)
        self.assertEqual(kind, "video")
        self.assertEqual(
            [provider for provider, _ in events],
            ["nasa", "nasa", "pixabay", "pixabay"],
        )
        discard.assert_called_once_with(curated)

    def test_qso1_retains_curated_still_only_after_motion_candidates_fail_qa(self):
        curated = Path("nasa_curated_scene_01_shot_01.jpg")
        rejected = Path("nasa_scene_01_shot_01.mp4")
        with patch("render_video._CURRENT_TOPIC", "nasa webb little red dots and qso1"), patch(
            "render_video.curated_lrd_visual", return_value=(curated, "image")
        ), patch("render_video.ENABLE_AI_VIDEO", False), patch(
            "render_video.visual_query_variants", return_value=["QSO1 Webb deep field black hole"]
        ), patch("render_video.nasa_video", return_value=rejected), patch(
            "render_video.pixabay_video", return_value=None
        ), patch("render_video.visual_matches_narration", return_value=False), patch(
            "render_video.discard_visual"
        ) as discard:
            selected, kind = get_visual(
                {"search_query": "QSO1 Webb deep field black hole"}, 1, 1
            )

        self.assertEqual(selected, curated)
        self.assertEqual(kind, "image")
        discard.assert_called_once_with(rejected)

    @staticmethod
    def _motion_scenes(video_scene_numbers, scene_count=7):
        scenes = []
        for scene_no in range(1, scene_count + 1):
            shots = []
            for shot_no in range(1, 3):
                is_video = scene_no in video_scene_numbers and shot_no == 1
                shots.append({
                    "asset": (
                        f"assets/scene_{scene_no:02}_shot_{shot_no:02}.mp4"
                        if is_video else f"assets/scene_{scene_no:02}_shot_{shot_no:02}.jpg"
                    ),
                    "kind": "video" if is_video else "image",
                })
            scenes.append({"scene_no": scene_no, "shots": shots})
        return scenes

    def test_cinematic_motion_policy_accepts_four_moving_beats_across_four_scenes(self):
        report = validate_cinematic_motion_coverage(self._motion_scenes({1, 3, 5, 7}))
        self.assertTrue(report["passed"])
        self.assertEqual(report["motion_beats"], 4)
        self.assertEqual(report["motion_scenes"], 4)

    def test_cinematic_motion_policy_rejects_zero_video_slideshow(self):
        report = validate_cinematic_motion_coverage(self._motion_scenes(set()))
        self.assertFalse(report["passed"])
        self.assertEqual(report["motion_beats"], 0)
        self.assertIn("requires at least 4 moving beats", report["message"])

    def test_cinematic_motion_policy_rejects_motion_concentrated_in_too_few_scenes(self):
        scenes = self._motion_scenes(set())
        for scene_index in (0, 1):
            for shot in scenes[scene_index]["shots"]:
                shot["kind"] = "video"
                shot["asset"] = f"assets/scene_{scene_index + 1:02}_{shot['asset'].split('_shot_')[1].split('.')[0]}.mp4"
        report = validate_cinematic_motion_coverage(scenes)
        self.assertFalse(report["passed"])
        self.assertEqual(report["motion_beats"], 4)
        self.assertEqual(report["motion_scenes"], 2)

    def test_compact_cut_accepts_three_moving_beats_across_three_of_four_scenes(self):
        scenes = self._motion_scenes({1, 2, 4}, scene_count=4)
        report = validate_cinematic_motion_coverage(scenes)
        self.assertTrue(report["passed"])
        self.assertEqual(report["expected_visual_beats"], 8)
        self.assertEqual(report["motion_beats"], 3)
        self.assertEqual(report["motion_scenes"], 3)

    def test_compact_cut_rejects_two_clips_or_motion_concentrated_in_two_scenes(self):
        scenes = self._motion_scenes({1, 2}, scene_count=4)
        report = validate_cinematic_motion_coverage(scenes)
        self.assertFalse(report["passed"])
        self.assertEqual(report["motion_beats"], 2)
        self.assertIn("requires at least 3 moving beats across 3 different scenes", report["message"])

    def test_standard_cut_can_retry_compact_only_when_three_scenes_have_accepted_motion(self):
        scenes = self._motion_scenes({1, 3, 5})
        report = validate_cinematic_motion_coverage(scenes)
        self.assertFalse(report["passed"])
        self.assertTrue(render_video.should_adapt_to_compact_cut(report, scenes))
        self.assertFalse(
            render_video.should_adapt_to_compact_cut(report, scenes, adaptive_attempt=True)
        )


    def test_ultra_short_motion_policy_accepts_one_real_clip_in_two_scenes(self):
        scenes = self._motion_scenes({1}, scene_count=2)
        report = validate_cinematic_motion_coverage(scenes)
        self.assertTrue(report["passed"])
        self.assertEqual(report["motion_beats"], 1)
        self.assertEqual(report["motion_scenes"], 1)

    def test_ultra_short_retry_requires_one_motion_scene_and_three_real_stills(self):
        scenes = self._motion_scenes({1})
        credits = []
        for scene_no, scene in enumerate(scenes, 1):
            for shot_no, shot in enumerate(scene["shots"], 1):
                if shot["kind"] == "image":
                    filename = Path(shot["asset"]).name
                    shot["asset"] = f"assets/{filename}"
                    credits.append({
                        "type": "NASA image",
                        "filename": filename,
                        "source": "NASA Image and Video Library",
                        "creator": "NASA/JSC",
                        "license": "NASA media; public domain",
                        "source_url": f"https://images.nasa.gov/details/{filename}",
                        "notes": "NASA source image.",
                    })
        report = validate_cinematic_motion_coverage(scenes)
        self.assertFalse(report["passed"])
        self.assertTrue(
            render_video.should_adapt_to_ultra_short_cut(report, scenes, credits)
        )
        self.assertFalse(
            render_video.should_adapt_to_ultra_short_cut(
                report, scenes, credits, adaptive_attempt=True
            )
        )
        # Two stills only cannot be promoted as an ultra-short visual package.
        self.assertFalse(
            render_video.should_adapt_to_ultra_short_cut(
                report, scenes, credits[:2]
            )
        )

    def test_cinematic_motion_policy_rejects_video_file_mislabeled_as_still(self):
        scenes = self._motion_scenes({1, 3, 5, 7})
        scenes[0]["shots"][1]["asset"] = "assets/hidden_video.mp4"
        report = validate_cinematic_motion_coverage(scenes)
        self.assertFalse(report["passed"])
        self.assertIn("labelled image", report["message"])


    def test_curiosity_motion_video_is_limited_to_one_accepted_beat_per_scene(self):
        clip = Path("nasa_curiosity_svs_scene_01_shot_01.mp4")
        still = Path("nasa_curiosity_curated_scene_01_shot_01.jpg")
        with (
            patch("render_video._CURRENT_TOPIC", "Curiosity Mars rover operations"),
            patch("render_video._CURIOSITY_VIDEO_COUNT", 1),
            patch("render_video._CURIOSITY_VIDEO_SCENES_USED", set()),
            patch("render_video.curiosity_curated_visuals", return_value=[(clip, "video"), (still, "image")]),
            patch("render_video.visual_matches_narration", side_effect=[False, True]),
            patch("render_video.discard_visual") as discard,
        ):
            selected, kind = get_visual({"search_query": "Curiosity Mars rover landscape"}, 1, 1)
            self.assertEqual(render_video._CURIOSITY_VIDEO_COUNT, 0)
            self.assertNotIn(1, render_video._CURIOSITY_VIDEO_SCENES_USED)

        self.assertEqual((selected, kind), (still, "image"))
        discard.assert_called_once_with(clip)

    def test_curiosity_motion_scene_is_locked_only_after_visual_qa_passes(self):
        clip = Path("nasa_curiosity_svs_scene_02_shot_01.mp4")
        with (
            patch("render_video._CURRENT_TOPIC", "Curiosity Mars rover operations"),
            patch("render_video._CURIOSITY_VIDEO_COUNT", 1),
            patch("render_video._CURIOSITY_VIDEO_SCENES_USED", set()),
            patch("render_video.curiosity_curated_visuals", return_value=[(clip, "video")]),
            patch("render_video.visual_matches_narration", return_value=True),
        ):
            selected, kind = get_visual({"search_query": "Curiosity Mars rover landscape"}, 2, 1)
            self.assertIn(2, render_video._CURIOSITY_VIDEO_SCENES_USED)

        self.assertEqual((selected, kind), (clip, "video"))


    def test_nasa_plus_page_selection_prefers_spacewalk_102_for_christmas_eve_connector_story(self):
        items = [
            {
                "title": {"rendered": "U.S. Spacewalk 103"},
                "link": "https://plus.nasa.gov/scheduled-video/u-s-spacewalk-103/",
                "date": "2026-12-26T06:00:00",
                "content": {"rendered": "International Space Station pump module replacement coverage."},
            },
            {
                "title": {"rendered": "U.S. Spacewalk 102"},
                "link": "https://plus.nasa.gov/scheduled-video/u-s-spacewalk-102/",
                "date": "2026-12-24T06:00:00",
                "content": {"rendered": "Anil Menon and Joshua Kutryk worked on ISS ammonia cooling pump fluid lines."},
            },
        ]
        selected = select_nasa_plus_spacewalk_page(
            items, "Christmas Eve spacewalk disrupted by a finicky connector on the ISS"
        )
        self.assertIsNotNone(selected)
        self.assertEqual(selected[0], "U.S. Spacewalk 102")
        self.assertIn("u-s-spacewalk-102", selected[1])

    def test_nasa_plus_archive_extractor_finds_official_spacewalk_links(self):
        archive_url = "https://plus.nasa.gov/scheduled-video/"
        page_html = (
            '<a href="/scheduled-video/u-s-spacewalk-103/">U.S. Spacewalk 103</a>'
            '<a href="/scheduled-video/u-s-spacewalk-102/">U.S. Spacewalk 102</a>'
            '<a href="https://example.org/scheduled-video/fake-spacewalk/">Fake Spacewalk</a>'
        )
        items = extract_nasa_plus_spacewalk_archive_items(page_html, archive_url)
        selected = select_nasa_plus_spacewalk_page(
            items, "Christmas Eve spacewalk disrupted by a finicky connector on the ISS"
        )
        self.assertEqual(len(items), 2)
        self.assertIsNotNone(selected)
        self.assertEqual(selected[0], "U.S. Spacewalk 102")
        self.assertIn("u-s-spacewalk-102", selected[1])

    def test_streamlink_resolves_the_best_nasa_plus_variant(self):
        stream = Mock()
        stream.url = "https://cdn.plus.nasa.gov/spacewalk/1080p.m3u8"
        session = Mock()
        session.streams.return_value = {"1080p": stream, "best": stream}
        with patch("streamlink.Streamlink", return_value=session):
            resolved = resolve_nasa_plus_stream_url(
                "https://plus.nasa.gov/scheduled-video/u-s-spacewalk-102/"
            )
        self.assertEqual(resolved, stream.url)
        session.set_option.assert_any_call("http-timeout", 15)
        session.set_option.assert_any_call("stream-timeout", 20)

    def test_nasa_plus_video_cuts_a_bounded_clip_and_adds_official_credit(self):
        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory) / "assets"
            assets.mkdir()
            page_url = "https://plus.nasa.gov/scheduled-video/u-s-spacewalk-102/"
            page_html = (
                '<video id="main-video"><source src="https://cdn.plus.nasa.gov/spacewalk/master.m3u8" '
                'type="application/x-mpegURL"></video>'
            )
            def fake_ffmpeg(command):
                Path(command[-1]).write_bytes(b"NASA official spacewalk clip" * 1000)

            with (
                patch("render_video.ASSETS", assets),
                patch("render_video._CURRENT_TOPIC", "Christmas Eve ISS spacewalk connector repair"),
                patch("render_video._NASA_PLUS_DISABLED_REASON", ""),
                patch("render_video.nasa_plus_spacewalk_page", return_value=(
                    "U.S. Spacewalk 102", page_url,
                    "Anil Menon and Joshua Kutryk disconnect ISS ammonia pump fluid lines.",
                )),
                patch("render_video.resolve_nasa_plus_stream_url", return_value="https://cdn.plus.nasa.gov/spacewalk/master.m3u8"),
                patch("render_video.run", side_effect=fake_ffmpeg) as ffmpeg,
                patch("render_video.media_duration", return_value=6.0),
                patch("render_video.add_credit") as add_credit,
            ):
                result = nasa_plus_spacewalk_video("ISS pump connector", 1, 1)
                self.assertIsNotNone(result)
                self.assertTrue(result.is_file())
                command = ffmpeg.call_args.args[0]
                self.assertIn("-ss", command)
                self.assertIn("-rw_timeout", command)
                self.assertIn("-t", command)
                self.assertIn("https://cdn.plus.nasa.gov/spacewalk/master.m3u8", command)
                self.assertIn(page_url, " ".join(command))
                self.assertEqual(add_credit.call_count, 1)


    def test_nasa_plus_motion_budget_skips_used_scenes_and_stops_at_five(self):
        with (
            patch("render_video._NASA_PLUS_VIDEO_COUNT", 5),
            patch("render_video._NASA_PLUS_VIDEO_SCENES_USED", set()),
            patch("render_video.nasa_plus_spacewalk_page") as page_lookup,
        ):
            result = nasa_plus_spacewalk_video("ISS spacewalk pump repair", 6, 1)
        self.assertIsNone(result)
        page_lookup.assert_not_called()

        with (
            patch("render_video._NASA_PLUS_VIDEO_COUNT", 2),
            patch("render_video._NASA_PLUS_VIDEO_SCENES_USED", {3}),
            patch("render_video.nasa_plus_spacewalk_page") as page_lookup,
        ):
            result = nasa_plus_spacewalk_video("ISS spacewalk pump repair", 3, 2)
        self.assertIsNone(result)
        page_lookup.assert_not_called()

    def test_accepted_nasa_plus_motion_clip_marks_its_scene(self):
        clip = Path("nasa_plus_spacewalk_scene_03_shot_01.mp4")
        with (
            patch("render_video._CURRENT_TOPIC", "Christmas Eve ISS spacewalk connector repair"),
            patch("render_video._NASA_PLUS_VIDEO_COUNT", 1),
            patch("render_video._NASA_PLUS_VIDEO_SCENES_USED", set()),
            patch("render_video.iss_spacewalk_visual_queries", return_value=[]),
            patch("render_video.nasa_plus_spacewalk_video", return_value=clip),
            patch("render_video.visual_matches_narration", return_value=True),
        ):
            selected, kind = get_visual({"search_query": "ISS pump module"}, 3, 1)
            self.assertIn(3, render_video._NASA_PLUS_VIDEO_SCENES_USED)

        self.assertEqual((selected, kind), (clip, "video"))


    def test_pixabay_video_slug_page_is_verified_from_the_real_item_url(self):
        credit = {
            "type": "Pixabay stock video",
            "source": "Pixabay",
            "creator": "SpaceMediaCreator",
            "license": "Pixabay Content License",
            "source_url": "https://pixabay.com/videos/spacewalk-astronaut-iss-123456/",
        }
        self.assertTrue(is_verified_pixabay_credit(credit))

    def test_local_relevance_uses_visual_prompt_and_narration_tags(self):
        credit = {
            "type": "Pixabay stock video",
            "source": "Pixabay",
            "creator": "SpaceMediaCreator",
            "source_url": "https://pixabay.com/videos/spacewalk-astronaut-123456/",
            "notes": "Pixabay API tags: astronaut, spacewalk, connector, Anil, Menon, ammonia, line.",
        }
        shot = {
            "search_query": "ISS maintenance",
            "visual_prompt": "astronaut spacewalk connector",
            "narration": "Anil Menon disconnects the ammonia line.",
        }
        self.assertGreaterEqual(local_source_relevance_score(credit, shot), 5)

    def test_pixabay_video_rejects_360p_candidates_before_download(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "hits": [{
                "id": 123456,
                "user": "SpaceMediaCreator",
                "pageURL": "https://pixabay.com/videos/spacewalk-astronaut-123456/",
                "tags": "spacewalk, astronaut, ISS, pump",
                "duration": 18,
                "videos": {
                    "large": {
                        "url": "https://cdn.pixabay.com/video/spacewalk.mp4",
                        "width": 640,
                        "height": 360,
                    }
                },
            }]
        }
        with (
            patch("render_video.PIXABAY_API_KEY", "test-key"),
            patch("render_video._PIXABAY_DISABLED_REASON", ""),
            patch("render_video._PIXABAY_VIDEO_IDS_USED", set()),
            patch("render_video._SESSION.get", return_value=response),
            patch("render_video.safe_download") as download,
        ):
            result = pixabay_video("spacewalk astronaut ISS pump", 1, 1)
        self.assertIsNone(result)
        download.assert_not_called()


    def test_contextual_spacewalk_brief_explicitly_rejects_training_and_presenters(self):
        brief = iss_spacewalk_context_visual_brief({
            "search_query": "ISS astronaut outside during pump connector repair",
            "visual_prompt": "Actual EVA outside the station",
            "narration": "The astronaut is outside the ISS.",
        }).lower()
        self.assertIn("underwater neutral buoyancy laboratory", brief)
        self.assertIn("studio presenters", brief)
        self.assertIn("underwater spacesuit practice is not an actual eva", brief)

    def test_contextual_spacewalk_brief_does_not_claim_named_person_or_exact_event(self):
        shot = {
            "search_query": "NASA Anil Menon spacewalk pump repair",
            "visual_prompt": "An astronaut near the ISS external pump module",
            "narration": "Anil Menon works on the ammonia connector during the December mission.",
        }
        brief = iss_spacewalk_context_visual_brief(shot).lower()
        self.assertIn("contextual archive b-roll only", brief)
        self.assertIn("different astronaut, mission, date", brief)
        self.assertIn("do not claim it depicts the named crew member", brief)
        queries = iss_spacewalk_context_visual_queries(shot)
        self.assertTrue(any("iss astronaut spacewalk" in query.lower() for query in queries))

    def test_pixabay_video_tries_medium_hd_when_large_download_is_oversized(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "hits": [{
                "id": 7654321,
                "user": "SpaceMediaCreator",
                "pageURL": "https://pixabay.com/videos/spacewalk-astronaut-iss-7654321/",
                "tags": "spacewalk, astronaut, ISS, pump, maintenance",
                "duration": 18,
                "videos": {
                    "large": {
                        "url": "https://cdn.pixabay.com/video/spacewalk-large.mp4",
                        "width": 1920,
                        "height": 1080,
                    },
                    "medium": {
                        "url": "https://cdn.pixabay.com/video/spacewalk-medium.mp4",
                        "width": 1280,
                        "height": 720,
                    },
                },
            }]
        }
        with tempfile.TemporaryDirectory() as directory:
            target_root = Path(directory) / "assets"
            target_root.mkdir()
            calls = []

            def download(url, target, **kwargs):
                calls.append(url)
                if url.endswith("large.mp4"):
                    raise ValueError("Asset exceeds 45,000,000 byte download limit")
                target.write_bytes(b"valid HD video" * 2000)
                return target

            used_ids = set()
            with (
                patch("render_video.ASSETS", target_root),
                patch("render_video.PIXABAY_API_KEY", "test-key"),
                patch("render_video._PIXABAY_DISABLED_REASON", ""),
                patch("render_video._PIXABAY_VIDEO_IDS_USED", used_ids),
                patch("render_video._SESSION.get", return_value=response),
                patch("render_video.safe_download", side_effect=download),
                patch("render_video.media_duration", return_value=18.0),
                patch("render_video.add_credit") as add_credit,
            ):
                result = pixabay_video("spacewalk astronaut ISS pump", 2, 1)

            self.assertIsNotNone(result)
            self.assertTrue(result.is_file())
            self.assertEqual(calls, [
                "https://cdn.pixabay.com/video/spacewalk-large.mp4",
                "https://cdn.pixabay.com/video/spacewalk-medium.mp4",
            ])
            self.assertIn("7654321", used_ids)
            add_credit.assert_called_once()
            self.assertIn("Selected rendition: medium", add_credit.call_args.args[-1])

    def test_pixabay_video_skips_declared_oversized_large_file_and_uses_medium(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "hits": [{
                "id": 7654322,
                "user": "SpaceMediaCreator",
                "pageURL": "https://pixabay.com/videos/spacewalk-astronaut-iss-7654322/",
                "tags": "spacewalk, astronaut, ISS, pump",
                "duration": 16,
                "videos": {
                    "large": {
                        "url": "https://cdn.pixabay.com/video/too-large.mp4",
                        "width": 1920,
                        "height": 1080,
                        "size": 80_000_000,
                    },
                    "medium": {
                        "url": "https://cdn.pixabay.com/video/medium.mp4",
                        "width": 1280,
                        "height": 720,
                        "size": 18_000_000,
                    },
                },
            }]
        }
        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory) / "assets"
            assets.mkdir()
            def download(url, target, **kwargs):
                target.write_bytes(b"valid medium video" * 2000)
                return target
            with (
                patch("render_video.ASSETS", assets),
                patch("render_video.PIXABAY_API_KEY", "test-key"),
                patch("render_video._PIXABAY_DISABLED_REASON", ""),
                patch("render_video._PIXABAY_VIDEO_IDS_USED", set()),
                patch("render_video._SESSION.get", return_value=response),
                patch("render_video.safe_download", side_effect=download) as safe,
                patch("render_video.media_duration", return_value=16.0),
                patch("render_video.add_credit"),
            ):
                result = pixabay_video("spacewalk astronaut ISS pump", 2, 2)
            self.assertIsNotNone(result)
            self.assertEqual(safe.call_count, 1)
            self.assertEqual(safe.call_args.args[0], "https://cdn.pixabay.com/video/medium.mp4")

    def test_nasa_video_tries_smaller_rendition_after_large_file_is_rejected(self):
        search_response = Mock()
        search_response.raise_for_status.return_value = None
        search_response.json.return_value = {
            "collection": {
                "items": [{
                    "data": [{
                        "nasa_id": "ISS-EVA-TEST",
                        "title": "ISS spacewalk astronaut external pump maintenance",
                        "description": "Astronaut performs maintenance outside the International Space Station.",
                        "center": "NASA/JSC",
                    }],
                    "href": "https://images-assets.nasa.gov/video/ISS-EVA-TEST/collection.json",
                }]
            }
        }
        listing_response = Mock()
        listing_response.raise_for_status.return_value = None
        listing_response.json.return_value = [
            "https://images-assets.nasa.gov/video/ISS-EVA-TEST/ISS-EVA-TEST_1080p30.mp4",
            "https://images-assets.nasa.gov/video/ISS-EVA-TEST/ISS-EVA-TEST_720p30.mp4",
            "https://images-assets.nasa.gov/video/ISS-EVA-TEST/ISS-EVA-TEST_360p30.mp4",
            "https://images-assets.nasa.gov/video/ISS-EVA-TEST/ISS-EVA-TEST~orig.mp4",
        ]
        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory) / "assets"
            assets.mkdir()
            attempted = []

            def render_excerpt(url, target, start, duration):
                attempted.append((url, start, duration))
                if "1080p" in url:
                    raise RuntimeError("NASA 1080p rendition returned HTTP 503")
                target.write_bytes(b"valid NASA portrait HD excerpt" * 2000)
                return target

            with (
                patch("render_video.ASSETS", assets),
                patch("render_video._NASA_DISABLED_REASON", ""),
                patch("render_video._NASA_VIDEO_IDS_USED", set()),
                patch("render_video._SESSION.get", side_effect=[search_response, listing_response]),
                patch("render_video.remote_video_duration", return_value=433.67),
                patch("render_video.render_remote_video_excerpt", side_effect=render_excerpt),
                patch("render_video.add_credit") as add_credit,
            ):
                result = render_video.nasa_video("ISS spacewalk astronaut pump", 3, 1)

            self.assertIsNotNone(result)
            self.assertTrue(result.is_file())
            self.assertEqual(len(attempted), 2)
            self.assertIn("1080p", attempted[0][0])
            self.assertIn("720p", attempted[1][0])
            self.assertGreater(attempted[1][2], 90)
            add_credit.assert_called_once()
            self.assertIn("433.7s source", add_credit.call_args.args[-1])


    def test_context_query_prioritizes_external_pump_work_over_generic_crew_terms(self):
        shot = {
            "search_query": "crew outside ISS disconnecting ammonia pump fluid lines",
            "narration": "The astronauts work on the external cooling loop and quick-disconnect connector.",
            "visual_prompt": "External pump module maintenance on the ISS truss.",
        }
        brief = iss_spacewalk_context_visual_brief(shot).lower()
        self.assertIn("astronaut outside the international space station during an eva", brief)
        self.assertTrue(is_iss_archive_motion_eligible(shot))
        queries = render_video.iss_spacewalk_context_visual_queries(shot)
        self.assertTrue(any("iss astronaut spacewalk" in query.lower() for query in queries))

    def test_archive_motion_is_not_used_for_portraits_or_mission_control(self):
        portrait = {
            "search_query": "Anil Menon and Joshua Kutryk astronaut portraits",
            "narration": "The crew prepares for the mission.",
        }
        control_room = {
            "search_query": "NASA mission control flight controllers at consoles",
            "narration": "Ground engineers monitor the spacewalk.",
        }
        self.assertFalse(is_iss_archive_motion_eligible(portrait))
        self.assertFalse(is_iss_archive_motion_eligible(control_room))

    def test_archive_source_order_matches_cable_work_and_solar_array_work(self):
        cable = iss_archive_source_order({
            "search_query": "ISS astronaut disconnects electrical cables and fluid lines",
        })
        solar = iss_archive_source_order({
            "search_query": "ISS astronaut spacewalk roll-out solar array truss",
        })
        self.assertEqual(cable[0], "spacewalk41_action_cam")
        self.assertEqual(
            cable[:4],
            [
                "spacewalk41_action_cam",
                "spacewalk_2017_milestone",
                "spacewalk_2017_docking_adapter",
                "iss48_adapter",
            ],
        )
        self.assertEqual(solar[0], "spacewalk_2017_milestone")
        self.assertEqual(solar[1], "spacewalk_2017_docking_adapter")
        self.assertLess(
            solar.index("spacewalk41_action_cam"),
            solar.index("spacewalk94_animation"),
        )
        for source_id in (
            "spacewalk_2017_milestone",
            "spacewalk_2017_docking_adapter",
        ):
            source = render_video._ISS_ARCHIVE_VIDEO_SOURCES[source_id]
            self.assertTrue(source["url"].startswith("https://upload.wikimedia.org/"))
            self.assertIn("commons.wikimedia.org/wiki/File:", source["page"])
            self.assertEqual(source["creator"], "NASA")
            self.assertGreater(float(source["duration"]), 6.05)

    def test_archive_segment_offsets_are_deterministic_and_within_source_duration(self):
        offset = iss_archive_segment_start("spacewalk41_action_cam", 3, 2)
        self.assertGreaterEqual(offset, 0)
        self.assertLessEqual(offset + 6.05, 621.0)
        self.assertEqual(offset, iss_archive_segment_start("spacewalk41_action_cam", 3, 2))
        short_offset = iss_archive_segment_start("iss48_adapter", 7, 2)
        self.assertGreaterEqual(short_offset, 6.0)
        self.assertLessEqual(short_offset + 6.05, 42.0)

    def test_remote_video_duration_rejects_untrusted_host_before_ffprobe(self):
        with patch("render_video.subprocess.run") as ffprobe:
            with self.assertRaises(ValueError):
                remote_video_duration("https://example.com/untrusted.mp4")
            ffprobe.assert_not_called()

    def test_remote_video_duration_probes_allowlisted_commons_host(self):
        with patch(
            "render_video.subprocess.run",
            return_value=Mock(stdout="358.3\n"),
        ) as ffprobe:
            self.assertAlmostEqual(
                remote_video_duration(
                    "https://upload.wikimedia.org/wikipedia/commons/example.webm"
                ),
                358.3,
            )
        ffprobe.assert_called_once()
        self.assertIn("-rw_timeout", ffprobe.call_args.args[0])
        self.assertIn("-user_agent", ffprobe.call_args.args[0])
        self.assertIn("-referer", ffprobe.call_args.args[0])

    def test_remote_video_excerpt_makes_portrait_six_second_h264_clip(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "assets" / "portrait.mp4"
            commands = []

            def fake_run(command):
                commands.append(command)
                Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
                Path(command[-1]).write_bytes(b"valid H264 portrait excerpt" * 1200)

            with (
                patch("render_video.run", side_effect=fake_run),
                patch("render_video.media_duration", return_value=6.0),
            ):
                result = render_remote_video_excerpt(
                    "https://upload.wikimedia.org/wikipedia/commons/example.webm",
                    target,
                    42.5,
                    358.3,
                )
            self.assertEqual(result, target)
            self.assertTrue(target.is_file())
            command = commands[0]
            self.assertEqual(command[command.index("-ss") + 1], "42.500")
            self.assertEqual(command[command.index("-t") + 1], "6.000")
            self.assertIn("libx264", command)
            self.assertIn("-user_agent", command)
            self.assertIn("-referer", command)
            portrait_filter = command[command.index("-filter_complex") + 1]
            self.assertIn("crop=1080:1920", portrait_filter)
            self.assertIn("setsar=1", portrait_filter)
            self.assertNotIn("boxblur", portrait_filter)
            self.assertNotIn("1080:1320", portrait_filter)
            self.assertNotIn("overlay=", portrait_filter)

    def test_remote_video_excerpt_clamps_seek_to_end_of_short_source(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "short.mp4"
            commands = []

            def fake_run(command):
                commands.append(command)
                Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
                Path(command[-1]).write_bytes(b"valid H264 excerpt" * 2000)

            with (
                patch("render_video.run", side_effect=fake_run),
                patch("render_video.media_duration", return_value=6.0),
            ):
                render_remote_video_excerpt(
                    "https://upload.wikimedia.org/wikipedia/commons/example.webm",
                    target,
                    9999.0,
                    42.0,
                )
            self.assertEqual(commands[0][commands[0].index("-ss") + 1], "35.950")


    def test_remote_video_duration_upgrades_allowlisted_http_nasa_asset_url(self):
        with patch(
            "render_video.subprocess.run",
            return_value=Mock(stdout="31.5\n"),
        ) as ffprobe:
            self.assertAlmostEqual(
                remote_video_duration(
                    "http://images-assets.nasa.gov:80/video/example_720p.mp4"
                ),
                31.5,
            )
        command = ffprobe.call_args.args[0]
        self.assertEqual(
            command[-1],
            "https://images-assets.nasa.gov/video/example_720p.mp4",
        )
        self.assertIn("-user_agent", command)

    def test_remote_video_url_rejects_spoofed_hosts_credentials_and_unusual_ports(self):
        invalid_urls = (
            "https://upload.wikimedia.org.evil.example/video.webm",
            "https://upload.wikimedia.org@evil.example/video.webm",
            "https://user@upload.wikimedia.org/video.webm",
            "https://upload.wikimedia.org:444/video.webm",
            "ftp://upload.wikimedia.org/video.webm",
        )
        with patch("render_video.subprocess.run") as ffprobe:
            for url in invalid_urls:
                with self.subTest(url=url):
                    with self.assertRaises(ValueError):
                        remote_video_duration(url)
            ffprobe.assert_not_called()

    def test_safe_download_rejects_declared_oversized_file_before_streaming(self):
        response = Mock()
        response.headers = {"Content-Length": "4096"}
        response.raise_for_status.return_value = None
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "too-large.webm"
            with patch.object(render_video._SESSION, "get", return_value=response) as get:
                with self.assertRaisesRegex(ValueError, "above the 1,024 byte download limit"):
                    render_video.safe_download(
                        "https://upload.wikimedia.org/wikipedia/commons/example.webm",
                        target,
                        max_bytes=1024,
                        headers={"Referer": "https://commons.wikimedia.org/"},
                    )
            get.assert_called_once_with(
                "https://upload.wikimedia.org/wikipedia/commons/example.webm",
                stream=True,
                timeout=(8, 15),
                headers={"Referer": "https://commons.wikimedia.org/"},
            )
            response.iter_content.assert_not_called()
            response.close.assert_called_once()
            self.assertFalse(target.exists())

    def test_remote_video_excerpt_recovers_commons_403_with_bounded_local_download(self):
        commands = []
        download_calls = []

        def fake_run(command):
            commands.append(command)
            source = command[command.index("-i") + 1]
            if str(source).startswith("https://upload.wikimedia.org/"):
                raise RuntimeError("remote server returned HTTP 403")
            Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
            Path(command[-1]).write_bytes(b"valid H264 portrait excerpt" * 1200)

        def fake_download(url, target, **kwargs):
            download_calls.append((url, target, kwargs))
            target.write_bytes(b"bounded Commons source bytes" * 3000)
            return target

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "assets" / "portrait.mp4"
            with (
                patch("render_video.run", side_effect=fake_run),
                patch("render_video.safe_download", side_effect=fake_download),
                patch("render_video.media_duration", return_value=6.0),
            ):
                result = render_remote_video_excerpt(
                    "https://upload.wikimedia.org/wikipedia/commons/example.webm",
                    target,
                    42.5,
                    358.3,
                )

            self.assertEqual(result, target)
            self.assertTrue(target.is_file())
            self.assertEqual(len(commands), 2)
            self.assertIn("-referer", commands[0])
            self.assertEqual(
                commands[0][commands[0].index("-referer") + 1],
                "https://commons.wikimedia.org/",
            )
            self.assertIn("-user_agent", commands[0])
            self.assertEqual(len(download_calls), 1)
            url, downloaded_path, kwargs = download_calls[0]
            self.assertIn("upload.wikimedia.org", url)
            self.assertEqual(kwargs["max_bytes"], 80_000_000)
            self.assertEqual(kwargs["max_seconds"], 45)
            self.assertEqual(kwargs["headers"]["Referer"], "https://commons.wikimedia.org/")
            self.assertFalse(downloaded_path.exists())
            self.assertTrue(Path(commands[1][commands[1].index("-i") + 1]).name.startswith(".portrait.source"))

    def test_remote_video_excerpt_fails_closed_when_commons_fallback_is_oversized(self):
        def fail_remote(command):
            raise RuntimeError("remote server returned HTTP 403")

        def oversized_download(url, target, **kwargs):
            raise ValueError("Asset exceeds 80,000,000 byte download limit")

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "portrait.mp4"
            with (
                patch("render_video.run", side_effect=fail_remote),
                patch("render_video.safe_download", side_effect=oversized_download),
            ):
                with self.assertRaisesRegex(RuntimeError, "bounded local-download fallback also failed"):
                    render_remote_video_excerpt(
                        "https://upload.wikimedia.org/wikipedia/commons/example.webm",
                        target,
                        42.5,
                        358.3,
                    )
            self.assertFalse(target.exists())
            self.assertEqual(list(Path(directory).glob("*.source.*")), [])

    def test_curated_archive_video_has_public_domain_item_credit_and_historical_disclosure(self):
        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory) / "assets"
            assets.mkdir()
            with (
                patch("render_video.ASSETS", assets),
                patch("render_video.render_remote_video_excerpt") as render_excerpt,
                patch("render_video.add_credit") as add_credit,
            ):
                result = iss_curated_archive_video("spacewalk41_action_cam", 3, 2)
            self.assertIsNotNone(result)
            render_excerpt.assert_called_once()
            args = add_credit.call_args.args
            self.assertEqual(args[2], "Wikimedia Commons")
            self.assertIn("Public domain", args[4])
            self.assertIn("commons.wikimedia.org/wiki/File:", args[5])
            self.assertIn("not the december 2026", args[6].lower())
            self.assertIn("not anil menon", args[6].lower())

    def test_get_visual_uses_curated_archive_only_after_exact_motion_search_fails(self):
        shot = {
            "search_query": "ISS external ammonia pump maintenance connector",
            "visual_prompt": "Astronaut working outside on the station truss",
            "narration": "The astronaut works on the external cooling loop and pump module.",
        }
        archive = Path("iss_archive_spacewalk41_action_cam_scene_03_shot_01.mp4")
        order = []
        with (
            patch("render_video._CURRENT_TOPIC", "Christmas Eve ISS spacewalk repairs"),
            patch("render_video._ISS_MOTION_SCENES_USED", set()),
            patch("render_video._ISS_ARCHIVE_SOURCE_IDS_ATTEMPTED", set()),
            patch("render_video._ISS_ARCHIVE_SOURCE_IDS_USED", set()),
            patch("render_video.is_iss_spacewalk_topic", return_value=True),
            patch("render_video.iss_spacewalk_visual_queries", return_value=["NASA ISS pump module EVA"]),
            patch("render_video.nasa_plus_spacewalk_video", return_value=None),
            patch("render_video.nasa_video", side_effect=lambda *a, **k: order.append("nasa") or None),
            patch("render_video.visual_query_variants", return_value=["ISS astronaut EVA"]),
            patch("render_video.pixabay_video", side_effect=lambda *a, **k: order.append("pixabay") or None),
            patch("render_video.is_iss_archive_motion_eligible", return_value=True),
            patch("render_video.iss_archive_source_order", return_value=["spacewalk41_action_cam"]),
            patch("render_video.iss_curated_archive_video", side_effect=lambda *a: order.append("archive") or archive),
            patch("render_video.visual_matches_narration", return_value=True) as qa,
            patch("render_video.nasa_image") as nasa_image,
        ):
            selected, kind = get_visual(shot, 3, 1)
        self.assertEqual((selected, kind), (archive, "video"))
        self.assertLess(order.index("nasa"), order.index("archive"))
        self.assertLess(order.index("pixabay"), order.index("archive"))
        self.assertEqual(shot["visual_role"], "contextual_archive")
        self.assertEqual(qa.call_args.args[1]["visual_role"], "contextual_archive")
        nasa_image.assert_not_called()

    def test_visual_qa_rejects_underwater_training_source_metadata(self):
        clip = Path("nasa_scene_02_shot_01.mp4")
        credit = {
            "filename": clip.name,
            "type": "NASA video",
            "source": "NASA Image and Video Library",
            "creator": "NASA",
            "source_url": "https://images.nasa.gov/details/example",
            "license": "NASA media usage guidelines",
            "notes": "Astronaut in a spacesuit undergoing underwater training in the Neutral Buoyancy Laboratory pool.",
        }
        with patch("render_video._CURRENT_TOPIC", "ISS spacewalk pump repairs"), patch(
            "render_video.CREDITS", [credit]
        ):
            self.assertTrue(is_disallowed_iss_training_asset(
                clip, {"narration": "The astronaut is outside the ISS during an EVA."}
            ))

    def test_visual_qa_rejects_studio_presenter_source_metadata(self):
        clip = Path("nasa_scene_04_shot_01.mp4")
        credit = {
            "filename": clip.name,
            "type": "NASA video",
            "source": "NASA Image and Video Library",
            "creator": "NASA",
            "source_url": "https://images.nasa.gov/details/example",
            "license": "NASA media usage guidelines",
            "notes": "A studio presenter introduces the Space to Ground segment before archival footage.",
        }
        with patch("render_video._CURRENT_TOPIC", "ISS spacewalk pump repairs"), patch(
            "render_video.CREDITS", [credit]
        ):
            self.assertTrue(is_disallowed_iss_training_asset(
                clip, {"narration": "An astronaut works outside the ISS."}
            ))

    def test_hard_rejects_apollo_13_capsule_recovery_for_iss_eva(self):
        candidate = Path("pixabay_image_scene_07_shot_01.jpg")
        credit = {
            "filename": candidate.name,
            "type": "Pixabay stock image",
            "source": "Pixabay",
            "creator": "WikiImages",
            "source_url": "https://pixabay.com/photos/apollo-13-landing-module-60613/",
            "notes": "Asset title: Apollo 13 landing module recovered at sea.",
        }
        shot = {
            "narration": "NASA plans a third spacewalk to finish the ISS pump installation.",
            "search_query": "ISS external cooling pump module astronaut spacewalk",
        }
        with patch("render_video._CURRENT_TOPIC", "Astronauts complete ISS pump module spacewalk"), \
             patch("render_video.CREDITS", [credit]):
            reason = iss_visual_metadata_rejection_reason(candidate, shot)
        self.assertIn("Apollo/capsule", reason)

    def test_hard_rejects_earth_observation_window_portrait_for_external_eva(self):
        candidate = Path("nasa_image_scene_07_shot_02.jpg")
        credit = {
            "filename": candidate.name,
            "type": "NASA image",
            "source": "NASA Image and Video Library",
            "creator": "MSFC",
            "source_url": "https://images.nasa.gov/details/0201919",
            "notes": (
                "NASA library title: International Space Station (ISS). "
                "Astronaut Michael J. Bloomfield looks through the Earth observation window "
                "in the Destiny laboratory."
            ),
        }
        shot = {
            "narration": "Astronauts conduct a spacewalk outside the ISS.",
            "search_query": "ISS astronaut external spacewalk",
        }
        with patch("render_video._CURRENT_TOPIC", "ISS spacewalk cooling pump repair"), \
             patch("render_video.CREDITS", [credit]):
            reason = iss_visual_metadata_rejection_reason(candidate, shot)
        self.assertIn("window-view", reason)

    def test_allows_item_attributed_iss_eva_image_for_external_spacewalk(self):
        candidate = Path("openverse_image_scene_02_shot_02.jpg")
        credit = {
            "filename": candidate.name,
            "type": "Openverse openly licensed image",
            "source": "Openverse / rawpixel",
            "creator": "NASA",
            "source_url": "https://www.rawpixel.com/image/440786/free-photo-image-astronaut-anchor-construction",
            "notes": "Asset title: NASA astronaut Garrett Reisman during EVA 1. Original from NASA.",
        }
        shot = {
            "narration": "A NASA astronaut works on the ISS truss during an EVA.",
            "search_query": "International Space Station astronaut EVA Canadarm2 truss",
        }
        with patch("render_video._CURRENT_TOPIC", "ISS spacewalk cooling pump repair"), \
             patch("render_video.CREDITS", [credit]):
            self.assertEqual(iss_visual_metadata_rejection_reason(candidate, shot), "")

    def test_thumbnail_selector_ignores_apollo_and_window_images_and_chooses_early_eva_photo(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            assets = root / "assets"
            assets.mkdir()
            for name in ("pixabay_apollo.jpg", "openverse_eva.jpg", "nasa_window.jpg"):
                Image.new("RGB", (1200, 800), (70, 100, 130)).save(assets / name, "JPEG")
            scenes = [
                {"scene_no": 1, "shots": [{"asset": "assets/pixabay_apollo.jpg", "kind": "image"}]},
                {"scene_no": 2, "shots": [{"asset": "assets/openverse_eva.jpg", "kind": "image"}]},
                {"scene_no": 4, "shots": [{"asset": "assets/nasa_window.jpg", "kind": "image"}]},
            ]
            credits = [
                {
                    "filename": "pixabay_apollo.jpg", "type": "Pixabay stock image",
                    "source": "Pixabay", "creator": "WikiImages",
                    "source_url": "https://pixabay.com/photos/apollo-13-landing-module-60613/",
                    "notes": "Apollo 13 landing module recovered at sea.",
                },
                {
                    "filename": "openverse_eva.jpg", "type": "Openverse openly licensed image",
                    "source": "Openverse", "creator": "NASA",
                    "source_url": "https://example.org/astronaut-eva",
                    "notes": "NASA astronaut Garrett Reisman during EVA 1, outside the ISS truss.",
                },
                {
                    "filename": "nasa_window.jpg", "type": "NASA image",
                    "source": "NASA Image and Video Library", "creator": "MSFC",
                    "source_url": "https://images.nasa.gov/details/0201919",
                    "notes": "Earth observation window in the Destiny laboratory.",
                },
            ]
            with patch("render_video._CURRENT_TOPIC", "ISS spacewalk cooling pump repair"):
                selected = select_thumbnail_visual(scenes, credits, root)
            self.assertIsNotNone(selected)
            self.assertEqual(selected.name, "openverse_eva.jpg")

    def test_pixabay_image_credit_uses_selected_hit_tags_not_stale_outer_loop_tags(self):
        import inspect
        source = inspect.getsource(render_video.pixabay_image)
        self.assertIn("item_tags = str(item.get(\"tags\", \"\"))", source)
        self.assertIn("item.get('tags', '')", source)

    def test_visual_labels_distinguish_live_archive_animation_and_reconstruction(self):
        animation = visual_label_for_asset(
            Path("iss_archive_spacewalk90_animation_scene_07_shot_02.mp4"),
            {"type": "Wikimedia Commons NASA ISS archival video", "source": "Wikimedia Commons"},
            "contextual_archive",
        )
        archive = visual_label_for_asset(
            Path("iss_archive_spacewalk41_action_cam_scene_03_shot_01.mp4"),
            {"type": "Wikimedia Commons NASA ISS archival video", "source": "Wikimedia Commons"},
            "contextual_archive",
        )
        reconstruction = visual_label_for_asset(
            Path("original_scene_01_shot_01.jpg"),
            {"type": "Original ISS explanatory reconstruction", "source": "Beyond Tomorrow renderer"},
            "primary",
        )
        self.assertEqual(animation, "NASA ANIMATION")
        self.assertEqual(archive, "HISTORICAL ARCHIVE • CONTEXT ONLY")
        metadata_label = visual_label_for_asset(
            Path("iss_archive_spacewalk41_action_cam_scene_01_shot_01.mp4"),
            {
                "type": "Wikimedia Commons NASA ISS archival video",
                "source": "Wikimedia Commons",
                "notes": "From a different historical EVA. Contextual archive B-roll only; not the December 2026 event.",
            },
            "primary",
        )
        self.assertEqual(metadata_label, "HISTORICAL ARCHIVE • CONTEXT ONLY")
        self.assertEqual(reconstruction, "ILLUSTRATIVE RECONSTRUCTION • NOT ARCHIVAL")

    def test_visual_quota_failure_uses_local_source_gate_without_retries(self):
        credit = {
            "type": "Wikimedia Commons NASA ISS archival video",
            "filename": "visual.jpg",
            "source": "Wikimedia Commons",
            "creator": "NASA Johnson",
            "license": "Public domain (NASA-created U.S. Government work)",
            "source_url": "https://commons.wikimedia.org/wiki/File:ISS-48_EVA.webm",
            "notes": "NASA astronaut performing an EVA outside the International Space Station.",
        }
        with tempfile.TemporaryDirectory() as directory:
            image_path = Path(directory) / "visual.jpg"
            Image.effect_noise((640, 640), 90).convert("RGB").save(image_path, "JPEG")

            class FakeModels:
                def __init__(self):
                    self.calls = 0

                def generate_content(self, **kwargs):
                    self.calls += 1
                    raise RuntimeError("429 RESOURCE_EXHAUSTED daily quota exceeded")

            client = Mock(models=FakeModels())
            with (
                patch("render_video.AI_KEY", "test-key"),
                patch("render_video._VISION_CLIENT", client),
                patch("render_video._VISION_DISABLED_REASON", ""),
                patch("render_video.CREDITS", [credit]),
                patch("render_video.local_source_relevance_score", return_value=4),
                patch("render_video.local_visual_quality_score", return_value=0.84),
                patch.dict(os.environ, {
                    "VISUAL_QA_MODEL": "gemini-primary",
                    "VISUAL_QA_FALLBACK_MODELS": "",
                }),
            ):
                accepted = visual_matches_narration(
                    image_path, {"search_query": "ISS astronaut EVA"}, 1, 1
                )
        self.assertTrue(accepted)
        self.assertEqual(client.models.calls, 1)


    def _mock_video_frame_jpeg(self):
        buffer = io.BytesIO()
        frame = Image.effect_noise((360, 640), 80).convert("RGB")
        ImageDraw.Draw(frame).ellipse((90, 170, 270, 430), fill=(235, 190, 80))
        frame.save(buffer, format="JPEG")
        return buffer.getvalue()

    def _strict_video_verdict(self, *, relevant=True):
        return json.dumps([
            {
                "relevant": relevant,
                "score": 0.94 if relevant else 0.2,
                "visual_quality": 0.9,
                "depicted": "astronaut performing an exterior ISS repair" if relevant else "unrelated studio presenter",
                "reason": "direct visual match" if relevant else "unrelated content",
                "quality_reason": "clear detailed portrait footage",
            }
            for _ in range(4)
        ])

    def test_visual_qa_falls_back_to_another_gemini_model_after_primary_quota(self):
        credit = self._pixabay_video_credit()

        class FakeModels:
            def __init__(self):
                self.calls = []

            def generate_content(self, **kwargs):
                model = kwargs["model"]
                self.calls.append(model)
                if model == "gemini-primary":
                    raise RuntimeError("429 RESOURCE_EXHAUSTED daily quota exceeded")
                return Mock(text=verdict_json)

        verdict_json = self._strict_video_verdict()
        fake_models = FakeModels()
        client = Mock(models=fake_models)
        frame_bytes = self._mock_video_frame_jpeg()
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("render_video.AI_KEY", "test-key"),
            patch("render_video._VISION_CLIENT", client),
            patch("render_video._VISION_DISABLED_REASON", ""),
            patch("render_video._VISION_DISABLED_MODELS", {}),
            patch("render_video.CREDITS", [credit]),
            patch("render_video.media_duration", return_value=12.0),
            patch("render_video.subprocess.run", side_effect=lambda *args, **kwargs: Mock(stdout=frame_bytes)),
            patch.dict(os.environ, {
                "VISUAL_QA_MODEL": "gemini-primary",
                "VISUAL_QA_FALLBACK_MODELS": "gemini-fallback",
            }),
        ):
            accepted = visual_matches_narration(
                Path(directory) / credit["filename"],
                {"narration": "An astronaut repairs the cooling pump outside the ISS.",
                 "search_query": "ISS astronaut exterior pump repair"},
                1,
                1,
            )
            self.assertIn("gemini-primary", render_video._VISION_DISABLED_MODELS)
        self.assertTrue(accepted)
        self.assertEqual(fake_models.calls, ["gemini-primary", "gemini-fallback"])

    def test_visual_qa_fallback_still_rejects_a_clip_with_an_irrelevant_frame(self):
        credit = self._pixabay_video_credit()

        class FakeModels:
            def __init__(self):
                self.calls = []

            def generate_content(self, **kwargs):
                self.calls.append(kwargs["model"])
                if kwargs["model"] == "gemini-primary":
                    raise RuntimeError("429 RESOURCE_EXHAUSTED daily quota exceeded")
                return Mock(text=verdict_json)

        verdict_json = self._strict_video_verdict(relevant=False)
        fake_models = FakeModels()
        frame_bytes = self._mock_video_frame_jpeg()
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("render_video.AI_KEY", "test-key"),
            patch("render_video._VISION_CLIENT", Mock(models=fake_models)),
            patch("render_video._VISION_DISABLED_REASON", ""),
            patch("render_video._VISION_DISABLED_MODELS", {}),
            patch("render_video.CREDITS", [credit]),
            patch("render_video.media_duration", return_value=12.0),
            patch("render_video.subprocess.run", side_effect=lambda *args, **kwargs: Mock(stdout=frame_bytes)),
            patch.dict(os.environ, {
                "VISUAL_QA_MODEL": "gemini-primary",
                "VISUAL_QA_FALLBACK_MODELS": "gemini-fallback,gemini-last",
            }),
        ):
            accepted = visual_matches_narration(
                Path(directory) / credit["filename"],
                {"narration": "An astronaut repairs the cooling pump outside the ISS.",
                 "search_query": "ISS astronaut exterior pump repair"},
                1,
                1,
            )
        self.assertFalse(accepted)
        self.assertEqual(fake_models.calls, ["gemini-primary", "gemini-fallback"])

    def test_visual_qa_fails_closed_when_every_configured_model_is_exhausted(self):
        credit = self._pixabay_video_credit()

        class FakeModels:
            def __init__(self):
                self.calls = []

            def generate_content(self, **kwargs):
                self.calls.append(kwargs["model"])
                raise RuntimeError("429 RESOURCE_EXHAUSTED daily quota exceeded")

        fake_models = FakeModels()
        frame_bytes = self._mock_video_frame_jpeg()
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("render_video.AI_KEY", "test-key"),
            patch("render_video._VISION_CLIENT", Mock(models=fake_models)),
            patch("render_video._VISION_DISABLED_REASON", ""),
            patch("render_video._VISION_DISABLED_MODELS", {}),
            patch("render_video.CREDITS", [credit]),
            patch("render_video.media_duration", return_value=12.0),
            patch("render_video.subprocess.run", side_effect=lambda *args, **kwargs: Mock(stdout=frame_bytes)),
            patch.dict(os.environ, {
                "VISUAL_QA_MODEL": "gemini-primary",
                "VISUAL_QA_FALLBACK_MODELS": "gemini-fallback",
            }),
        ):
            accepted = visual_matches_narration(
                Path(directory) / credit["filename"],
                {"narration": "An astronaut repairs the cooling pump outside the ISS.",
                 "search_query": "ISS astronaut exterior pump repair"},
                1,
                1,
            )
            self.assertIn(
                "All configured Gemini visual-QA models are unavailable",
                render_video._VISION_DISABLED_REASON,
            )
        self.assertFalse(accepted)
        self.assertEqual(fake_models.calls, ["gemini-primary", "gemini-fallback"])

    def test_visual_qa_model_configuration_is_ordered_and_deduplicated(self):
        with patch.dict(os.environ, {
            "VISUAL_QA_MODEL": "gemini-primary",
            "VISUAL_QA_FALLBACK_MODELS": "gemini-fallback,gemini-primary,,gemini-last",
        }):
            self.assertEqual(
                configured_visual_qa_models(),
                ["gemini-primary", "gemini-fallback", "gemini-last"],
            )

    def test_visual_qa_falls_back_to_next_model_after_persistent_primary_timeout(self):
        credit = {
            "type": "Wikimedia Commons NASA ISS archival image",
            "filename": "visual.jpg",
            "source": "Wikimedia Commons",
            "creator": "NASA",
            "license": "Public domain",
            "source_url": "https://commons.wikimedia.org/wiki/File:ISS-EVA.jpg",
            "notes": "NASA astronaut performing an EVA outside the ISS.",
        }

        class FakeModels:
            def __init__(self):
                self.calls = []

            def generate_content(self, **kwargs):
                model = kwargs["model"]
                self.calls.append(model)
                if model == "gemini-primary":
                    raise TimeoutError("read timed out")
                return Mock(text=json.dumps({
                    "relevant": True, "score": 0.93, "visual_quality": 0.88,
                    "depicted": "ISS astronaut EVA", "reason": "direct match",
                    "quality_reason": "clear detailed image",
                }))

        with tempfile.TemporaryDirectory() as directory:
            image_path = Path(directory) / "visual.jpg"
            Image.effect_noise((640, 640), 90).convert("RGB").save(image_path, "JPEG")
            fake_models = FakeModels()
            client = Mock(models=fake_models)
            with (
                patch("render_video.AI_KEY", "test-key"),
                patch("render_video._VISION_CLIENT", client),
                patch("render_video._VISION_DISABLED_REASON", ""),
                patch("render_video._VISION_DISABLED_MODELS", {}),
                patch("render_video.CREDITS", [credit]),
                patch("render_video.time.sleep"),
                patch.dict("os.environ", {
                    "VISUAL_QA_MODEL": "gemini-primary",
                    "VISUAL_QA_FALLBACK_MODELS": "gemini-fallback",
                }),
            ):
                accepted = render_video.visual_matches_narration(
                    image_path, {"search_query": "ISS astronaut EVA"}, 1, 1
                )
                self.assertIn("gemini-primary", render_video._VISION_DISABLED_MODELS)
            self.assertTrue(accepted)
            self.assertEqual(
                fake_models.calls,
                ["gemini-primary", "gemini-primary", "gemini-fallback"],
            )

    def test_visual_qa_retries_one_read_timeout_before_opening_breaker(self):
        credit = {
            "type": "Wikimedia Commons NASA ISS archival image",
            "filename": "visual.jpg",
            "source": "Wikimedia Commons",
            "creator": "NASA",
            "license": "Public domain",
            "source_url": "https://commons.wikimedia.org/wiki/File:ISS-EVA.jpg",
            "notes": "NASA astronaut performing an EVA outside the ISS.",
        }
        with tempfile.TemporaryDirectory() as directory:
            image_path = Path(directory) / "visual.jpg"
            Image.effect_noise((640, 640), 90).convert("RGB").save(image_path, "JPEG")
            class FakeModels:
                def __init__(self):
                    self.calls = 0
                def generate_content(self, **kwargs):
                    self.calls += 1
                    if self.calls == 1:
                        raise TimeoutError("read timed out")
                    return Mock(text=json.dumps({
                        "relevant": True, "score": 0.93, "visual_quality": 0.88,
                        "depicted": "ISS astronaut EVA", "reason": "direct match",
                        "quality_reason": "clear detailed image",
                    }))
            client = Mock(models=FakeModels())
            with (
                patch("render_video.AI_KEY", "test-key"),
                patch("render_video._VISION_CLIENT", client),
                patch("render_video._VISION_DISABLED_REASON", ""),
                patch("render_video.CREDITS", [credit]),
                patch("render_video.time.sleep") as sleep,
            ):
                accepted = visual_matches_narration(
                    image_path, {"search_query": "ISS astronaut EVA"}, 1, 1
                )
        self.assertTrue(accepted)
        self.assertEqual(client.models.calls, 2)
        sleep.assert_called_once_with(2)

    def test_video_frame_sampling_uses_four_portrait_crops_and_fails_closed_offline(self):
        noise = Image.effect_noise((360, 640), 100).convert("RGB")
        buffer = io.BytesIO()
        noise.save(buffer, format="JPEG", quality=90)
        process_result = Mock(stdout=buffer.getvalue())
        credit = {
            "type": "Pixabay stock video",
            "filename": "candidate.mp4",
            "source": "Pixabay",
            "creator": "SpaceMediaCreator",
            "license": "Pixabay Content License",
            "source_url": "https://pixabay.com/videos/spacewalk-astronaut-123456/",
            "notes": "Pixabay API tags: astronaut, spacewalk, ISS, pump, module, ammonia, connector.",
        }
        shot = {
            "search_query": "ISS astronaut spacewalk pump module",
            "visual_prompt": "astronaut outside ISS near pump module",
            "narration": "Anil Menon disconnects the ammonia connector.",
        }
        with (
            patch("render_video.media_duration", return_value=6.0),
            patch("render_video.subprocess.run", return_value=process_result) as ffmpeg,
            patch("render_video.AI_KEY", ""),
            patch("render_video._VISION_DISABLED_REASON", ""),
            patch("render_video.CREDITS", [credit]),
        ):
            accepted = visual_matches_narration(Path("candidate.mp4"), shot, 1, 1)
        self.assertFalse(accepted)
        self.assertEqual(ffmpeg.call_count, 4)
        for call in ffmpeg.call_args_list:
            command = call.args[0]
            video_filter = command[command.index("-vf") + 1]
            self.assertIn("scale=1080:1920:force_original_aspect_ratio=increase", video_filter)
            self.assertIn("crop=1080:1920", video_filter)

if __name__ == "__main__":
    unittest.main()
