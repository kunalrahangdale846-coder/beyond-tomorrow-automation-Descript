import unittest

from research_evidence import approve_research_package


class ResearchEvidencePolicyTests(unittest.TestCase):
    def test_company_primary_plus_two_independent_reports_is_approved(self):
        sources = [
            {
                "title": "SK hynix HBM4E mass production",
                "type": "Company primary-source announcement",
                "url": "https://news.skhynix.com/en/mass-production-hbm4e/",
            },
            {
                "title": "Reuters report",
                "type": "Independent news report",
                "url": "https://www.reuters.com/world/asia-pacific/story/",
            },
            {
                "title": "Yonhap report",
                "type": "Independent news report",
                "url": "https://en.yna.co.kr/view/AEN20261227000500320",
            },
        ]
        urls, mode = approve_research_package(sources)
        self.assertEqual(len(urls), 3)
        self.assertIn("two independent publishers", mode)

    def test_two_reports_from_same_domain_do_not_count_as_independent_publishers(self):
        sources = [
            {"type": "Company primary-source announcement", "url": "https://news.skhynix.com/a"},
            {"type": "Independent news report", "url": "https://www.reuters.com/a"},
            {"type": "Independent news report", "url": "https://www.reuters.com/b"},
        ]
        self.assertEqual(approve_research_package(sources), ([], ""))

    def test_rejects_a_news_only_package_without_an_official_primary_source(self):
        sources = [
            {"type": "Independent news report", "url": "https://www.reuters.com/a"},
            {"type": "Independent news report", "url": "https://en.yna.co.kr/b"},
            {"type": "Independent news report", "url": "https://www.bbc.com/c"},
        ]
        self.assertEqual(approve_research_package(sources), ([], ""))

    def test_existing_research_brief_remains_supported(self):
        sources = [{
            "title": "Google Search-grounded primary-source research brief",
            "url": "https://nasa.gov/a;https://esa.int/b;https://noaa.gov/c",
        }]
        urls, mode = approve_research_package(sources)
        self.assertEqual(len(urls), 3)
        self.assertIn("Google Search-grounded", mode)

    def test_existing_nasa_primary_package_remains_supported(self):
        sources = [
            {"type": "NASA primary-source mission update", "url": f"https://nasa.gov/{i}"}
            for i in range(3)
        ]
        urls, mode = approve_research_package(sources)
        self.assertEqual(len(urls), 3)
        self.assertIn("NASA", mode)


if __name__ == "__main__":
    unittest.main()
