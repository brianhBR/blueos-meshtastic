"""BlueOS extension server."""

import logging
import os
import threading

from robyn import Robyn

from .config import settings
from .radio import session
from .routes import register_routes

logger = logging.getLogger(__name__)


def create_app() -> Robyn:
    logging.basicConfig(level=logging.INFO)
    app = Robyn(__file__)
    register_routes(app)

    @app.startup_handler
    def startup():
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        (settings.data_dir / "logs").mkdir(parents=True, exist_ok=True)
        threading.Thread(target=session.restore, name="mesh-restore", daemon=True).start()

    frontend = None
    for path in (
        "/app/frontend/dist",
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "frontend", "dist")),
    ):
        if os.path.exists(path):
            frontend = path
            break
    if frontend:
        logger.info("serving frontend from %s", frontend)
        app.serve_directory(route="/", directory_path=frontend, index_file="index.html", show_files_listing=False)
    return app


def run() -> None:
    app = create_app()
    app.start(host=settings.host, port=settings.port)


if __name__ == "__main__":
    run()
