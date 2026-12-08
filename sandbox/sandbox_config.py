"""Validated configuration of the Docker sandbox (Phase 0).

Nothing here talks to Docker: the module only holds the settings that the
command builders in ``docker_command`` turn into argument lists.
"""

import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

BOARD_DIR = Path(__file__).resolve().parent.parent / "board"
if str(BOARD_DIR) not in sys.path:
    sys.path.insert(0, str(BOARD_DIR))

import board  # noqa: E402

DEFAULT_IMAGE = "fabrica-sandbox"
DEFAULT_CONTAINER_NAME = "fabrica-sandbox-run"
DEFAULT_CPUS = 2
DEFAULT_MEMORY = "4g"
DEFAULT_TIMEOUT_S = 600
DEFAULT_BUDGET_USD = 0.5

MAX_CPUS = 8
MIN_PORT = 1024
MAX_PORT = 65535
RESCUE_SUBDIR = Path(board.RUNS_DIR)

MEMORY_PATTERN = re.compile(r"[1-9][0-9]*[mg]")
CONTAINER_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
IMAGE_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@-]*")

INVALID_CPUS_MESSAGE = "cpus must be greater than 0 and at most {max_cpus}"
INVALID_MEMORY_MESSAGE = "memory must look like '512m' or '4g'"
INVALID_TIMEOUT_MESSAGE = "timeout_s must be a finite number greater than 0"
INVALID_BUDGET_MESSAGE = "budget_usd must be a finite number greater than 0"
INVALID_PORT_MESSAGE = "viewer_port must be between {min_port} and {max_port}"
INVALID_REPO_MESSAGE = "repo_path must be an existing directory"
INVALID_PLUGIN_MESSAGE = "plugin_snapshot must be an existing directory"
INVALID_IMAGE_MESSAGE = "image is not a valid Docker image reference"
INVALID_CONTAINER_MESSAGE = "container_name is not a valid Docker container name"


def check_positive_number(value: float, message: str) -> None:
    """Require a finite number greater than 0 that is not a ``bool``.

    Args:
        value: Number to validate.
        message: Error message used when the value is rejected.

    Raises:
        ValueError: If ``value`` is a ``bool``, is not finite, is an integer too
            large to convert to a float, or is not greater than 0.
    """
    try:
        rejected = isinstance(value, bool) or not math.isfinite(value) or value <= 0
    except OverflowError as error:
        raise ValueError(message) from error
    if rejected:
        raise ValueError(message)


@dataclass(frozen=True)
class SandboxConfig:
    """Settings of one sandbox run.

    Attributes:
        repo_path: Host repository mounted read-only into the container; stored
            as an absolute resolved path.
        plugin_snapshot: Host folder with the plugin snapshot, mounted
            read-only; stored as an absolute resolved path.
        image: Name of the built sandbox image.
        container_name: Name given to the container.
        cpus: CPU limit for the container.
        memory: Memory limit (also used as the swap limit), such as ``4g``.
        timeout_s: Timeout of each agent call, in seconds.
        budget_usd: Spending cap of each Claude call, in USD.
        viewer_port: Port of the trace viewer, or ``None`` for no viewer.
        rescue_dir: Host folder where ``traces.db`` copies are saved. Defaults
            to ``<repo_path>/.harness/corridas``.
    """

    repo_path: Path
    plugin_snapshot: Path
    image: str = DEFAULT_IMAGE
    container_name: str = DEFAULT_CONTAINER_NAME
    cpus: float = DEFAULT_CPUS
    memory: str = DEFAULT_MEMORY
    timeout_s: int = DEFAULT_TIMEOUT_S
    budget_usd: float = DEFAULT_BUDGET_USD
    viewer_port: Optional[int] = None
    rescue_dir: Optional[Path] = None

    def __post_init__(self) -> None:
        """Validate every field and fill the default rescue folder.

        Raises:
            ValueError: If any field is out of range or malformed.
        """
        if not 0 < self.cpus <= MAX_CPUS:
            raise ValueError(INVALID_CPUS_MESSAGE.format(max_cpus=MAX_CPUS))
        if not MEMORY_PATTERN.fullmatch(self.memory):
            raise ValueError(INVALID_MEMORY_MESSAGE)
        check_positive_number(self.timeout_s, INVALID_TIMEOUT_MESSAGE)
        check_positive_number(self.budget_usd, INVALID_BUDGET_MESSAGE)
        if self.viewer_port is not None and not MIN_PORT <= self.viewer_port <= MAX_PORT:
            raise ValueError(
                INVALID_PORT_MESSAGE.format(min_port=MIN_PORT, max_port=MAX_PORT)
            )
        repo_path = Path(self.repo_path).resolve()
        plugin_snapshot = Path(self.plugin_snapshot).resolve()
        if not repo_path.is_dir():
            raise ValueError(INVALID_REPO_MESSAGE)
        if not plugin_snapshot.is_dir():
            raise ValueError(INVALID_PLUGIN_MESSAGE)
        object.__setattr__(self, "repo_path", repo_path)
        object.__setattr__(self, "plugin_snapshot", plugin_snapshot)
        if not IMAGE_PATTERN.fullmatch(self.image):
            raise ValueError(INVALID_IMAGE_MESSAGE)
        if not CONTAINER_NAME_PATTERN.fullmatch(self.container_name):
            raise ValueError(INVALID_CONTAINER_MESSAGE)
        if self.rescue_dir is None:
            object.__setattr__(self, "rescue_dir", repo_path / RESCUE_SUBDIR)
