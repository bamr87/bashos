"""The bashOS OS layer (os/) — offline tests. Every script runs against a fake root
(BASHOS_OS_ROOT) and a throwaway $HOME, so nothing reaches the real machine: no sudo, no apt,
no systemctl, no network. The image itself is built and booted by os/image/test/boot-smoke.sh
(the `os image` workflow), not here.

Stdlib + pytest only. The layer targets Debian's bash 5; any bash >= 4.4 on PATH runs it.
"""

from __future__ import annotations

import configparser
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

OS = Path(__file__).resolve().parents[1]
REPO = OS.parent

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="shell environment")


def _bash_ok() -> bool:
    out = subprocess.run(["bash", "-c", "echo ${BASH_VERSINFO[0]}${BASH_VERSINFO[1]}"],
                         capture_output=True, text=True, check=False).stdout.strip()
    return out.isdigit() and int(out) >= 44


needs_bash = pytest.mark.skipif(not _bash_ok(), reason="the OS layer needs bash >= 4.4")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "root"
    (r / "etc").mkdir(parents=True)
    (r / "etc" / "os-release").write_text(
        'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nID=debian\nVERSION_ID="13"\nVERSION_CODENAME=trixie\n'
    )
    return r


@pytest.fixture
def home(tmp_path: Path) -> Path:
    h = tmp_path / "home"
    h.mkdir()
    return h


@pytest.fixture
def env(root: Path, home: Path, tmp_path: Path) -> dict[str, str]:
    e = {k: v for k, v in os.environ.items() if not k.startswith(("BASHOS_", "CLAUDE_", "SUDO_"))}
    e.update(
        HOME=str(home),
        BASHOS_OS_ROOT=str(root),
        BASHOS_USER="amr",
        SHELL="/bin/zsh",
        NO_COLOR="1",
        # The hub checkout the harness phase looks for (never cloned in a fake root).
        BASHOS_HUB_DIR=str(tmp_path / "hub"),
        # The hub's own fleet unless a test names an instance (os.conf ships bash-365's).
        BASHOS_INSTANCE_REPO="",
    )
    return e


def run(*args: str, env: dict[str, str], check: bool = True) -> subprocess.CompletedProcess:
    p = subprocess.run(["bash", *args], env=env, capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, check=False)
    if check:
        assert p.returncode == 0, p.stdout + p.stderr
    return p


def install(env: dict[str, str], *flags: str, check: bool = True) -> subprocess.CompletedProcess:
    return run(str(OS / "install.sh"), *flags, env=env, check=check)


def tree(path: Path) -> dict[str, bytes]:
    return {str(p.relative_to(path)): p.read_bytes() for p in sorted(path.rglob("*")) if p.is_file()}


# ---------------------------------------------------------------- the install


@needs_bash
def test_dry_run_changes_nothing(env, root, home):
    before_root, before_home = tree(root), tree(home)
    p = install(env, "--dry-run")
    assert "dry run: nothing was changed" in p.stdout
    for phase in ("preflight", "packages", "runtime", "system", "console", "harness", "finish"):
        assert f"== {phase} ==" in p.stdout
    assert tree(root) == before_root and tree(home) == before_home


@needs_bash
def test_install_lays_down_the_machine(env, root, home):
    p = install(env)
    # The layer, root-owned on a real machine, readable by everyone, commands on /usr/local/bin.
    assert (root / "opt/bashos/os/os.sh").is_file()
    assert stat.S_IMODE((root / "opt/bashos").stat().st_mode) == 0o755
    assert not (root / "opt/bashos/.venv").exists()  # pip is skipped in a fake root
    links = {
        "usr/local/bin/bashos": "/opt/bashos/bin/bashos",
        "usr/local/bin/os-health": "/opt/bashos/bin/os-health",
        "usr/local/bin/bashos-os": "/opt/bashos/os/os.sh",
        "usr/local/bin/bashos-console": "/opt/bashos/os/bin/bashos-console",
        "usr/local/bin/bashos-harness": "/opt/bashos/os/bin/bashos-harness",
        "usr/local/sbin/bashos-provision": "/opt/bashos/os/bin/bashos-provision",
    }
    for link, target in links.items():
        assert os.readlink(root / link) == target, link
        assert (root / target.lstrip("/")).is_file(), target
    # The machine's settings, the units, never-sleep, tty1 autologin and linger.
    assert (root / "etc/bashos/os.conf").read_text() == (OS / "config/os.conf").read_text()
    assert "commit=" in (root / "etc/bashos/build-info").read_text()
    for unit in ("system/bashos-provision.service", "user/bashos-harness.service",
                 "user/bashos-heal.service", "user/bashos-heal.timer"):
        assert (root / "usr/local/lib/systemd" / unit).is_file(), unit
    assert "IdleAction=ignore" in (root / "etc/systemd/logind.conf.d/bashos-no-sleep.conf").read_text()
    autologin = (root / "etc/systemd/system/getty@tty1.service.d/bashos-autologin.conf").read_text()
    assert "--autologin amr --noclear" in autologin
    assert (root / "var/lib/systemd/linger/amr").exists()
    # The user's side: managed blocks, the secrets file, the migration baseline.
    assert "exec /usr/local/bin/bashos-console" in (home / ".zprofile").read_text()
    assert "bashos-console --attach" in (home / ".zshrc").read_text()
    assert (home / ".tmux.conf").read_text().splitlines()[1] == \
        "source-file -q /opt/bashos/os/config/tmux.conf"
    harness_env = home / ".config/bashos/harness.env"
    assert stat.S_IMODE(harness_env.stat().st_mode) == 0o600
    assert (home / ".local/state/bashos/migrations").is_dir()
    assert "bashOS is installed." in p.stdout


