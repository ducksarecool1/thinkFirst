# ThinkFirst
## Run
    python main.py

## Test
    python -m unittest

## Layout
    main.py              entry point
    app/config.py        settings and constants
    app/application.py   main window (menu, view container, status bar)
    app/menu.py          menu bar
    app/views/           screens; subclass BaseView, register in Application
    app/widgets/         reusable widgets
    assets/              icons and images
    tests/               unit tests

## Adding a view
1. Create `app/views/my_view.py` with `class MyView(BaseView)` and implement `build()`.
2. Export it from `app/views/__init__.py`.
3. Add it to `self._register_views(...)` in `application.py`.
4. Switch to it with `app.show_view("MyView")`.
