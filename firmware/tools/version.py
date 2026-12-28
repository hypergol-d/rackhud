# SPDX-License-Identifier: MIT
from pathlib import Path
import re

Import("env")  # noqa: F821 (PlatformIO/SCons)
version = (Path(env.subst("$PROJECT_DIR")).parent / "VERSION").read_text().strip()
if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
    raise ValueError("VERSION must contain a major.minor.patch release")
env.Append(CPPDEFINES=[("RACKHUD_VERSION", r'\"' + version + r'\"')])