@needs_bash
def test_install_is_idempotent(env, root, home):
    install(env)
    first_root, first_home = tree(root), tree(home)
    p = install(env)
    assert tree(root) == first_root and tree(home) == first_home
    assert "unchanged" in p.stdout
    for f in (".zprofile", ".zshrc", ".tmux.conf"):
        assert (home / f).read_text().count(">>> bashos os managed") == 1, f


@needs_bash
def test_user_lines_are_kept_and_tmux_defaults_come_first(env, home):
    (home / ".tmux.conf").write_text("set -g prefix C-a\n")
    (home / ".zprofile").write_text("export EDITOR=nvim\n")
    install(env, "--user-only")
    tmux = (home / ".tmux.conf").read_text().splitlines()
    assert tmux[0].startswith("# >>> bashos os managed") and tmux[-1] == "set -g prefix C-a"
    assert (home / ".zprofile").read_text().startswith("export EDITOR=nvim\n")


@needs_bash
def test_machine_settings_survive_a_reinstall(env, root):
    install(env)
    conf = root / "etc/bashos/os.conf"
    conf.write_text(conf.read_text() + "BASHOS_HARNESS=compose\n")
    p = install(env)
    assert conf.read_text().endswith("BASHOS_HARNESS=compose\n")
    assert "kept /etc/bashos/os.conf" in p.stdout


@needs_bash
def test_bash_users_get_profile_not_a_new_bash_profile(env, home):
    env["SHELL"] = "/bin/bash"
    (home / ".profile").write_text("# debian skeleton\n")
    install(env, "--user-only")
    assert "bashos-console" in (home / ".profile").read_text()
    assert not (home / ".bash_profile").exists()  # it would shadow ~/.profile
    assert "bashos-console --attach" in (home / ".bashrc").read_text()


@needs_bash
def test_forge_console_mirror_is_adopted_not_duplicated(env, root, home):
    """forge's 03-console-mirror.sh predates the layer: its hooks and getty drop-in stay."""
    (home / ".zprofile").write_text(
        '# console-mirror:tty1\nif [[ "$(tty)" == "/dev/tty1" && -z "${TMUX:-}" ]]; then\n'
        "  exec tmux new-session -A -s console\nfi\n"
    )
    (home / ".zshrc").write_text(
        '# console-mirror:ssh\nif [[ -n "${SSH_CONNECTION:-}" && -z "${TMUX:-}" ]]; then\n'
        "  exec tmux new-session -A -s console\nfi\n"
    )
    dropin = root / "etc/systemd/system/getty@tty1.service.d"
    dropin.mkdir(parents=True)
    (dropin / "autologin.conf").write_text(
        "[Service]\nExecStart=\nExecStart=-/sbin/agetty --autologin amr --noclear %I $TERM\n"
    )
    p = install(env)
    assert "bashos-console" not in (home / ".zprofile").read_text()
    assert "bashos-console" not in (home / ".zshrc").read_text()
    assert not (dropin / "bashos-autologin.conf").exists()
    assert "existing tty1 console mirror" in p.stdout
    assert "tty1 already logs amr in" in p.stdout


@needs_bash
def test_console_off_leaves_tty1_alone(env, root, home):
    (home / ".config/bashos").mkdir(parents=True)
    (home / ".config/bashos/os.conf").write_text("BASHOS_CONSOLE=off\n")
    install(env)
    assert not (root / "etc/systemd/system/getty@tty1.service.d/bashos-autologin.conf").exists()
    assert not (home / ".zprofile").exists() or "bashos-console" not in (home / ".zprofile").read_text()


