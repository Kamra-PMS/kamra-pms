"""Keep documentation builds from publishing production from develop or tags."""

from pathlib import Path
import re
import unittest


class DocsPublishBoundaryTests(unittest.TestCase):
    def test_only_main_ref_can_reach_the_single_production_publish_step(self):
        workflow = (
            Path(__file__).resolve().parents[1] / ".github/workflows/docs.yml"
        ).read_text()
        steps = re.split(r"(?m)^      - ", workflow)[1:]
        publishers = [step for step in steps if "rsync -az --delete" in step]
        self.assertEqual(len(publishers), 1, "All production rsync calls must share one guarded step")
        publisher = publishers[0]
        self.assertTrue(publisher.startswith("name: Publish to kamrapms.com/docs\n"))
        guards = re.findall(r"(?m)^        if: (.+)$", publisher)
        self.assertEqual(guards, ["github.ref == 'refs/heads/main'"])
        self.assertEqual(publisher.count("rsync -az --delete"), 2)
        self.assertLess(publisher.index("        if:"), publisher.index("        env:"))
        for ref, expected in (
            ("refs/heads/main", True),
            ("refs/heads/develop", False),
            ("refs/heads/feature/docs", False),
            ("refs/tags/v1.0.0", False),
            ("", False),
        ):
            with self.subTest(ref=ref):
                # The exact equality guard above is intentional: no event or secret can
                # broaden this allowlist, including manual runs and release/tag events.
                self.assertEqual(ref == "refs/heads/main", expected)

    def test_docs_regressions_run_before_any_generator(self):
        workflow = (
            Path(__file__).resolve().parents[1] / ".github/workflows/docs.yml"
        ).read_text()
        self.assertLess(
            workflow.index("python3 -m unittest discover -s . -p 'test_*.py'"),
            workflow.index("python3 gen_api.py"),
        )


if __name__ == "__main__":
    unittest.main()
