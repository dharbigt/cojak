import sys
import os
import site
from pathlib import Path
from datetime import datetime
import traceback

# Resolve project and venv paths relative to this file so deployments don't depend on a hardcoded location.
BASE_DIR = Path(__file__).resolve().parent
PROJECT_HOME = str(BASE_DIR)
VENV_PATH = BASE_DIR / "geo"

# Simple file logger so we get feedback even when the web server swallows import errors.
LOG_FILE = BASE_DIR / "instance" / "wsgi.log"


def log_line(message: str) -> None:
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(f"{datetime.utcnow().isoformat()}Z {message}\n")
    except Exception:
        # Avoid masking the real failure if logging itself blows up.
        pass


log_line("Loading WSGI")

# Add the virtual environment's site-packages (pick the detected pythonX.Y) and project root to sys.path.
site_packages_dirs = list((VENV_PATH / "lib").glob("python*/site-packages"))
if site_packages_dirs:
    site.addsitedir(site_packages_dirs[0])
    sys.path.insert(0, str(site_packages_dirs[0]))
else:
    log_line("WARNING: No site-packages directory found under geo/lib")
sys.path.insert(0, PROJECT_HOME)

# Ensure the venv binaries are first on PATH for any subprocesses.
bin_path = VENV_PATH / "bin"
os.environ["PATH"] = str(bin_path) + os.pathsep + os.environ.get("PATH", "")

# Activate the virtual environment manually when the helper exists (virtualenv provides it, venv does not).
activate_env = bin_path / "activate_this.py"
if activate_env.is_file():
    with activate_env.open() as f:
        exec(f.read(), {"__file__": str(activate_env)})
else:
    log_line("INFO: activate_this.py not present (expected when using stdlib venv)")

# Optionally load a .env file if present.
try:
    from dotenv import load_dotenv
except Exception:
    log_line("WARNING: python-dotenv not available; skipping .env load")
else:
    env_path = BASE_DIR / ".env"
    if env_path.exists():
        load_dotenv(env_path)
        log_line("Loaded .env")

try:
    # Import and create the application
    from app import create_app

    application = create_app()
    log_line("WSGI application created successfully")
except Exception:
    log_line("ERROR: Failed to load WSGI application")
    try:
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            traceback.print_exc(file=fh)
    except Exception:
        pass
    raise