@needs_bash
def test_the_user_phases_are_never_roots(env):
    env.pop("BASHOS_OS_ROOT")
    env["BASHOS_USER"] = "root"
    p = run(str(OS / "install.sh"), "--user-only", env=env, check=False)
    if os.geteuid() == 0:
        assert p.returncode == 1 and "never root's" in p.stderr
    else:
        assert p.returncode != 0 or "never root's" not in p.stderr


@needs_bash
def test_unknown_phase_is_refused(env):
    p = install(env, "--only", "nope", check=False)
    assert p.returncode == 1 and "unknown phase 'nope'" in p.stderr


@needs_bash
def test_uninstall_removes_what_install_added(env, root, home):
    (home / ".tmux.conf").write_text("set -g prefix C-a\n")
    install(env)
    run(str(OS / "os.sh"), "uninstall", env=env)
    assert (home / ".tmux.conf").read_text() == "set -g prefix C-a\n"
    assert ">>> bashos" not in (home / ".zprofile").read_text()
    assert not (root / "usr/local/bin/bashos").exists()
    assert not list((root / "usr/local/lib/systemd/user").glob("bashos-*"))
    assert not (root / "etc/systemd/system/getty@tty1.service.d/bashos-autologin.conf").exists()
    assert (root / "opt/bashos").is_dir() and (root / "etc/bashos/os.conf").is_file()  # kept without --purge
    run(str(OS / "os.sh"), "uninstall", "--purge", env=env)
    assert not (root / "opt/bashos").exists() and not (root / "etc/bashos").exists()


# ---------------------------------------------------------------- the Amrchy base (ADR 0005)

ARCH_RELEASE = 'NAME="Arch Linux"\nPRETTY_NAME="Arch Linux"\nID=arch\nBUILD_ID=rolling\n'


def _amrchy(root: Path, home: Path) -> None:
    """Make the fake root an installed Amrchy: Arch, the framework's runtime, its user config."""
    (root / "etc/os-release").write_text(ARCH_RELEASE)
    (root / "usr/share/omarchy").mkdir(parents=True)
    (root / "usr/share/omarchy/version").write_text("4.0.0\n")
    (home / ".config/hypr").mkdir(parents=True)
    (home / ".config/hypr/autostart.lua").write_text('-- Extra autostart processes.\no.launch_on_start("my-app")\n')


@needs_bash
@pytest.mark.parametrize(("release", "framework", "base"), [
    ('ID=debian\nVERSION_ID="13"\n', False, "debian"),
    ('ID=raspbian\nID_LIKE=debian\nVERSION_ID="13"\n', False, "debian"),
    (ARCH_RELEASE, False, "arch"),
    (ARCH_RELEASE, True, "amrchy"),
    ('ID=fedora\nVERSION_ID="45"\n', False, "other"),
])
def test_the_base_is_read_from_the_machine(env, root, release, framework, base):
    (root / "etc/os-release").write_text(release)
    if framework:
        (root / "usr/share/omarchy").mkdir(parents=True)
    p = run("-c", f'source "{OS}/lib.sh"; os_base', env=env)
    assert p.stdout == base


@needs_bash
def test_amrchy_is_a_supported_base(env, root, home):
    _amrchy(root, home)
    p = install(env, "--only", "preflight")
    assert "Amrchy on Arch (4.0.0)" in p.stdout


@needs_bash
def test_amrchy_takes_arch_package_names_and_no_kiosk(env, root, home):
    _amrchy(root, home)
    p = run("-c", f'source "{OS}/lib.sh"; source "{OS}/install/packages.sh"; os_package_lists; '
            'echo ---; os_packages --all $(os_package_lists)', env=env)
    lists, packages = p.stdout.split("---\n")
    assert lists.split() == ["base", "services"]  # no cage/foot kiosk on a desktop
    assert {"python", "procps-ng", "openssh", "nss-mdns", "docker"} <= set(packages.split())
    assert "python3-venv" not in packages and "cage" not in packages


