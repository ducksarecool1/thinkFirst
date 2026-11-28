import unittest

from app.application import Application


class TestApplication(unittest.TestCase):
    def test_starts_on_home_view(self):
        app = Application()
        app.withdraw()
        try:
            self.assertIn("HomeView", app.views)
        finally:
            app.destroy()


if __name__ == "__main__":
    unittest.main()
