import os
import subprocess
import sys
from pathlib import Path


def test_the_model_does_not_report_to_anybody(tmp_path: Path) -> None:
    # With reporting on, ONNX Runtime keeps an identifier in the home folder.
    environment = {k: v for k, v in os.environ.items() if k != "ORT_DISABLE_TELEMETRY" and not k.startswith("XDG_")}
    code = "from pathlib import Path; from assistant.embedding import Embedder; Embedder(Path('model')).embed(['a'])"
    subprocess.run([sys.executable, "-c", code], env=environment | {"HOME": str(tmp_path)}, check=True)
    assert list(tmp_path.rglob("*")) == []