@needs_bash
def test_amrchy_console_is_a_window_on_the_desktop(env, root, home):
    _amrchy(root, home)
    install(env)
    # The login screen keeps tty1: no getty autologin, no tty1 hook. ssh still joins the console.
    assert not (root / "etc/systemd/system/getty@tty1.service.d/bashos-autologin.conf").exists()
    assert not (home / ".zprofile").exists() or "bashos-console" not in (home / ".zprofile").read_text()
    assert "bashos-console --attach" in (home / ".zshrc").read_text()
    # Hyprland opens it at login, inside a Lua-comment managed block below the user's own lines.
    autostart = (home / ".config/hypr/autostart.lua").read_text().splitlines()
    assert autostart[:2] == ["-- Extra autostart processes.", 'o.launch_on_start("my-app")']
    assert autostart[3].startswith("-- >>> bashos os managed") and autostart[-1] == "-- <<< bashos os managed <<<"
    assert any("bashos-console --attach" in line and "launch_on_start" in line for line in autostart)
    # The launcher lists the console and the desktop.
    apps = home / ".local/share/applications"
    console = configparser.ConfigParser(interpolation=None)
    console.read(apps / "bashos-console.desktop")
    assert console["Desktop Entry"]["Exec"].endswith("/usr/local/bin/bashos-console --attach")
    assert (apps / "bashos.desktop").is_file()
    # A second run changes nothing.
    first = tree(home)
    install(env)
    assert tree(home) == first


@needs_bash
def test_uninstall_takes_the_console_off_the_desktop(env, root, home):
    _amrchy(root, home)
    install(env)
    run(str(OS / "os.sh"), "uninstall", env=env)
    assert (home / ".config/hypr/autostart.lua").read_text() == \
        '-- Extra autostart processes.\no.launch_on_start("my-app")\n'
    assert not list((home / ".local/share/applications").glob("bashos*.desktop"))


# ---------------------------------------------------------------- the monitor: rotation, VNC


def _shim(where: Path, name: str, body: str) -> None:
    f = where / name
    f.write_text("#!/bin/sh\n" + body)
    f.chmod(0o755)


def _kiosk_shims(tmp_path: Path) -> tuple[Path, Path]:
    shims, calls = tmp_path / "shims", tmp_path / "calls"
    shims.mkdir()
    # wlr-randr lists one output when asked nothing; every call with arguments is recorded.
    _shim(shims, "wlr-randr", f"""[ $# -eq 0 ] && printf 'HDMI-A-1 "Dell U2415"\\n  Enabled: yes\\nDP-1 "Other"\\n  Enabled: yes\\n' && exit 0
echo "wlr-randr $*" >>{calls}
""")
    _shim(shims, "wayvnc", f'echo "wayvnc $*" >>{calls}\n')
    _shim(shims, "foot", f'echo "foot $*" >>{calls}\n')
    return shims, calls


def _calls(calls: Path, wait_for: str = "") -> list[str]:
    for _ in range(50):  # wayvnc starts in the background
        lines = calls.read_text().splitlines() if calls.exists() else []
        if not wait_for or any(c.startswith(wait_for) for c in lines):
            return lines
        time.sleep(0.1)
    return lines


@needs_bash
def test_kiosk_turns_the_outputs_and_serves_vnc_on_loopback(env, home, tmp_path):
    shims, calls = _kiosk_shims(tmp_path)
    (home / ".config/bashos").mkdir(parents=True)
    (home / ".config/bashos/wayvnc.conf").write_text("enable_auth=true\n")
    e = dict(env, PATH=f"{shims}:{env['PATH']}", BASHOS_CONSOLE_ROTATE="left", BASHOS_CONSOLE_VNC="yes")
    run(str(OS / "bin/bashos-console"), "--kiosk", env=e)
    lines = _calls(calls, "wayvnc")
    # forge's portrait Dell: `left` is Wayland's 90 (270 turned it upside down). Every output
    # goes in one call, as one configuration.
    assert "wlr-randr --output HDMI-A-1 --transform 90 --output DP-1 --transform 90" in lines
    assert f"wayvnc -C {home}/.config/bashos/wayvnc.conf -L warning 127.0.0.1 5900" in lines
    assert any(c.startswith("foot --font=") and c.endswith("/usr/local/bin/bashos-console --attach") for c in lines)


@needs_bash
@pytest.mark.skipif(not Path("/proc/self/fd").is_dir(), reason="needs /proc")
def test_what_the_kiosk_starts_never_holds_cages_pipe(env, home, tmp_path):
    # cage ends only when the last holder of its client pipe exits: a tmux server or wayvnc
    # started inside the kiosk must not inherit it.
    shims, calls = _kiosk_shims(tmp_path)
    _shim(shims, "wayvnc", f'ls /proc/$$/fd >>{calls}.fds\n')
    (home / ".config/bashos").mkdir(parents=True)
    (home / ".config/bashos/wayvnc.conf").write_text("enable_auth=true\n")
    e = dict(env, PATH=f"{shims}:{env['PATH']}", BASHOS_CONSOLE_VNC="yes")
    script = f'exec 7>{tmp_path}/pipe; exec "{OS}/bin/bashos-console" --kiosk'
    run("-c", script, env=e)
    fds = Path(f"{calls}.fds")
    for _ in range(50):
        if fds.exists() and fds.read_text().strip():
            break
        time.sleep(0.1)
    assert "7" not in fds.read_text().split()


