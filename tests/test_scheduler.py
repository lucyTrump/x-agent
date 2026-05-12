import unittest

from x_agent.scheduler import resolve_schedule_next_due, resolve_schedule_start_due


class SchedulerHelpersTest(unittest.TestCase):
    def test_resolve_schedule_start_due(self) -> None:
        self.assertEqual(resolve_schedule_start_due(100.0, 60, True), 100.0)
        self.assertEqual(resolve_schedule_start_due(100.0, 60, False), 160.0)

    def test_resolve_schedule_next_due(self) -> None:
        self.assertEqual(resolve_schedule_next_due(100.0, 60), 160.0)


if __name__ == '__main__':
    unittest.main()
