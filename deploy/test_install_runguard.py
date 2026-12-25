import unittest

import install_runguard as setup


class Scheduler(unittest.TestCase):
    def setUp(self):
        self.data = setup.policy("https://github.com/example/demo.git")

    def test_cron_keeps_schedule_locks_and_logging(self):
        before = ("30 12 * * * cd ~/regular_paper && flock -n /tmp/job.lock "
                  "timeout 20m python3 run_daily.py >> logs/example.log 2>&1\n")
        after, manual = setup.cron_text(before, self.data)
        self.assertFalse(manual)
        self.assertIn("flock -n /tmp/job.lock timeout 20m $HOME/.local/bin/rg-auto", after)
        self.assertIn("run regular -- /usr/bin/python3 run_daily.py >> logs/example.log 2>&1", after)
        self.assertEqual(after, setup.cron_text(after, self.data)[0])

    def test_unrelated_and_unsupported_commands(self):
        other = "0 8 * * * cd ~/other && python3 run_daily.py >> ~/regular_paper/test.log\n"
        unknown = "0 9 * * * cd ~/regular_paper && python3 run_daily.py --config other\n"
        after, manual = setup.cron_text(other + unknown, self.data)
        self.assertEqual(manual, [2])
        self.assertTrue(after.startswith(other + unknown))

    def test_environment_override_denied(self):
        self.assertIn("REGULAR_CONFIG", self.data["projects"]["regular"]["deny_env"])
        self.assertIn("REGULAR_PROFILE", self.data["projects"]["regular"]["deny_env"])

    def test_manual_launcher_is_separate_from_runtime(self):
        script = setup.launcher(self.data)
        self.assertIn("-I -m runguard.cli", script)
        self.assertNotIn("PUSHPLUS_TOKEN", script)
        self.assertIn("RG_BAD_OVERRIDE", script)
        self.assertNotIn(" release ", script)


if __name__ == "__main__":
    unittest.main()
