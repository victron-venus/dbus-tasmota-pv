"""Validate the published installer layout without contacting a Venus OS device."""

import ast
import hashlib
import json
import os
import runpy
import shutil

# Reviewed test harness: fixed commands and isolated fixture paths; no shell interpolation.
import subprocess  # nosec B404
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import version_plan


def stamped_tree(root, destination):
    """Copy the release inputs and stamp the tagged identity over the placeholders."""
    copy = Path(destination) / "tree"
    shutil.copytree(
        root,
        copy,
        ignore=shutil.ignore_patterns(".git", ".venv*", "__pycache__", "*.pyc", "release-dist"),
    )
    policy = json.loads((copy / ".release-policy.json").read_text())
    authored = (copy / policy["version_state"]["file"]).read_text().strip()
    version_plan.sync_versions(
        copy, policy, version_plan.create_plan(authored, "stable", None, "0" * 40, policy)
    )
    return copy


def test_release_archive_contains_working_service_contract(tmp_path: Path) -> None:
    """Build and unpack the actual release archive, including its launcher."""
    root = stamped_tree(Path(__file__).resolve().parents[1], tmp_path)
    tag = (root / "version").read_text().strip()
    # Reviewed test harness: fixed commands and isolated fixture paths; no shell interpolation.
    subprocess.run(["bash", str(root / "scripts/build-package.sh"), tag, str(tmp_path)], check=True)  # nosec B603, B607
    archive = tmp_path / f"dbus-tasmota-pv-{tag}.tar.gz"
    digest, filename = (tmp_path / "SHA256SUMS").read_text().split()
    assert filename == archive.name
    assert digest == hashlib.sha256(archive.read_bytes()).hexdigest()
    with tarfile.open(archive) as package:
        package.extractall(tmp_path / "unpacked", filter="data")
    installed = tmp_path / "unpacked/dbus-tasmota-pv"
    for name in (
        "setup",
        "version",
        "gitHubInfo",
        "install.sh",
        "README.md",
        "LICENSE",
        "tasmota_settings.py",
    ):
        assert (installed / name).is_file()
    assert (installed / "version").read_text().strip() == tag
    module = ast.parse((installed / "dbus-tasmota-pv.py").read_text())
    versions = [
        node.value.value
        for node in module.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "VERSION" for target in node.targets)
    ]
    assert versions == [tag.removeprefix("v")]
    run = installed / "services/dbus-tasmota-pv/run"
    assert os.access(run, os.X_OK)
    assert "exec python3 dbus-tasmota-pv.py\n" in run.read_text()
    assert (installed / "services/dbus-tasmota-pv/log/run").is_file()
    # Reviewed test harness: fixed commands and isolated fixture paths; no shell interpolation.
    subprocess.run(["bash", "-n", str(installed / "setup")], check=True)  # nosec B603, B607
    # Reviewed test harness: fixed commands and isolated fixture paths; no shell interpolation.
    subprocess.run(["sh", "-n", str(run)], check=True)  # nosec B603, B607
    # Reviewed test harness: fixed commands and isolated fixture paths; no shell interpolation.
    result = subprocess.run(  # nosec B603
        [sys.executable, str(installed / "dbus-tasmota-pv.py"), "--help"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert "--mqtt-host" in result.stdout
    assert "--config" not in result.stdout


def test_hosted_release_archive_includes_settings_module(tmp_path: Path) -> None:
    """Exercise the declared-input packager used by the hosted beta workflow."""
    root = Path(__file__).resolve().parents[1]
    packager = runpy.run_path(str(root / "scripts/package_release.py"))
    config = json.loads((root / ".release-package.json").read_text())
    _, selected = packager["package_inputs"](root, config)
    assert "tasmota_settings.py" in selected
    archive = tmp_path / "hosted.tar.gz"
    packager["write_archive"](root, config["name"], selected, archive)
    with tarfile.open(archive) as package:
        package.extractall(tmp_path / "hosted", filter="data")
    installed = tmp_path / "hosted/dbus-tasmota-pv"
    assert (installed / "tasmota_settings.py").read_bytes() == (
        root / "tasmota_settings.py"
    ).read_bytes()
    # Reviewed test harness: fixed commands and isolated fixture paths; no shell interpolation.
    result = subprocess.run(  # nosec B603
        [sys.executable, str(installed / "dbus-tasmota-pv.py"), "--help"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "--mqtt-host" in result.stdout
