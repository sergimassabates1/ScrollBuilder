"""installers/release.sh with a fake `gh` over a folder: nothing reaches GitHub."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "installers" / "release.sh"
FILES = ["ScrollBuilder-Setup.exe", "Scroll-Builder-mac.dmg", "Scroll-Builder-mac.zip"]
DEB = "Scroll-Builder-linux.deb"
REPO = SCRIPT.parent.parent
TAG_INSTALLER = "echo the installer of v1.1.0\n"

pytestmark = pytest.mark.skipif(not shutil.which("dpkg-deb"), reason="release.sh needs dpkg-deb")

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
        if Path(path).name != os.environ.get("FAKE_UPLOAD_LOSES"):
            shutil.copy(path, root / tag)
elif action == "edit":
    state[tag] = False
(root / "state.json").write_text(json.dumps(state))
"""


def git(repo, *args):
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "-C", str(repo), *who, *args], check=True)


def source(tmp_path):
    """A repo with release.sh and what the .deb takes, tagged v1.1.0 and then changed."""
    repo = tmp_path / "repo"
    names = ["installers/release.sh", "deb/build.sh", "deb/launch", "deb/scrollbuilder.desktop"]
    names += [f"src/bandeja/web/{n}" for n in ("icon.svg", "icon-192.png", "icon-512.png")]
    for name in [*names, "LICENSE"]:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / name, repo / name)
    (repo / "pyproject.toml").write_text('version = "1.1.0"\n')
    (repo / "install.sh").write_text(TAG_INSTALLER)
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "v1.1.0")
    git(repo, "tag", "v1.1.0")
    (repo / "install.sh").write_text("echo not released yet\n")
    git(repo, "commit", "-qam", "after the tag")


def releases(tmp_path, previous=FILES):
    source(tmp_path)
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
        ["sh", str(tmp_path / "repo" / "installers" / "release.sh"), *args],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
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


def test_the_deb_and_installer_are_those_of_the_tag(tmp_path):
    """Si la versión sale sin el .deb, o con el de otro commit, Ubuntu instala lo que no es."""
    root = releases(tmp_path)

    done = run(tmp_path, "v1.1.0")

    assert done.returncode == 0, done.stderr
    assert draft(root, "v1.1.0") is False
    out = root / "v1.1.0"
    sums = dict(line.split()[::-1] for line in (out / "SHA256SUMS").read_text().splitlines())
    assert sorted(sums) == sorted([*FILES, DEB, "install.sh"])
    for name, digest in sums.items():
        assert hashlib.sha256((out / name).read_bytes()).hexdigest() == digest, name
    assert (out / "install.sh").read_text() == TAG_INSTALLER
    subprocess.run(["dpkg-deb", "-x", out / DEB, tmp_path / "unpacked"], check=True)
    packed = tmp_path / "unpacked" / "usr/share/scrollbuilder/install.sh"
    assert packed.read_text() == TAG_INSTALLER
    # Whoever builds it from the tag gets the same bytes: the docs promise it.
    git(tmp_path / "repo", "checkout", "-q", "v1.1.0")
    env = {k: v for k, v in os.environ.items() if k != "SOURCE_DATE_EPOCH"}
    build = ["sh", tmp_path / "repo" / "deb" / "build.sh", tmp_path / "again"]
    subprocess.run(build, env=env, check=True, capture_output=True)
    assert (tmp_path / "again" / "scrollbuilder_1.1.0_all.deb").read_bytes() == (
        out / DEB
    ).read_bytes()


def test_a_version_missing_the_deb_stays_a_draft(tmp_path):
    """Si el .deb no llega a subir y se publica igual, el enlace de Ubuntu da error."""
    root = releases(tmp_path)

    done = run(tmp_path, "v1.1.0", FAKE_UPLOAD_LOSES=DEB)

    assert done.returncode != 0
    assert draft(root, "v1.1.0") is True

    done = run(tmp_path, "v1.1.0")  # running it again repairs the draft

    assert done.returncode == 0, done.stderr
    assert draft(root, "v1.1.0") is False
    assert (root / "v1.1.0" / DEB).stat().st_size > 0