@needs_bash
def test_kiosk_defaults_turn_nothing_and_a_bad_rotation_is_logged(env, home, tmp_path):
    shims, calls = _kiosk_shims(tmp_path)
    e = dict(env, PATH=f"{shims}:{env['PATH']}")
    run(str(OS / "bin/bashos-console"), "--kiosk", env=e)
    run(str(OS / "bin/bashos-console"), "--kiosk", env=dict(e, BASHOS_CONSOLE_ROTATE="sideways"))
    lines = _calls(calls)
    assert [c.split()[0] for c in lines] == ["foot", "foot"]
    assert "BASHOS_CONSOLE_ROTATE=sideways" in (home / ".local/state/bashos/console.log").read_text()


@needs_bash
def test_the_vnc_account_is_private_generated_once_and_only_when_asked(env, home):
    conf = home / ".config/bashos/wayvnc.conf"
    install(env)
    assert not conf.exists()
    e = dict(env, BASHOS_CONSOLE_VNC="yes")
    out = install(e)
    text = conf.read_text()
    assert stat.S_IMODE(conf.stat().st_mode) == 0o600
    assert {"enable_auth=true", "relax_encryption=true", "username=amr"} <= set(text.splitlines())
    password = re.search(r"^password=([A-Za-z0-9]{20})$", text, re.M)
    assert password and password.group(1) not in out.stdout + out.stderr  # never printed
    install(e)
    assert conf.read_text() == text  # never rewritten


@needs_bash
def test_the_linux_console_rotation_follows_the_setting(env, root):
    rule = root / "etc/udev/rules.d/90-bashos-console-rotate.rules"
    install(dict(env, BASHOS_CONSOLE_ROTATE="left"))
    assert "echo 3 > /sys/class/graphics/fbcon/rotate_all" in rule.read_text()  # fbcon: CCW
    install(dict(env, BASHOS_CONSOLE_ROTATE="normal"))
    assert not rule.exists()


# ---------------------------------------------------------------- packages


def _packages(env: dict[str, str], *args: str) -> list[str]:
    script = f'source "{OS}/lib.sh"; source "{OS}/install/packages.sh"; os_packages "$@"'
    return run("-c", script, "_", *args, env=env).stdout.split()


@needs_bash
def test_package_guards_skip_what_is_already_provided(env, tmp_path):
    shims = tmp_path / "shims"
    shims.mkdir()
    (shims / "docker").write_text("#!/bin/sh\n")
    (shims / "docker").chmod(0o755)
    clean = dict(env, PATH=f"{shims}:{env['PATH']}")
    assert "docker.io" not in _packages(clean, "services")  # forge's docker-ce stays
    assert {"docker.io", "docker-compose"} <= set(_packages(clean, "--all", "services"))
    base = _packages(clean, "--all", "base")
    assert {"python3", "python3-venv", "tmux", "shellcheck", "nodejs", "openssh-server"} <= set(base)
    assert not any(p.startswith(("cmd:", "#")) for p in base)


@needs_bash
def test_package_guard_sees_a_node_outside_path(env, home):
    # forge: Node comes from fnm, which a non-interactive ssh shell never puts on PATH.
    fnm = home / ".local/share/fnm/aliases/default/bin"
    fnm.mkdir(parents=True)
    (fnm / "node").write_text("#!/bin/sh\n")
    (fnm / "node").chmod(0o755)
    assert "nodejs" not in _packages(env, "base")
    assert {"nodejs", "npm"} <= set(_packages(env, "--all", "base"))  # an image still gets them


def test_package_lists_are_plain_debian_names():
    for lst in (OS / "packages").glob("*.list"):
        for line in lst.read_text().splitlines():
            line = line.split("#", 1)[0].strip()
            for word in line.split():
                assert re.fullmatch(r"(cmd:)?[a-z0-9][a-z0-9.+-]*", word), f"{lst.name}: {word}"


# ---------------------------------------------------------------- migrations


