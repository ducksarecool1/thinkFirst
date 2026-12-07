from app import dev_reload
from app.application import Application


def main() -> None:
    app = Application()
    dev_reload.install(app)
    app.mainloop()


if __name__ == "__main__":
    main()
