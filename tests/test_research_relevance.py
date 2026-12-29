import unittest

from research_relevance import (
    filter_relevant_scholarly_records,
    scholarly_topic_match_score,
)


class ScholarlyTopicRelevanceTests(unittest.TestCase):
    def test_brain_sleep_paper_does_not_match_brain_computer_interface_topic(self):
        topic = "Get Ready for AI in Your Brain"
        source = {
            "title": "How white and pink noise affect your sleep and your brain",
            "abstract": (
                "This study examines auditory noise, sleep quality, attention and brain activity "
                "during rest. It does not discuss brain-computer interfaces, neural electrodes, "
                "implants, or recording and decoding neural signals."
            ),
        }
        self.assertEqual(scholarly_topic_match_score(topic, source), 0)
        accepted, rejected = filter_relevant_scholarly_records(topic, [source])
        self.assertEqual(accepted, [])
        self.assertEqual(rejected, [source["title"]])

    def test_generic_ai_education_paper_does_not_match_brain_interface_topic(self):
        topic = "AI in your brain: brain-computer interfaces"
        source = {
            "title": "Educator readiness for artificial intelligence",
            "abstract": (
                "This research evaluates how teachers use artificial intelligence tools "
                "to prepare lessons and assess student learning."
            ),
        }
        self.assertEqual(scholarly_topic_match_score(topic, source), 0)

    def test_neural_electrode_interface_papers_match_bci_topic(self):
        topic = "AI in your brain: brain-computer interfaces"
        sources = [
            {
                "title": "A high-density cortical electrode array for brain-computer interfaces",
                "abstract": (
                    "The implant records neural activity from the cerebral cortex and uses "
                    "signal decoding to translate intended movement into computer commands."
                ),
            },
            {
                "title": "Neural interface decoding with intracortical microelectrodes",
                "abstract": (
                    "This study evaluates an implanted electrode array, cortical neural signals "
                    "and a brain computer interface for communication."
                ),
            },
            {
                "title": "Brain-machine interfaces using flexible neural probes",
                "abstract": (
                    "Flexible electrodes measure neuronal activity in brain tissue and support "
                    "neuroprosthetic control through neural signal decoding."
                ),
            },
        ]
        accepted, rejected = filter_relevant_scholarly_records(topic, sources)
        self.assertEqual(len(accepted), 3)
        self.assertEqual(rejected, [])

    def test_single_named_instrument_topic_can_match_multiple_relevant_papers(self):
        topic = "NASA Roman Space Telescope"
        sources = [
            {"title": "Roman Space Telescope will map the Milky Way", "abstract": "Roman is designed to survey the galaxy."},
            {"title": "Roman telescope wide field imaging", "abstract": "The Roman observatory uses a wide field instrument."},
            {"title": "Roman Space Telescope microlensing survey", "abstract": "Roman will observe microlensing events."},
        ]
        accepted, rejected = filter_relevant_scholarly_records(topic, sources)
        self.assertEqual(len(accepted), 3)
        self.assertEqual(rejected, [])

    def test_general_topic_requires_at_least_two_specific_terms(self):
        topic = "silicon wafer manufacturing"
        weak = {"title": "A new manufacturing process", "abstract": "A general process is described."}
        strong = {
            "title": "Silicon wafer processing for semiconductor fabrication",
            "abstract": "The paper studies silicon wafer surface processing and semiconductor fabrication."
        }
        self.assertEqual(scholarly_topic_match_score(topic, weak), 0)
        self.assertGreaterEqual(scholarly_topic_match_score(topic, strong), 2)


if __name__ == "__main__":
    unittest.main()
