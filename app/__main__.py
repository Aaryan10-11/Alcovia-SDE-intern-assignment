"""`python -m app` starts the service on $PORT (default 8000)."""
import os

import uvicorn

uvicorn.run("app.main:app", host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 8000)))
