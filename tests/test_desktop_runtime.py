import unittest

from x_agent.desktop_runtime import open_new_chrome_home


class DesktopRuntimeTest(unittest.TestCase):
    def test_open_new_chrome_home_uses_expected_open_command(self) -> None:
        calls = []

        open_new_chrome_home(
            target_home_url="https://x.com/home",
            run_process=lambda args, check: calls.append((args, check)),
        )

        self.assertEqual(
            calls,
            [
                (
                    ["open", "-n", "-a", "Google Chrome", "--args", "https://x.com/home"],
                    True,
                )
            ],
        )


if __name__ == '__main__':
    unittest.main()