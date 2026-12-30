"""installers/release.sh with a fake `gh` over a folder: nothing reaches GitHub."""

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "installers" / "release.sh"
FILES = ["ScrollBuilder-Setup.exe", "Scroll-Builder-mac.dmg", "Scroll-Builder-mac.zip"]

FAKE_GH = """
import json, os, shutil, sys
from pathlib import Path

root = Path(os.environ["FAKE_RELEASES"])
state = json.loads((root / "state.json").read_text())
_, action, *args = sys.argv[1:]
opt = lambda name: args[args.index(name) + 1]
if action == "list":
    for tag, draft in state.items():
        print(f"{tag}\\t{str(draft).lower()}")
    sys.exit()
tag = args[0]
if action == "view":
    print("\\n".join(sorted(p.name for p in (root / tag).iterdir())))
elif action == "download":
    shutil.copy(root / tag / opt("-p"), Path(opt("-D")) / opt("-p"))
elif action == "create":
    (root / tag).mkdir()
    state = {tag: True, **state}
elif action == "upload":
    if os.environ.get("FAKE_UPLOAD_FAILS"):
        sys.exit(1)
    for path in args[1:-1]:
        shutil.copy(path, root / tag)
elif action == "edit":
    state[tag] = False
(root / "state.json").write_text(json.dumps(state))
"""


def releases(tmp_path, previous=FILES):
    root = tmp_path / "releases"
    (root / "v1.0.0").mkdir(parents=True)
    for name in previous:
        (root / "v1.0.0" / name).write_text(f"old {name}")
    (root / "state.json").write_text(json.dumps({"v1.0.0": False}))
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text(f"#!{sys.executable}\n{FAKE_GH}")
    gh.chmod(0o755)
    return root


def run(tmp_path, *args, **env):
    env = {
        **os.environ,
        "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "FAKE_RELEASES": str(tmp_path / "releases"),
        **env,
    }
    return subprocess.run(
        ["sh", str(SCRIPT), *args], env=env, cwd=tmp_path, capture_output=True, text=True
    )


def draft(root, tag):
    return json.loads((root / "state.json").read_text()).get(tag)


def test_a_new_version_is_published_with_the_installers(tmp_path):
    """Si la versión nueva sale sin .exe o .dmg, los botones de la web dan error."""
    root = releases(tmp_path)

    done = run(tmp_path, "v1.1.0")

    assert done.returncode == 0, done.stderr
    assert draft(root, "v1.1.0") is False
    assert [(root / "v1.1.0" / f).read_text() for f in FILES] == [f"old {f}" for f in FILES]


def test_a_failed_upload_leaves_the_previous_version_as_latest(tmp_path):
    """Si una subida falla a medias y la versión se publica igual, los botones dan error."""
    root = releases(tmp_path)

    done = run(tmp_path, "v1.1.0", FAKE_UPLOAD_FAILS="1")

    assert done.returncode != 0
    assert draft(root, "v1.1.0") is True


def test_nothing_is_published_without_installers_to_carry(tmp_path):
    """Si no hay de dónde sacar los instaladores, no puede salir una versión vacía."""
    root = releases(tmp_path, previous=FILES[:1])

    done = run(tmp_path, "v1.1.0")

    assert done.returncode != 0
    assert draft(root, "v1.1.0") is None
