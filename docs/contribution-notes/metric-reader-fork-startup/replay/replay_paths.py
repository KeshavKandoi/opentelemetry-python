# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0
"""Resolve the two SDKs explicitly. Keep dependencies identical across variants."""

import os
import shutil
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
OTELCOL_BIN = shutil.which("otelcol-contrib")
OTELCOL_TMPL = SCRIPTS_DIR / "config_template.yaml"
E2E_GUNICORN = shutil.which("gunicorn")
if not OTELCOL_BIN or not E2E_GUNICORN:
    raise SystemExit("Add otelcol-contrib and gunicorn to PATH")


def build_pythonpath(variant: str) -> str:
    checkout = Path(os.environ["BASE"] if variant == "baseline" else os.environ["PATCH"])
    sdk_src = checkout.resolve() / "opentelemetry-sdk" / "src"
    if not (sdk_src / "opentelemetry" / "sdk" / "metrics").is_dir():
        raise SystemExit(f"Missing SDK for {variant}")
    return os.pathsep.join((str(SCRIPTS_DIR), str(sdk_src)))
