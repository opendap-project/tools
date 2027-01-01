"""odw image (pytest, in the root run's testpaths): output names from the profiles' mkosi.conf, the inputs table,
the mkosi options, and the idle watcher's timing and lock; no VM, no Lima, no network."""
import os
import time

import pytest

from odw import clikit
from odw.image import build, cli, profiles, vm


@pytest.fixture
def bb(tmp_path, monkeypatch):
    root = tmp_path / "bb"
    for p, conf in {"disk": "Output=blackbird-os-disk\nFormat=disk\n",
                    "sysroot": "Output=blackbird-os-sysroot\nFormat=tar\n",
                    "oci": "Output=blackbird-os-oci\nFormat=oci\n"}.items():
        d = root / "os/image/mkosi.profiles" / p
        d.mkdir(parents=True)
        (d / "mkosi.conf").write_text(f"[Output]\n{conf}")
    (root / "emulator/export/bsp").mkdir(parents=True)
    (root / "emulator/export/bsp/mkosi.conf").write_text("[Content]\n")
    (root / "ui/export/fonts").mkdir(parents=True)
    (root / "ui/export/fonts/A.otf").write_bytes(b"OTTO....")
    (root / "os/image/profiles.toml").write_text(
        'schema = "opendap.image-profiles/v1"\n[profile.disk]\nbsp = "emulator/export/bsp"\ndev_key = true\n'
        'fonts = "ui/export/fonts"\n[profile.oci]\nfonts = "ui/export/fonts"\n[profile.sysroot]\n')
    monkeypatch.setenv("ODAP_BLACKBIRD_DIR", str(root))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("ODAP_BUILD_VM", "test-vm")
    return root


def test_the_output_is_named_from_the_profile_s_mkosi_conf(bb):
    out = bb / "os/image/mkosi.output"
    assert profiles.output("disk") == out / "blackbird-os-disk.raw"
    assert profiles.output("sysroot") == out / "blackbird-os-sysroot.tar.zst"
    assert profiles.output("oci") == out / "blackbird-os-oci"


def test_compress_output_off_and_a_drop_in_are_read(bb):
    d = bb / "os/image/mkosi.profiles/sysroot"
    (d / "mkosi.conf.d").mkdir()
    (d / "mkosi.conf.d/10-plain.conf").write_text("[Output]\nCompressOutput=no\nOutput=plain\n")
    assert profiles.output("sysroot").name == "plain.tar"


@pytest.mark.parametrize("name", ["nope", "../qemu", ".hidden", ""])
def test_an_unknown_or_unsafe_profile_is_refused(bb, name):
    with pytest.raises(clikit.CliError) as e:
        profiles.output(name)
    assert e.value.code == "image.no_profile" and e.value.status == 2


def test_the_renamed_qemu_profile_points_at_disk(bb):
    # os ADR 0014: profiles are output formats; qemu became disk. No alias: a pointed error with the fix.
    (bb / "os/image/mkosi.profiles/qemu").mkdir()
    for call in (lambda: profiles.output("qemu"), lambda: build.mkosi_args("qemu", dry_run=True)):
        with pytest.raises(clikit.CliError) as e:
            call()
        assert e.value.code == "image.profile_renamed" and e.value.status == 2
        assert "odw image build disk" in e.value.fix


def test_the_default_profile_is_disk(bb, capsys):
    assert cli.main(["path", "--json"]) == 0
    assert '"profile": "disk"' in capsys.readouterr().out


def test_a_profile_without_output_or_with_an_unknown_format_is_refused(bb):
    (bb / "os/image/mkosi.profiles/oci/mkosi.conf").write_text("[Output]\nFormat=floppy\nOutput=x\n")
    with pytest.raises(clikit.CliError) as e:
        profiles.output("oci")
    assert e.value.code == "image.profile_invalid"


def test_the_inputs_come_from_the_table_not_from_a_case_per_profile(bb):
    # The table is blackbird's (os/image/profiles.toml, HL-142): the same one opendap image build reads.
    assert profiles.table() == bb / "os/image/profiles.toml"
    assert profiles.inputs("disk") == {"bsp": "emulator/export/bsp", "dev_key": True, "fonts": "ui/export/fonts"}
    assert profiles.inputs("sysroot") == {"bsp": None, "dev_key": False, "fonts": None}


