"""Never load developer credentials during offline tests."""
import os
from backend.config import Settings

os.environ["DEBUG"] = "false"

Settings.model_config["env_file"] = None
