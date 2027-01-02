
import unittest

from visual_semantic_qa import (
    commons_hbm_metadata_allowed,
    pixabay_asset_metadata_contradicts,
    pixabay_hbm_candidate_allowed,
    pixabay_semiconductor_context_candidate_allowed,
    validate_visual_semantic_delivery,
)


def shot(asset, query):
    return {"asset": "assets/" + asset, "search_query": query}


def credit(filename, creator, source_url, tags, kind="video"):
    media_type = "Pixabay stock video" if kind == "video" else "Pixabay stock image"
    note_prefix = "Pixabay API tags: " + tags + ". "
    note_suffix = "Selected rendition: large; dimensions: 1920x1080; duration: 10s." if kind == "video" else "Image dimensions: 1920x1080."
    return {
        "type": media_type,
        "filename": filename,
        "creator": creator,
        "source_url": source_url,
        "notes": note_prefix + note_suffix,
    }


class VisualSemanticQATests(unittest.TestCase):
    def test_generic_welding_video_rejected_for_hbm_story(self):
        self.assertFalse(pixabay_hbm_candidate_allowed(
            "HBM memory stack DRAM package",
            "welder, welding, steel, sparks, factory, manufacturing",
            "https://pixabay.com/videos/id-135849/",
            kind="video", hbm_topic=True,
        ))

    def test_generic_processor_broll_rejected_for_hbm_story(self):
        self.assertFalse(pixabay_hbm_candidate_allowed(
            "HBM memory stack DRAM package",
            "CPU, processor, motherboard, microchip, circuit board",
            "https://pixabay.com/videos/id-18031/",
            kind="video", hbm_topic=True,
        ))

    def test_contextual_semiconductor_video_requires_subject_and_process_tags(self):
        self.assertTrue(pixabay_semiconductor_context_candidate_allowed(
            "semiconductor wafer fabrication cleanroom",
            "semiconductor, silicon, wafer, cleanroom, fabrication, machine",
        ))
        self.assertTrue(pixabay_semiconductor_context_candidate_allowed(
            "microchip assembly factory",
            "microchip, processor, semiconductor, assembly, production line",
        ))

    def test_processor_package_contextual_broll_accepts_real_hardware_assembly_tags(self):
        self.assertTrue(pixabay_semiconductor_context_candidate_allowed(
            "HBM memory stack beside AI accelerator chip package macro",
            "CPU, processor, computer, motherboard, CPU socket, installation, "
            "PC building, hardware, computer assembly, electronic component, "
            "microchip, circuit board, desktop computer, macro",
        ))

    def test_final_qa_accepts_production_cpu_socket_clip_as_contextual_broll(self):
        timeline = [{
            "scene_no": 1,
            "shots": [{
                **shot(
                    "pixabay_scene_01_shot_01.mp4",
                    "HBM memory stack beside AI accelerator chip package macro",
                ),
                "visual_role": "contextual_semiconductor_broll",
            }],
        }]
        credits = [credit(
            "pixabay_scene_01_shot_01.mp4",
            "ronbd",
            "https://pixabay.com/videos/id-32386/",
            "CPU, processor, computer, motherboard, CPU socket, installation, "
            "PC building, hardware, computer assembly, electronic component, "
            "microchip, circuit board, desktop computer, hand, fingertip, "
            "close-up, macro, computer repair, technology, precision",
        )]
        report = validate_visual_semantic_delivery(
            timeline,
            credits,
            topic="SK hynix starts HBM4E chip production as Samsung rivalry intensifies",
        )
        self.assertTrue(report["passed"], report["errors"])
        self.assertEqual(report["checked_pixabay_videos"], 1)

    def test_commons_hbm_gate_rejects_legacy_simm_ddr2_and_1980s_ram(self):
        legacy_items = [
            "File title: NE03204C-42-T6.jpg. Image description: Memory Type SIMM; Capacity 16MB; Pins 72.",
            "File title: Qimonda DDR2 RAM SO-DIMM. Image description: DDR2 RAM.",
            "File title: VERSAbus memory card. Image description: dynamic RAM; circa 1980.",
        ]
        query = "HBM memory stack beside AI accelerator chip package macro"
        for metadata in legacy_items:
            self.assertFalse(commons_hbm_metadata_allowed(query, metadata), metadata)

    def test_final_hbm_qa_rejects_legacy_commons_ram_photo(self):
        timeline = [{
            "scene_no": 1,
            "shots": [{
                **shot("commons_scene_01_shot_02.jpg",
                       "HBM memory stack beside AI accelerator chip package macro"),
                "visual_role": "contextual_semiconductor_broll",
            }],
        }]
        credits = [{
            "type": "Wikimedia Commons image",
            "filename": "commons_scene_01_shot_02.jpg",
            "creator": "mister rf",
            "source_url": "https://commons.wikimedia.org/wiki/File:NE03204C-42-T6.jpg",
            "notes": "File title: NE03204C-42-T6.jpg. Image description: Memory Type SIMM; Capacity 16MB; Pins 72.",
        }]
        report = validate_visual_semantic_delivery(
            timeline, credits, topic="SK hynix HBM4E memory production"
        )
        self.assertFalse(report["passed"])
        self.assertEqual(report["checked_commons_images"], 1)
        self.assertTrue(any("generic legacy RAM imagery" in error for error in report["errors"]))

    def test_commons_hbm_gate_accepts_explicit_stacked_dram_or_hbm_metadata(self):
        query = "HBM stacked DRAM dies high bandwidth memory package"
        self.assertTrue(commons_hbm_metadata_allowed(
            query, "File title: HBM4E stacked DRAM memory package."
        ))
        self.assertTrue(commons_hbm_metadata_allowed(
            query, "File description: High Bandwidth Memory with vertically stacked DRAM dies."
        ))

    def test_context_image_title_contradiction_blocks_contextual_fabrication_tags(self):
        query = "semiconductor wafer fabrication cleanroom"
        tags = "semiconductor, silicon, wafer, cleanroom, fabrication, production"
        self.assertFalse(pixabay_semiconductor_context_candidate_allowed(
            query, tags,
            "https://pixabay.com/photos/telescopic-mirror-mirrors-telescope-74034/",
        ))
        self.assertTrue(pixabay_semiconductor_context_candidate_allowed(
            query, tags,
            "https://pixabay.com/photos/semiconductor-wafer-cleanroom-74035/",
        ))

    def test_generic_factory_or_electronics_tags_do_not_pass_context_gate(self):
        self.assertFalse(pixabay_semiconductor_context_candidate_allowed(
            "semiconductor wafer fabrication cleanroom",
            "factory, manufacturing, worker, welder, metal, sparks",
        ))
        self.assertFalse(pixabay_semiconductor_context_candidate_allowed(
            "semiconductor wafer fabrication cleanroom",
            "computer, server, electronics, circuit, desk",
        ))

    def test_final_hbm_qa_accepts_disclosed_contextual_fab_footage_only(self):
        timeline = [{
            "scene_no": 1,
            "shots": [{
                **shot("wafer.mp4", "semiconductor wafer fabrication cleanroom"),
                "visual_role": "contextual_semiconductor_broll",
            }],
        }]
        credits = [credit(
            "wafer.mp4", "fab-creator", "https://pixabay.com/videos/id-18033/",
            "semiconductor, silicon, wafer, cleanroom, fabrication, processing",
        )]
        report = validate_visual_semantic_delivery(
            timeline, credits, topic="SK hynix HBM4E memory production"
        )
        self.assertTrue(report["passed"], report["errors"])

    def test_final_hbm_qa_rejects_generic_processor_footage_even_when_context_labelled(self):
        timeline = [{
            "scene_no": 1,
            "shots": [{
                **shot("cpu.mp4", "semiconductor wafer fabrication cleanroom"),
                "visual_role": "contextual_semiconductor_broll",
            }],
        }]
        credits = [credit(
            "cpu.mp4", "cpu-creator", "https://pixabay.com/videos/id-18034/",
            "cpu, processor, computer, server, circuit board",
        )]
        report = validate_visual_semantic_delivery(
            timeline, credits, topic="SK hynix HBM4E memory production"
        )
        self.assertFalse(report["passed"])
        self.assertTrue(any("Contextual semiconductor B-roll lacks" in error for error in report["errors"]))

    def test_memory_specific_video_tags_pass(self):
        self.assertTrue(pixabay_hbm_candidate_allowed(
            "HBM memory stack DRAM package",
            "HBM, DRAM, memory, silicon, stacked die",
            "https://pixabay.com/videos/id-18032/",
            kind="video", hbm_topic=True,
        ))

    def test_christmas_gifts_photo_blocked_even_with_false_memory_tags(self):
        self.assertFalse(pixabay_hbm_candidate_allowed(
            "HBM stacked DRAM memory package hero",
            "DIMM, RAM, memory, chip, semiconductor, DRAM",
            "https://pixabay.com/photos/gifts-presents-shiny-christmas-2178635/",
            kind="image", hbm_topic=True,
        ))

    def test_generic_cpu_macro_image_without_memory_title_blocked(self):
        self.assertFalse(pixabay_hbm_candidate_allowed(
            "HBM memory package fine pin connections",
            "microchip, chip, semiconductor, processor, silicon, package, pin",
            "https://pixabay.com/photos/cpu-processor-macro-pen-pin-564771/",
            kind="image", hbm_topic=True,
        ))

    def test_generic_ram_module_is_not_mistaken_for_hbm_image(self):
        self.assertFalse(pixabay_hbm_candidate_allowed(
            "HBM memory chip",
            "RAM, memory, chip, semiconductor, DRAM",
            "https://pixabay.com/photos/tech-ram-gpu-technology-computer-1137487/",
            kind="image", hbm_topic=True,
        ))

    def test_stacked_dram_memory_image_is_allowed(self):
        self.assertTrue(pixabay_hbm_candidate_allowed(
            "HBM stacked DRAM memory die",
            "DRAM, memory, stacked die, HBM",
            "https://pixabay.com/photos/hbm-stacked-dram-memory-die-1137487/",
            kind="image", hbm_topic=True,
        ))

    def test_non_hbm_topic_keeps_existing_source_search(self):
        self.assertTrue(pixabay_hbm_candidate_allowed(
            "robot welding arm",
            "welding, industrial robot",
            "https://pixabay.com/videos/id-12345/",
            kind="video", hbm_topic=False,
        ))

    def test_final_qa_rejects_irrelevant_christmas_image(self):
        timeline=[{"scene_no":1,"shots":[shot("gift.jpg","HBM stacked DRAM memory package")]}]
        credits=[credit("gift.jpg","gift-maker","https://pixabay.com/photos/gifts-presents-shiny-christmas-2178635/","DIMM, RAM, memory, chip, semiconductor, DRAM",kind="image")]
        report=validate_visual_semantic_delivery(timeline,credits,topic="HBM4E memory")
        self.assertFalse(report["passed"])
        self.assertEqual(report["checked_pixabay_images"],1)

    def test_final_qa_rejects_generic_processor_video(self):
        timeline=[{"scene_no":1,"shots":[shot("cpu.mp4","HBM memory stack DRAM package")]}]
        credits=[credit("cpu.mp4","cpu-creator","https://pixabay.com/videos/id-18031/","CPU, processor, motherboard, microchip, circuit board")]
        report=validate_visual_semantic_delivery(timeline,credits,topic="HBM4E memory")
        self.assertFalse(report["passed"])

    def test_network_security_analyst_query_is_not_misclassified_as_physical_server_room(self):
        from visual_semantic_qa import pixabay_query_tags_contradict

        tags = "cybersecurity, analyst, network, security, dashboard, computer monitor"
        self.assertFalse(pixabay_query_tags_contradict(
            "security analyst monitoring server network", tags
        ))

    def test_explicit_data_centre_query_still_requires_physical_server_evidence(self):
        from visual_semantic_qa import pixabay_query_tags_contradict

        self.assertTrue(pixabay_query_tags_contradict(
            "data center server racks", "cybersecurity, analyst, network, dashboard"
        ))

    def test_general_astronomy_video_matches_its_own_query_terms(self):
        timeline=[{"scene_no":1,"shots":[shot("nebula.mp4","supernova explosion nebula star field")]}]
        credits=[credit("nebula.mp4","astro-creator","https://pixabay.com/videos/id-18040/","supernova, nebula, star field, space")]
        report=validate_visual_semantic_delivery(timeline,credits,topic="A nearby supernova reshapes a nebula")
        self.assertTrue(report["passed"],report["errors"])

    def test_general_climate_video_matches_its_own_query_terms(self):
        timeline=[{"scene_no":1,"shots":[shot("climate.mp4","glacier melt ocean temperature satellite")]}]
        credits=[credit("climate.mp4","climate-creator","https://pixabay.com/videos/id-18041/","glacier, melt, ocean, temperature, satellite")]
        report=validate_visual_semantic_delivery(timeline,credits,topic="How glacier melt is changing ocean circulation")
        self.assertTrue(report["passed"],report["errors"])

    def test_access_badge_reader_synonyms_match_two_distinct_scene_concepts(self):
        timeline=[{"scene_no":1,"shots":[shot("badge.mp4","employee access badge reader office security")]}]
        credits=[credit("badge.mp4","badge-creator","https://pixabay.com/videos/id-18042/","person, turnstile, credential, security, office")]
        report=validate_visual_semantic_delivery(timeline,credits,topic="How a cyber breach exposed employee credentials")
        self.assertTrue(report["passed"], report["errors"])
        concepts=report["asset_results"][0]["matched_semantic_groups"]
        self.assertIn("credential", concepts)
        self.assertIn("person", concepts)

    def test_code_and_computer_synonyms_match_distinct_concepts(self):
        timeline=[{"scene_no":1,"shots":[shot("coding.mp4","computer programmer typing source code")]}]
        credits=[credit("coding.mp4","code-creator","https://pixabay.com/videos/id-18043/","workstation, developer, coding, keyboard")]
        report=validate_visual_semantic_delivery(timeline,credits,topic="A software source-code security incident")
        self.assertTrue(report["passed"], report["errors"])

    def test_server_room_cable_tags_match_distinct_requested_concepts(self):
        timeline=[{"scene_no":1,"shots":[shot("server.mp4","data center server racks")]}]
        credits=[credit(
            "server.mp4","server-creator","https://pixabay.com/videos/id-18045/",
            "cable, ethernet, patch panel, network, server rack, data center, RJ45 connector",
        )]
        report=validate_visual_semantic_delivery(timeline,credits,topic="A cloud security incident")
        self.assertTrue(report["passed"], report["errors"])
        self.assertGreaterEqual(len(report["asset_results"][0]["matched_semantic_groups"]),2)

    def test_server_room_query_rejects_telecommunications_tower_tags(self):
        from visual_semantic_qa import pixabay_query_tags_contradict
        query="secure cloud infrastructure data center"
        tags="telecommunication tower, antenna, broadcasting, radio, transmission, infrastructure, cloud, cityscape"
        self.assertTrue(pixabay_query_tags_contradict(query,tags))

    def test_server_room_query_keeps_explicit_server_rack_with_secondary_transmission_tags(self):
        from visual_semantic_qa import pixabay_query_tags_contradict
        query="server room network cabling close up cloud computing server room"
        tags=(
            "data center, server rack, network cable, fiber-optic, ethernet, cable management, "
            "computer network, server, networking, internet, digital infrastructure, "
            "information technology, communication, connectivity, data transmission, "
            "technology, close-up, colorful, equipment"
        )
        self.assertFalse(pixabay_query_tags_contradict(query,tags))

    def test_server_rack_evidence_overrides_telecommunications_secondary_tags(self):
        from visual_semantic_qa import pixabay_query_tags_contradict
        query="cloud computing server room"
        tags=(
            "server rack, data center, server, telecommunications, data transmission, "
            "network cable, ethernet, connectivity"
        )
        self.assertFalse(pixabay_query_tags_contradict(query,tags))

    def test_cloud_bridge_is_not_accepted_as_server_room_footage(self):
        from visual_semantic_qa import pixabay_query_tags_contradict
        query="secure cloud infrastructure data center"
        tags=(
            "bridge, railway bridge, Linz, Danube, Austria, river, steel, architecture, "
            "infrastructure, arch bridge, cable-stayed bridge, modern, landmark, "
            "reflection, cloud, sky, hill, water, timelapse, panorama"
        )
        self.assertTrue(pixabay_query_tags_contradict(query,tags))

    def test_final_qa_rejects_tower_video_even_when_cloud_tag_overlaps(self):
        timeline=[{"scene_no":1,"shots":[shot("tower.mp4","secure cloud infrastructure data center")]}]
        credits=[credit(
            "tower.mp4","tower-creator","https://pixabay.com/videos/id-18046/",
            "telecommunication tower, antenna, broadcasting, radio, transmission, infrastructure, cloud, cityscape",
        )]
        report=validate_visual_semantic_delivery(timeline,credits,topic="A cloud security incident")
        self.assertFalse(report["passed"])
        self.assertTrue(any("contradict" in error for error in report["errors"]))

    def test_scene_specific_aliases_match_access_and_security_queries(self):
        from visual_semantic_qa import _matched_semantic_groups
        access=_matched_semantic_groups(
            "employee access badge reader office security",
            "person, turnstile, credential, security, office",
        )
        self.assertGreaterEqual(len(access),2)
        code=_matched_semantic_groups(
            "computer programmer typing source code",
            "workstation, developer, coding, keyboard",
        )
        self.assertGreaterEqual(len(code),2)

    def test_semantic_gate_still_rejects_single_generic_overlap(self):
        timeline=[{"scene_no":1,"shots":[shot("weak.mp4","employee keycard entry secure server room")]}]
        credits=[credit("weak.mp4","weak-creator","https://pixabay.com/videos/id-18044/","secure, abstract, technology, background")]
        report=validate_visual_semantic_delivery(timeline,credits,topic="A security incident")
        self.assertFalse(report["passed"])
        self.assertTrue(any("at least two are required" in error for error in report["errors"]))

    def test_final_qa_passes_memory_tagged_pixabay_video(self):
        timeline=[{"scene_no":1,"shots":[shot("ram.mp4","HBM memory stack DRAM package")]}]
        credits=[credit("ram.mp4","memory-creator","https://pixabay.com/videos/id-18032/","HBM, DRAM, memory, silicon, stacked die")]
        report=validate_visual_semantic_delivery(timeline,credits,topic="HBM4E memory")
        self.assertTrue(report["passed"],report["errors"])

    def test_duplicate_image_ids_are_rejected(self):
        timeline=[{"scene_no":1,"shots":[shot("one.jpg","HBM memory package"),shot("two.jpg","HBM memory package")]}]
        url="https://pixabay.com/photos/ram-memory-module-10001/"
        credits=[
            credit("one.jpg","creator-a",url,"memory, RAM",kind="image"),
            credit("two.jpg","creator-b",url,"memory, RAM",kind="image"),
        ]
        report=validate_visual_semantic_delivery(timeline,credits,topic="HBM4E memory")
        self.assertFalse(report["passed"])
        self.assertEqual(len(report["duplicate_source_ids"]),1)

    def test_creator_limit_counts_images_and_videos(self):
        timeline=[{"scene_no":1,"shots":[shot("one.mp4","HBM memory package"),shot("two.jpg","HBM memory package")]}]
        credits=[
            credit("one.mp4","same-creator","https://pixabay.com/videos/id-10001/","HBM, DRAM",kind="video"),
            credit("two.jpg","same-creator","https://pixabay.com/photos/hbm-stacked-dram-memory-package-10002/","RAM, DRAM, memory, HBM, stacked",kind="image"),
        ]
        report=validate_visual_semantic_delivery(timeline,credits,topic="HBM4E memory")
        self.assertTrue(report["passed"], report["errors"])
        self.assertEqual(report["checked_pixabay_assets"],2)


    def test_green_screen_stock_video_is_rejected_for_documentary_use(self):
        self.assertTrue(pixabay_asset_metadata_contradicts(
            "cybersecurity analysts monitoring network dashboard",
            "surveillance, control room, security, green-screen, chroma-key, monitor",
            "https://pixabay.com/videos/id-99048/",
            kind="video",
        ))
        self.assertFalse(pixabay_asset_metadata_contradicts(
            "green screen chroma key tutorial",
            "green-screen, chroma-key, monitor",
            "https://pixabay.com/videos/id-99049/",
            kind="video",
        ))

    def test_smart_home_stock_image_is_rejected_for_enterprise_incident_response(self):
        self.assertTrue(pixabay_asset_metadata_contradicts(
            "incident response team monitoring network security screens",
            "smart home, house, wifi, wireless, network, security, monitoring",
            "https://pixabay.com/photos/smart-home-house-3317438/",
            kind="image",
        ))
        self.assertFalse(pixabay_asset_metadata_contradicts(
            "employee access badge reader office security",
            "door, lock, access control, credential, security",
            "https://pixabay.com/photos/door-lock-security-4905021/",
            kind="image",
        ))

    def test_final_semantic_qa_rejects_green_screen_clip_even_when_tags_overlap(self):
        timeline = [{
            "scene_no": 1,
            "shots": [shot(
                "green-screen.mp4",
                "cybersecurity analysts monitoring network security dashboard",
            )],
        }]
        credits = [credit(
            "green-screen.mp4", "creator",
            "https://pixabay.com/videos/id-99048/",
            "surveillance, control room, security, green-screen, chroma-key, monitor",
        )]
        report = validate_visual_semantic_delivery(
            timeline, credits, topic="Google Gemini code security incident",
        )
        self.assertFalse(report["passed"])
        self.assertTrue(any("green-screen/chroma-key" in error for error in report["errors"]))

    def test_final_semantic_qa_rejects_smart_home_still_for_incident_response(self):
        timeline = [{
            "scene_no": 1,
            "shots": [shot(
                "smart-home.jpg",
                "incident response team monitoring network security screens",
            )],
        }]
        credits = [credit(
            "smart-home.jpg", "creator",
            "https://pixabay.com/photos/smart-home-house-3317438/",
            "smart home, house, wifi, wireless, network, security, monitoring",
            kind="image",
        )]
        report = validate_visual_semantic_delivery(
            timeline, credits, topic="Google Gemini code security incident",
        )
        self.assertFalse(report["passed"])
        self.assertTrue(any("unrelated residential image" in error for error in report["errors"]))


if __name__=="__main__":
    unittest.main()

    def test_security_scene_rejects_residential_smart_lock_by_provider_tags(self):
        from visual_semantic_qa import pixabay_asset_metadata_contradicts

        self.assertTrue(pixabay_asset_metadata_contradicts(
            "employee access badge reader office security",
            "smart-lock, digital-lock, home-security, card-reader, door",
            "https://pixabay.com/photos/smart-home-door-security-control-4905021/",
            kind="image",
        ))

    def test_incident_response_screen_synonyms_provide_two_semantic_concepts(self):
        from visual_semantic_qa import _matched_semantic_groups

        groups = _matched_semantic_groups(
            "incident response team monitoring network security screens",
            "video, recording, monitoring, monitor, internet, computer, screen, digital",
        )
        self.assertIn("monitoring", groups)
        self.assertIn("computing_device", groups)
        self.assertGreaterEqual(len(groups), 2)