def test_a_profile_missing_from_the_table_is_refused_not_built_without_inputs(bb, capsys):
    # A profile folder without its row in blackbird's table: building it would silently drop the BSP and the
    # development key (an image that boots and refuses SSH). Refuse it, naming the profile and the table.
    (bb / "os/image/mkosi.profiles/newformat").mkdir()
    (bb / "os/image/mkosi.profiles/newformat/mkosi.conf").write_text("[Output]\nOutput=x\nFormat=disk\n")
    for call in (lambda: profiles.inputs("newformat"), lambda: build.mkosi_args("newformat", dry_run=True)):
        with pytest.raises(clikit.CliError) as e:
            call()
        assert e.value.code == "image.profile_unknown" and e.value.status == 2
        assert "newformat" in e.value.message and "profiles.toml" in e.value.fix
    assert cli.main(["build", "newformat", "--dry-run", "--json"]) == 2
    assert "image.profile_unknown" in capsys.readouterr().out


def test_a_blackbird_without_the_table_is_refused_with_the_update(bb):
    # A blackbird checkout from before HL-142 has no os/image/profiles.toml: refuse, never build without inputs.
    (bb / "os/image/profiles.toml").unlink()
    with pytest.raises(clikit.CliError) as e:
        profiles.inputs("disk")
    assert e.value.code == "image.profiles_missing" and e.value.status == 2
    assert "pull" in e.value.fix


def test_the_renamed_qemu_profile_is_still_renamed_in_the_inputs(bb):
    with pytest.raises(clikit.CliError) as e:
        profiles.inputs("qemu")
    assert e.value.code == "image.profile_renamed" and e.value.status == 2


def test_mkosi_args_pass_the_bsp_and_fonts_and_bsp_replaces_it(bb, tmp_path, monkeypatch):
    monkeypatch.setattr(build, "dev_key_tree", lambda: tmp_path / "tree")
    args = build.mkosi_args("disk", dry_run=True)
    assert args == [f"--extra-tree={tmp_path / 'tree'}", f"--include={(bb / 'emulator/export/bsp').resolve()}",
                    f"--extra-tree={bb / 'ui/export/fonts'}:/usr/share/fonts/blackbird"]
    other = tmp_path / "board-bsp"
    other.mkdir()
    (other / "mkosi.conf").write_text("[Content]\n")
    with_other = build.mkosi_args("disk", bsp=str(other), dry_run=True)
    assert f"--include={other.resolve()}" in with_other
    assert not any(str(tmp_path / "tree") in a for a in with_other)   # another board's image gets no dev key
    with_own = build.mkosi_args("disk", bsp=str(bb / "emulator/export/bsp"), dry_run=True)
    assert with_own[0] == f"--extra-tree={tmp_path / 'tree'}"
    assert build.mkosi_args("sysroot", dry_run=True) == []


