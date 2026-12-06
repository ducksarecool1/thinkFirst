import unittest

from app.application import Application


class TestApplication(unittest.TestCase):
    def setUp(self) -> None:
        self.app = Application()
        self.app.withdraw()

    def tearDown(self) -> None:
        self.app.destroy()

    def test_starts_on_home_view(self) -> None:
        home = self.app.views["HomeView"]
        self.assertIn("HomeView", self.app.views)
        self.assertEqual(self.app.current_view, "HomeView")
        self.assertEqual(home.role, "student")
        self.assertEqual(home.mode_label.cget("text"), "Sign in as student")

    def test_student_login_button(self) -> None:
        home = self.app.views["HomeView"]
        home.student_btn.invoke()
        self.assertEqual(home.mode_label.cget("text"), "Sign in as student")

        home.username_var.set("testuser")
        home.password_var.set("testpass")
        home.login_btn.invoke()

        self.assertEqual(self.app.current_user, "testuser")
        self.assertEqual(self.app.current_view, "DashboardView")
        self.assertEqual(home.password_var.get(), "")
        self.assertEqual(
            self.app.views["DashboardView"].welcome_label.cget("text"),
            "Signed in as testuser",
        )

    def test_teacher_login_button(self) -> None:
        home = self.app.views["HomeView"]
        home.teacher_btn.invoke()
        self.assertEqual(home.mode_label.cget("text"), "Sign in as teacher")

        home.username_var.set("testteacher")
        home.password_var.set("teacherpass")
        home.login_btn.invoke()

        self.assertEqual(self.app.current_user, "testteacher")
        self.assertEqual(self.app.current_view, "TeacherDashboardView")
        self.assertEqual(home.password_var.get(), "")
        self.assertEqual(
            self.app.views["TeacherDashboardView"].welcome_label.cget("text"),
            "Signed in as testteacher",
        )

    def test_wrong_role_login_rejected(self) -> None:
        home = self.app.views["HomeView"]
        home.teacher_btn.invoke()
        home.username_var.set("testuser")
        home.password_var.set("testpass")
        home.login_btn.invoke()

        self.assertIsNone(self.app.current_user)
        self.assertEqual(self.app.current_view, "HomeView")
        self.assertEqual(
            home.feedback_label.cget("text"), "Invalid username or password."
        )


if __name__ == "__main__":
    unittest.main()