@needs_bash
def test_migrations_run_once_in_order_and_stop_on_failure(env, home, tmp_path):
    mig = tmp_path / "migrations"
    mig.mkdir()
    log = tmp_path / "ran.log"
    (mig / "1800000000.sh").write_text(f"echo first >> {log}\n")
    (mig / "1800000001.sh").write_text(f"echo second >> {log}\n")
    e = dict(env, BASHOS_OS_MIGRATIONS=str(mig))
    assert run(str(OS / "os.sh"), "migrate", "--pending", env=e).stdout.split() == \
        ["1800000000.sh", "1800000001.sh"]
    run(str(OS / "os.sh"), "migrate", env=e)
    assert log.read_text().split() == ["first", "second"]
    assert run(str(OS / "os.sh"), "migrate", "--pending", env=e, check=False).returncode == 1
    run(str(OS / "os.sh"), "migrate", env=e)
    assert log.read_text().split() == ["first", "second"]  # nothing ran twice
    (mig / "1800000002.sh").write_text("exit 3\n")
    p = run(str(OS / "os.sh"), "migrate", env=e, check=False)
    assert p.returncode == 1 and "1800000002.sh failed" in p.stderr
    assert not (home / ".local/state/bashos/migrations/1800000002.sh").exists()


@needs_bash
def test_image_machines_migrate_to_online_with_any_nic(env, root):
    # forge: two NICs, one cable — network-online (and first-boot provisioning) waited 2 minutes.
    m = next(p for p in sorted((OS / "migrations").glob("*.sh")) if "wait-online" in p.read_text())
    e = dict(env, OS_SRC=str(REPO))
    dropin = root / "etc/systemd/system/systemd-networkd-wait-online.service.d/10-bashos-any.conf"
    run(str(m), env=e)
    assert not dropin.exists()  # an in-place install on Debian: not networkd, nothing to do
    net = root / "etc/systemd/network/80-bashos-wired.network"
    net.parent.mkdir(parents=True)
    net.write_text("[Match]\nName=en* eth*\n")
    run(str(m), env=e)
    run(str(m), env=e)  # idempotent
    assert "systemd-networkd-wait-online --any" in dropin.read_text()


@needs_bash
def test_a_fresh_install_marks_shipped_migrations_applied(env, home, tmp_path):
    mig = tmp_path / "migrations"
    mig.mkdir()
    (mig / "1800000000.sh").write_text("exit 1\n")  # would fail if it ever ran
    install(dict(env, BASHOS_OS_MIGRATIONS=str(mig)), "--user-only")
    assert (home / ".local/state/bashos/migrations/1800000000.sh").exists()


# ---------------------------------------------------------------- the harness


@pytest.fixture
def hub(env) -> Path:
    h = Path(env["BASHOS_HUB_DIR"])
    (h / "tools/console").mkdir(parents=True)
    (h / "compose").mkdir()
    (h / "compose/forge.yml").write_text("services: {}\n")
    return h


def harness(env: dict[str, str], conf: str = "", secret: str = "") -> subprocess.CompletedProcess:
    cfg = Path(env["HOME"]) / ".config/bashos"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "os.conf").write_text(conf)
    if secret:
        (cfg / "harness.env").write_text(secret)
    return run(str(OS / "bin/bashos-harness"), "--print", env=env, check=False)


@needs_bash
def test_harness_native_runs_the_hub_console(env, hub):
    p = harness(env)
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == f"{hub}/tools/console/run.sh"


@needs_bash
def test_harness_refuses_a_lan_bind_without_a_token(env, hub):
    p = harness(env, "BASHOS_HARNESS_HOST=0.0.0.0\n")
    assert p.returncode == 78 and "without DASH_CONSOLE_TOKEN" in p.stderr
    p = harness(env, "BASHOS_HARNESS_HOST=0.0.0.0\n", "DASH_CONSOLE_TOKEN=s3cret\n")
    assert p.returncode == 0, p.stderr
    assert "s3cret" not in p.stdout + p.stderr


@needs_bash
def test_harness_compose_adds_the_forge_overlay_only_for_a_lan_bind(env, hub, tmp_path):
    shims = tmp_path / "shims"
    shims.mkdir()
    (shims / "docker").write_text("#!/bin/sh\n")
    (shims / "docker").chmod(0o755)
    env = dict(env, PATH=f"{shims}:{env['PATH']}")
    loop = harness(env, "BASHOS_HARNESS=compose\n")
    assert loop.returncode == 0, loop.stderr
    assert "up --no-log-prefix console" in loop.stdout and "forge.yml" not in loop.stdout
    lan = harness(env, "BASHOS_HARNESS=compose\nBASHOS_HARNESS_HOST=0.0.0.0\n", "DASH_CONSOLE_TOKEN=t\n")
    assert f"-f {hub}/compose/forge.yml" in lan.stdout


