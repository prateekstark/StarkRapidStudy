"""The Ubuntu package, and the rule that only one server uses the data."""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from app import server

ROOT = Path(__file__).resolve().parent.parent


def test_only_one_server_uses_the_data(tmp_path):
    first = server.claim(tmp_path)
    first.write("8460")
    first.flush()
    assert server.claim(tmp_path) is None
    assert (tmp_path / "server.lock").read_text() == "8460"  # the refused start leaves the address readable
    first.close()
    again = server.claim(tmp_path)
    assert again and (tmp_path / "server.lock").read_text() == ""


@pytest.mark.skipif(not shutil.which("dpkg-deb"), reason="needs dpkg")
def test_package_holds_the_app_and_nothing_private(tmp_path):
    copy = tmp_path / "src"
    copy.mkdir()
    for name in ("app", "web", "desktop"):
        shutil.copytree(ROOT / name, copy / name)
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copy(ROOT / name, copy)
    (copy / "data").mkdir()
    (copy / "data/private.pdf").write_text("mine")
    subprocess.run([copy / "desktop/build-deb.sh"], check=True, capture_output=True)
    [deb] = (copy / "dist").glob("*.deb")
    subprocess.run(["dpkg-deb", "-x", deb, tmp_path / "out"], check=True)
    files = {str(p.relative_to(tmp_path / "out")) for p in (tmp_path / "out").rglob("*") if p.is_file()}
    assert {"usr/bin/starkrapidstudy", "usr/share/starkrapidstudy/app/server.py", "usr/share/starkrapidstudy/web/index.html",
            "usr/share/starkrapidstudy/app/prompts/teacher.md", "usr/lib/systemd/system/starkrapidstudy-lock@.service",
            "usr/share/applications/com.stark.StarkRapidStudy.desktop"} <= files
    assert not [f for f in files if f.endswith((".pdf", ".pyc", ".db", ".env"))]


GTK = subprocess.run(["/usr/bin/python3", "-c", "import gi; gi.require_version('WebKit2', '4.1')"], capture_output=True).returncode == 0


@pytest.mark.skipif(not GTK, reason="needs GTK and WebKit")
@pytest.mark.parametrize("request_, minutes", [(None, None), ({"end": "soon"}, None), ({"end": 10**12}, 180), ({"end": 1500}, 25)])
def test_a_locked_session_always_ends(tmp_path, request_, minutes):
    state = tmp_path / "starkrapidstudy"
    state.mkdir()
    if request_:
        if request_["end"] == 1500:
            request_ = {"end": time.time() + 1500}
        (state / "lock.json").write_text(json.dumps(request_))
    code = ("import importlib.machinery as m, importlib.util as u, sys, time; l = m.SourceFileLoader('d', sys.argv[1]);"
            "d = u.module_from_spec(u.spec_from_loader('d', l)); l.exec_module(d); print(d.requested_end() - time.time())")
    out = subprocess.run(["/usr/bin/python3", "-B", "-c", code, ROOT / "desktop/starkrapidstudy.py"], check=True, capture_output=True, text=True,
                         env={**os.environ, "PYTHONPATH": "", "XDG_STATE_HOME": str(tmp_path)})
    left = float(out.stdout)
    assert left < 0 if minutes is None else abs(left - minutes * 60) < 30
