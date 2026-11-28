"""Entry point for the ThinkFirst application."""

from app.application import Application


def main() -> None:
    app = Application()
    app.mainloop()


if __name__ == "__main__":
    main()