@needs_bash
def test_harness_without_a_hub_says_how_to_get_one(env):
    p = harness(env)
    assert p.returncode == 78 and "no hub checkout" in p.stderr  # EX_CONFIG: no restart loop


@pytest.fixture
def instance(hub) -> Path:
    i = hub / ".fleet/instances/acme"
    (i / "_data").mkdir(parents=True)
    (i / "_data/fleet.yml").write_text("hub: {repo: acme/.github, owners: [acme]}\n")
    return i


ACME = "BASHOS_INSTANCE_REPO=https://github.com/acme/.github\n"


@needs_bash
def test_harness_shows_the_configured_fleet_instance(env, hub, instance):
    p = harness({k: v for k, v in env.items() if k != "BASHOS_INSTANCE_REPO"}, ACME)
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == f"FLEET_HOME={instance} {hub}/tools/console/run.sh"


@needs_bash
def test_harness_compose_hands_the_instance_by_its_path_in_the_container(env, hub, instance, tmp_path):
    shims = tmp_path / "shims"
    shims.mkdir()
    (shims / "docker").write_text("#!/bin/sh\n")
    (shims / "docker").chmod(0o755)
    env = {k: v for k, v in env.items() if k != "BASHOS_INSTANCE_REPO"}
    p = harness(dict(env, PATH=f"{shims}:{env['PATH']}"), "BASHOS_HARNESS=compose\n" + ACME)
    assert p.returncode == 0, p.stderr
    assert p.stdout.startswith("FLEET_HOME=/workspace/.fleet/instances/acme docker compose")


@needs_bash
def test_harness_refuses_a_missing_instance_rather_than_show_the_whole_fleet(env, hub):
    p = harness({k: v for k, v in env.items() if k != "BASHOS_INSTANCE_REPO"}, ACME)
    assert p.returncode == 78 and "no acme fleet instance" in p.stderr
    p = harness({k: v for k, v in env.items() if k != "BASHOS_INSTANCE_REPO"},
                "BASHOS_INSTANCE_REPO=not-a-url\n")
    assert p.returncode == 78 and "not a GitHub repository URL" in p.stderr


@needs_bash
def test_the_shipped_config_shows_the_bash_365_instance():
    conf = (OS / "config/os.conf").read_text()
    assert "\nBASHOS_INSTANCE_REPO=https://github.com/bash-365/.github\n" in conf


@needs_bash
def test_harness_off_serves_nothing(env):
    p = harness(env, "BASHOS_HARNESS=off\n")
    assert p.returncode == 0 and "nothing to serve" in p.stdout


# ---------------------------------------------------------------- units, image, entry points


def _ini(path: Path) -> configparser.ConfigParser:
    cp = configparser.ConfigParser(strict=False, interpolation=None)
    cp.optionxform = str  # systemd and mkosi keys are case-sensitive
    cp.read_string(path.read_text())
    return cp


def test_units_exec_the_commands_the_runtime_links():
    linked = set(re.findall(r'os_link "\$layer/[^"]+" (/usr/local/s?bin/[\w-]+)',
                            (OS / "install/runtime.sh").read_text()))
    for unit in sorted((OS / "systemd").rglob("bashos-*")):
        cp = _ini(unit)
        assert cp.has_section("Unit"), unit.name
        if unit.suffix == ".service":
            exe = cp["Service"]["ExecStart"].split()[0]
            assert exe in linked, f"{unit.name}: {exe} is not linked by os/install/runtime.sh"
        if unit.name not in {"bashos-heal.service", "bashos-engine-update.service"}:  # timer-started
            assert cp.has_section("Install"), unit.name


def test_provision_runs_once_and_before_the_monitor_login():
    unit = _ini(OS / "systemd/system/bashos-provision.service")["Unit"]
    assert unit["ConditionPathExists"] == "!/var/lib/bashos/provisioned"
    assert "getty@tty1.service" in unit["Before"]
    assert "/var/lib/bashos/provisioned" in (OS / "bin/bashos-provision").read_text()


