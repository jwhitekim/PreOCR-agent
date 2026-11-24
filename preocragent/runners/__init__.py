"""Per-photo agent runners (design 9: 실행 구조).

One photo = one agent task. `run_photo` (in `run.py`) prepares an isolated
task directory, runs the framework inside `bwrap`, collects the submitted
preprocessing result and grades it with the shared OCR engine.
"""

from .run import cell_config_hash, regrade_photo, resume_action, run_photo  # noqa: F401
from .task import CONDITIONS  # noqa: F401
