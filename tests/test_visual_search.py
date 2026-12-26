import io
import json
import tempfile
import unittest
import render_video
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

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
    openverse_tag_match_score,
    pixabay_tag_match_score,
    visual_query_variants,
    visual_matches_narration,
    pixabay_video,
    validate_cinematic_motion_coverage,
)


class VisualSearchTests(unittest.TestCase):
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
                self.assertIn("fluid-line service point", notes)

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

    def test_local_source_gate_accepts_verified_pixabay_video_when_gemini_is_offline(self):
        credit = self._pixabay_video_credit()
        with patch("render_video.CREDITS", [credit]), patch(
            "render_video._VISION_DISABLED_REASON", "Gemini review unavailable"
        ), patch("render_video.local_source_relevance_score", return_value=4), patch(
            "render_video.local_visual_quality_score", return_value=0.83
        ):
            accepted = local_source_visual_gate(
                Path(credit["filename"]),
                {"search_query": "ISS astronaut solar array"},
                [],
                1,
                1,
            )
        self.assertTrue(accepted)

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
    def _motion_scenes(video_scene_numbers):
        scenes = []
        for scene_no in range(1, 8):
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

    def test_video_frame_sampling_preserves_480p_short_edge_for_local_qa(self):
        noise = Image.effect_noise((854, 480), 100).convert("RGB")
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
        self.assertTrue(accepted)
        self.assertIn("scale=854:-2", ffmpeg.call_args.args[0])

if __name__ == "__main__":
    unittest.main()