def test_mkosi_builds_a_bootable_debian_13_disk():
    conf = _ini(OS / "image/mkosi.conf")
    assert conf["Distribution"]["Distribution"] == "debian"
    assert conf["Distribution"]["Release"] == "trixie"
    assert conf["Output"]["Format"] == "disk"
    assert conf["Content"]["Bootable"] == "yes"
    assert conf["Content"]["Bootloader"] == "systemd-boot"
    packages = conf["Content"]["Packages"].split()
    assert {"login", "passwd"} <= set(packages)  # tty1 autologin needs /bin/login (found in QEMU)
    x86 = _ini(OS / "image/mkosi.conf.d/10-x86-64.conf")
    assert x86["Match"]["Architecture"] == "x86-64"
    assert "linux-image-amd64" in x86["Content"]["Packages"].split()
    root = _ini(OS / "image/mkosi.repart/10-root.conf")["Partition"]
    assert root["Type"] == "root" and root["GrowFileSystem"] == "yes"
    grow = _ini(OS / "image/mkosi.extra/usr/lib/repart.d/50-bashos-root.conf")["Partition"]
    assert grow["Type"] == "root" and "SizeMaxBytes" not in grow
    post = (OS / "image/mkosi.postinst.chroot").read_text()
    assert "/opt/bashos/os/install.sh --image" in post
    assert os.access(OS / "image/mkosi.postinst.chroot", os.X_OK)


def test_the_example_seed_only_uses_keys_provision_reads():
    keys = re.search(r'SEED_KEYS="([^"]+)"', (OS / "bin/bashos-provision").read_text()).group(1).split()
    for line in (OS / "image/seed.example/seed.env").read_text().splitlines():
        if m := re.match(r"([A-Z_]+)=", line):
            assert m.group(1) in keys, m.group(1)


def test_every_os_script_is_executable():
    for script in [*OS.glob("*.sh"), *(OS / "bin").iterdir(), OS / "image/build.sh",
                   OS / "image/test/boot-smoke.sh"]:
        if script.name != "lib.sh":
            assert os.access(script, os.X_OK), script


@needs_bash
def test_bin_bashos_reaches_the_os_layer_through_a_symlink(tmp_path, env):
    """The layer links bin/bashos onto /usr/local/bin: the launcher must find its tree."""
    link = tmp_path / "bashos"
    link.symlink_to(REPO / "bin/bashos")
    p = subprocess.run([str(link), "os", "help"], env=env, capture_output=True, text=True, check=False)
    assert p.returncode == 0, p.stderr
    assert "usage: bashos os" in p.stdout


@needs_bash
def test_os_dispatch_refuses_unknown_commands(env):
    p = run(str(OS / "os.sh"), "nope", env=env, check=False)
    assert p.returncode == 2 and "usage: bashos os" in p.stderr


@needs_bash
def test_settings_load_without_a_home(env):
    """A system service (bashos-provision) runs with no $HOME: loading settings must not trip set -u."""
    e = {k: v for k, v in env.items() if k not in ("HOME", "BASHOS_HUB_DIR")}
    p = run("-c", f'set -u; source "{OS}/lib.sh"; os_conf_load; printf %s "$BASHOS_HUB_DIR"', env=e)
    assert p.stdout == "~/dev/bamr87"


def _fake_bin(d: Path, name: str, log: Path) -> None:
    """A stand-in for `name` that records its argv, one per line, then a blank separator."""
    f = d / name
    f.write_text(f'#!/usr/bin/env bash\nprintf "%s\\n" "$@" >>"{log}"\nprintf "\\n" >>"{log}"\n')
    f.chmod(0o755)


@needs_bash
@pytest.mark.parametrize("cached", [False, True])
def test_image_build_package_cache_is_opt_in(tmp_path, env, cached):
    """bamr87/bamr87#856: BASHOS_PKG_CACHE persists mkosi's packages; unset, the build is unchanged."""
    if sys.platform != "linux":
        pytest.skip("build.sh runs mkosi only on Linux")
    bins, log, out = tmp_path / "bin", tmp_path / "argv.log", tmp_path / "out"
    bins.mkdir()
    _fake_bin(bins, "docker", log)
    _fake_bin(bins, "mkosi", log)
    e = dict(env, PATH=f"{bins}:{env['PATH']}")
    cache = tmp_path / "pkg-cache"
    if cached:
        e["BASHOS_PKG_CACHE"] = str(cache)

    run(str(OS / "image/build.sh"), "--docker", "--arch", "x86-64", "--out", str(out), env=e)
    docker = log.read_text().split("\n")
    assert "debian:trixie" in docker
    assert (f"{cache}:/cache" in docker) is cached
    assert ("BASHOS_PKG_CACHE=/cache" in docker) is cached

    log.unlink()
    run(str(OS / "image/build.sh"), "--arch", "x86-64", "--out", str(out), env=e)
    mkosi = log.read_text().strip().split("\n")
    assert mkosi[-2:] == ["--force", "build"]
    if cached:
        i = mkosi.index("--package-cache-dir")
        assert mkosi[i + 1] == str(cache) and cache.is_dir()
    else:
        assert "--package-cache-dir" not in mkosi and not cache.exists()