def test_the_dev_key_tree_is_read_by_the_layout_opendap_keeps(tmp_path, monkeypatch):
    """odw image only reads `opendap dev-key`'s documented layout; a missing tree names the command that makes it."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    with pytest.raises(clikit.CliError) as e:
        build.dev_key_tree()
    assert e.value.code == "dev_key.missing" and "opendap dev-key create" in str(e.value.fix)
    tree = tmp_path / "opendap" / "dev-ssh" / "tree"
    (tree / "root" / ".ssh").mkdir(parents=True)
    (tree / "root" / ".ssh" / "authorized_keys").write_text("ssh-ed25519 AAAA opendap development\n")
    assert build.dev_key_tree() == tree


def test_a_bsp_without_mkosi_conf_is_refused(bb, tmp_path, monkeypatch):
    monkeypatch.setattr(build, "dev_key_tree", lambda: tmp_path / "tree")
    with pytest.raises(clikit.CliError) as e:
        build.mkosi_args("disk", bsp=str(tmp_path), dry_run=True)
    assert e.value.code == "image.bsp_invalid"


def test_a_git_lfs_pointer_is_not_a_font(bb, tmp_path, monkeypatch):
    monkeypatch.setattr(build, "dev_key_tree", lambda: tmp_path / "tree")
    (bb / "ui/export/fonts/B.otf").write_text("version https://git-lfs.github.com/spec/v1\n")
    with pytest.raises(clikit.CliError) as e:
        build.mkosi_args("oci", dry_run=True)
    assert e.value.code == "fonts.not_fonts"


def test_a_dry_run_build_changes_nothing(bb, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(build, "dev_key_tree", lambda: tmp_path / "tree")
    out = build.build("sysroot", dry_run=True)
    assert out == profiles.output("sysroot")
    assert "would build sysroot" in capsys.readouterr().err
    assert not (tmp_path / "cache").exists() and not out.parent.exists()


def test_path_json(bb, capsys):
    assert cli.main(["path", "disk", "--json"]) == 0
    doc = capsys.readouterr().out
    assert '"schema": "opendap.image-output/v1"' in doc and '"building": false' in doc


def test_an_unknown_vm_command_is_a_usage_error(bb, capsys):
    assert cli.main(["vm", "reboot", "--json"]) == 2
    assert "opendap.error/v1" in capsys.readouterr().out


def test_idle_remaining_follows_the_stamp_and_waits_a_period_while_in_use(bb, monkeypatch):
    monkeypatch.setenv("ODAP_BUILD_VM_IDLE", "10")
    monkeypatch.setattr(vm, "_shell_open", lambda: False)
    assert vm.remaining() == 0                       # no stamp: idle
    vm.used()
    past = time.time() - 240
    os.utime(vm.stamp(), (past, past))
    assert 355 <= vm.remaining() <= 360              # 4 of 10 minutes gone
    out = profiles.output("disk")
    out.parent.mkdir(parents=True)
    out.with_name(out.name + ".building").touch()
    assert vm.remaining() == 600                     # a build: one more period
    monkeypatch.setenv("ODAP_BUILD_VM_IDLE", "nope")
    with pytest.raises(clikit.CliError):
        vm.idle_minutes()


def test_the_watcher_sleeps_until_the_stamp_expires_then_stops_the_vm(bb, monkeypatch):
    monkeypatch.setenv("ODAP_BUILD_VM_IDLE", "1")
    monkeypatch.setattr(vm, "_shell_open", lambda: False)
    states, calls, sleeps = ["Running", "Running"], [], []
    monkeypatch.setattr(vm, "status", lambda: states.pop(0) if states else "Stopped")
    monkeypatch.setattr(vm, "_lima", lambda *a, **k: calls.append(a))
    vm.used()
    past = time.time() - 30
    os.utime(vm.stamp(), (past, past))

    def sleep(s):
        sleeps.append(s)
        os.utime(vm.stamp(), (past - 60, past - 60))   # time passes: the stamp is now old

    assert vm.idle_stop(sleep) == 0
    assert len(sleeps) == 1 and 29 <= sleeps[0] <= 32  # one wake, at the expiry, not a fixed poll
    assert calls == [("stop", "test-vm")]
    assert not (profiles.cache_dir() / "test-vm.idle-watch").exists()


def test_one_watcher_per_vm_and_a_dead_one_s_lock_is_taken_over(bb, monkeypatch):
    monkeypatch.setenv("ODAP_BUILD_VM_IDLE", "1")
    lock = profiles.cache_dir() / "test-vm.idle-watch"
    lock.mkdir(parents=True)
    (lock / "pid").write_text(str(os.getpid()))        # alive: a second watcher leaves
    monkeypatch.setattr(vm, "status", lambda: pytest.fail("a second watcher must not run"))
    assert vm.idle_stop() == 0 and lock.exists()
    (lock / "pid").write_text("999999")                # dead: taken over
    monkeypatch.setattr(vm, "status", lambda: "Stopped")
    assert vm.idle_stop() == 0 and not lock.exists()
