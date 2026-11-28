"""bashOS command line — every capability is reachable from the terminal.

    bashos                     the desktop (the default, on a TTY)
    bashos desktop             the desktop, explicitly
    bashos run /sh <request>   one-shot command
    bashos run <plain english> routed to the best command by the kernel
    bashos run -x /sh …        generate, confirm, then run the first bash fence
    bashos gui                 the desktop window (same kernel, GUI front end)
    bashos list                command table
    bashos doctor              auth + environment checks
    bashos opencode …          the engine: sync · status · auth · serve
    bashos chui …              the macOS terminal environment: install · configure · check
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer
from dotenv import load_dotenv

from ..config import KernelConfig
from ..kernel import build_kernel
from ..registry import load_registry
from ..runtime.auth import run_checks
from ..runtime.llm import models_for
from . import execute, render

app = typer.Typer(
    add_completion=False,
    no_args_is_help=False,
    help="bashOS — terminal-first AI runtime on the OpenCode engine, "
    "authenticated with Claude Code OAuth.",
)


async def run_line(
    line: str,
    *,
    dry_run: bool = False,
    model: str | None = None,
    verbose: bool = False,
    do_exec: bool = False,
    yes: bool = False,
    history: str = "",
    last_command: str = "",
    last_input: str = "",
) -> int:
    from ..opencode.engine import shutdown_engine

    config = KernelConfig.from_env(model=model, dry_run=dry_run, verbose=verbose)
    registry = load_registry()
    llm = classify_llm = None
    if not dry_run:
        llm, classify_llm = models_for(config)
    kernel = build_kernel(
        registry, llm, config, on_event=render.print_event, classify_llm=classify_llm
    )

    payload: dict = {"input": line, "trace": []}
    if history:
        payload["history"] = history
    if last_command:
        payload["last_command"] = last_command
    if last_input:
        payload["last_input"] = last_input

    try:
        if dry_run:
            result = await kernel.ainvoke(payload)
        else:
            with render.status():
                result = await kernel.ainvoke(payload)
    except Exception as exc:  # render a clean panel, not a traceback
        render.print_error(str(exc))
        return 1
    finally:
        # a one-shot run owns any engine it started — never leave one behind
        await shutdown_engine()

    if verbose:
        render.print_trace(result.get("trace", []))
    if result.get("route") == "error":
        render.print_error(result.get("output", "unknown kernel error"))
        return 1
    output = result.get("output", "")
    render.print_output(output)
    if do_exec:
        if dry_run:
            render.print_error("--exec is disabled in dry-run")
            return 1
        command = execute.runnable_from(output)
        if not command:
            render.print_error("nothing to exec — no bash fence in the output")
            return 1
        return await execute.confirm_and_run(command, yes=yes)
    return 0


@app.callback(invoke_without_command=True)
def main_callback(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is not None:
        return
    import os
    import sys

    capable = (
        sys.stdin.isatty()
        and sys.stdout.isatty()
        and os.environ.get("TERM", "") not in ("", "dumb")
        and os.environ.get("BASHOS_DESKTOP") != "0"
    )
    if not capable:
        # never boot a full-screen app on a pipe, CI, or a dumb terminal
        typer.echo(
            "bashos: the desktop needs an interactive terminal (TTY).\n"
            '  scripts and CI:    bashos run "<request>"\n'
            "  force it anyway:   bashos desktop\n"
            "  BASHOS_DESKTOP=0 set? unset it to re-enable auto-launch",
            err=True,
        )
        raise typer.Exit(2)
    from ..desktop import run_desktop

    run_desktop(model=None)


@app.command("run")
def run(
    words: list[str] = typer.Argument(..., help="input line, e.g. '/sh find files over 100MB'"),
    dry_run: bool = typer.Option(False, "--dry-run", "-n", help="show routing and rendered prompt; no model call"),
    model: str | None = typer.Option(None, "--model", "-m", help="model override (default: claude-opus-5-5)"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="print the kernel trace"),
    do_exec: bool = typer.Option(False, "--exec", "-x", help="confirm-then-run the first bash fence"),
    yes: bool = typer.Option(False, "--yes", "-y", help="do not prompt when used with --exec"),
) -> None:
    """Run one line through the kernel and exit."""
    code = asyncio.run(
        run_line(
            " ".join(words),
            dry_run=dry_run,
            model=model,
            verbose=verbose,
            do_exec=do_exec,
            yes=yes,
        )
    )
    raise typer.Exit(code)


@app.command("list")
def list_commands() -> None:
    """Show the command registry."""
    render.print_command_table(load_registry())


@app.command("doctor")
def doctor() -> None:
    """Check auth and environment."""
    render.print_doctor_table(run_checks(KernelConfig.from_env()))


engine_app = typer.Typer(
    no_args_is_help=True,
    help="The OpenCode engine bashOS runs on: project the registry onto it, "
    "wire Claude Code OAuth into it, inspect it, or serve it. (docs/OPENCODE.md)",
)
app.add_typer(engine_app, name="opencode")


@engine_app.command("sync")
def engine_sync() -> None:
    """Compile .claude/commands/*.md and the tool policy into opencode.jsonc."""
    from ..opencode import project
    from ..registry import find_root

    root = find_root()
    path, changed = project.sync(root, load_registry(root))
    verb = "wrote" if changed else "already up to date:"
    typer.echo(f"{verb} {path}")


@engine_app.command("auth")
def engine_auth() -> None:
    """Show which credential the engine will run on, and where it came from."""
    from ..opencode import auth as engine_auth_mod
    from ..opencode import server
    from ..opencode.client import OpencodeError

    # the wiring depends on the major of the binary bashOS would start; with none it can run,
    # describe OpenCode 1's, as the engine's own start would report the missing binary
    try:
        major = asyncio.run(server.resolve_binary()).major
    except OpencodeError:
        major = server.LEGACY_MAJOR
    env, description = engine_auth_mod.engine_environment(major)
    typer.echo(description)
    if not env:
        raise typer.Exit(1)
    # names only — the values are secrets and belong in the child process alone
    typer.echo(f"passed to the engine as: {', '.join(sorted(env))}")
    if credential := engine_auth_mod.discover():
        typer.echo(f"source: {credential.source}")
        typer.echo(f"refreshable: {credential.refreshable}")


@engine_app.command("status")
def engine_status() -> None:
    """Boot the engine and report what it is actually running."""
    from ..opencode.engine import OpencodeEngine
    from ..opencode.status import engine_rows

    async def go() -> list[tuple[str, str]]:
        engine = OpencodeEngine(KernelConfig.from_env())
        try:
            await engine.start()
            return await engine_rows(engine)
        finally:
            await engine.stop()

    try:
        render.print_engine_status(asyncio.run(go()))
    except Exception as exc:
        render.print_error(str(exc))
        raise typer.Exit(1) from exc


@engine_app.command("verify")
def engine_verify(
    binary: str = typer.Option("", "--binary", help="check this opencode instead of the one bashOS would run"),
) -> None:
    """Boot the engine and prove it still enforces the tool policy (exit 1 if not).

    Judges the permission rules the engine itself resolved from opencode.jsonc — not
    the file — so a new OpenCode release that reads the config differently fails here
    before it is trusted. On OpenCode 2 the engine is also asked, sample by sample, how
    it would answer, and must agree, and the session routes a turn uses are driven on a
    throwaway session. No credential is passed: nothing is prompted.
    """
    import os

    from ..opencode import contract, project
    from ..opencode.engine import OpencodeEngine

    if binary:
        os.environ["BASHOS_OPENCODE_BIN"] = binary
    os.environ["BASHOS_OPENCODE_AUTH"] = "never"
    os.environ.pop("BASHOS_OPENCODE_URL", None)  # always a fresh engine of this binary

    async def go() -> tuple[str, list[contract.Finding]]:
        engine = OpencodeEngine(KernelConfig.from_env(), contract_gate=False)
        try:
            await engine.start()
            client = engine.client
            findings = contract.check(await contract.resolved_agents(client), client.major)
            findings += await contract.ask_engine(client)
            findings += await contract.session_routes(client, project.qualify_model(engine.config.model))
            return f"{engine.version} (OpenCode {client.major} API)", findings
        finally:
            await engine.stop()

    try:
        version, findings = asyncio.run(go())
    except Exception as exc:
        render.print_error(str(exc))
        raise typer.Exit(1) from exc
    typer.echo(f"opencode {version}")
    for f in findings:
        typer.echo(f"  {'ok  ' if f.ok else 'FAIL'}  {f.name}: {f.detail}")
    failed = {f.name for f in findings if not f.ok}
    if failed == {contract.ROUTES_FINDING}:
        typer.echo("bashOS cannot run a turn on this engine's API — do not run bashOS on it")
        raise typer.Exit(1)
    if failed:
        typer.echo("the engine does not enforce opencode/policy.py — do not run bashOS on it")
        raise typer.Exit(1)
    typer.echo("policy enforced")


@engine_app.command("serve")
def engine_serve() -> None:
    """Run an engine in the foreground; other bashOS processes can attach.

    Prints the export line to put in another terminal.
    """
    from ..opencode.engine import OpencodeEngine

    async def go() -> None:
        engine = OpencodeEngine(KernelConfig.from_env())
        await engine.start()
        typer.echo(f"engine listening on {engine.url}")
        typer.echo(f"auth: {engine.auth_status}")
        typer.echo("\nattach another terminal with:")
        typer.echo(f"  export BASHOS_OPENCODE_URL={engine.url}")
        if engine.password:
            # the socket brokers shell access, so it is password-guarded; an
            # attaching process needs the secret this run generated
            typer.echo(f"  export BASHOS_OPENCODE_PASSWORD={engine.password}")
        typer.echo("\nctrl-c to stop")
        try:
            while True:
                await asyncio.sleep(3600)
        finally:
            await engine.stop()

    try:
        asyncio.run(go())
    except KeyboardInterrupt:
        typer.echo("\nengine stopped")


remote_app = typer.Typer(
    no_args_is_help=True,
    help="Drive a dev box over ssh: probe, monitor, and mirror AI interactions "
    "onto its physical display. Hosts are ~/.ssh/config aliases. (docs/FORGE.md)",
)
app.add_typer(remote_app, name="remote")


@remote_app.command("doctor")
def remote_doctor(host: str = typer.Argument(..., help="ssh alias of the box")) -> None:
    """Check the box: ssh, tmux console, monitor client, health floor."""
    from .. import remote

    checks = asyncio.run(remote.doctor(host))
    for name, ok, detail in checks:
        mark = "[ OK ]" if ok else "[FAIL]"
        typer.echo(f"{mark} {name:<17} {detail}")
    raise typer.Exit(0 if all(ok for _, ok, _ in checks) else 1)


@remote_app.command("health")
def remote_health(host: str = typer.Argument(..., help="ssh alias of the box")) -> None:
    """Run the deterministic health floor + probes on the box; print verdicts."""
    from .. import remote

    sections = asyncio.run(remote.gather(host))
    typer.echo(sections.get("health", "(no health section — floor failed to run)"))
    raise typer.Exit(0 if "[WARN]" not in sections.get("health", "") and "[CRIT]" not in sections.get("health", "") else 1)


@remote_app.command("setup")
def remote_setup(host: str = typer.Argument(..., help="ssh alias of the box")) -> None:
    """Install the monitoring kit on the box (user-level; sudo only if -n works)."""
    from .. import remote

    for action in asyncio.run(remote.setup(host)):
        typer.echo(f"  · {action}")


@remote_app.command("ask")
def remote_ask(
    host: str = typer.Argument(..., help="ssh alias of the box"),
    words: list[str] = typer.Argument(None, help="question about the box (default: health sweep)"),
    dry_run: bool = typer.Option(False, "--dry-run", "-n", help="rendered prompt only; no model, no mirror"),
    model: str | None = typer.Option(None, "--model", "-m", help="model override"),
    no_mirror: bool = typer.Option(False, "--no-mirror", help="do not display the interaction on the box's monitor"),
) -> None:
    """Probe the box, reason over the readings with Claude, and mirror the
    interaction onto the box's physical monitor."""
    from .. import remote

    config = KernelConfig.from_env(model=model, dry_run=dry_run)
    answer = asyncio.run(
        remote.ask(host, " ".join(words or []), config, do_mirror=not no_mirror)
    )
    render.print_output(answer)


@app.command("gui")
def gui(
    port: int = typer.Option(0, "--port", "-p", help="port to serve on (0 = pick a free one)"),
    host: str = typer.Option("127.0.0.1", "--host", help="interface to bind — loopback by default"),
    browser: bool = typer.Option(
        False, "--browser", help="use the default browser instead of a native window"
    ),
    open_page: bool = typer.Option(True, "--open/--no-open", help="open the page on start"),
    model: str | None = typer.Option(None, "--model", "-m", help="model override"),
) -> None:
    """Open the bashOS desktop — a GUI front end over this same kernel."""
    from ..gui import GuiServer, launch, window_available

    config = KernelConfig.from_env(model=model)
    server = GuiServer(config, host=host, port=port)
    native = window_available() and not browser

    def announce(started: GuiServer) -> None:
        render.print_gui_banner(started.entry_url, native=native)

    launch(server, window=not browser, open_browser=open_page, announce=announce)


@app.command("repl", hidden=True)
def repl(
    model: str | None = typer.Option(None, "--model", "-m", help="model override"),
) -> None:
    """Deprecated alias — the REPL became the desktop console."""
    typer.echo(
        "bashos repl is deprecated — the REPL became the desktop console "
        "(docs/DESKTOP.md). Launching the desktop; use `bashos run` for "
        "one-shot use.",
        err=True,
    )
    from ..desktop import run_desktop

    run_desktop(model=model)


def chui_root() -> Path | None:
    """The chui/ tree: $BASHOS_CHUI_ROOT, else the source checkout this package runs from."""
    import os

    env = os.environ.get("BASHOS_CHUI_ROOT")
    root = Path(env) if env else Path(__file__).resolve().parents[3] / "chui"
    return root if (root / "tui.sh").is_file() else None


@app.command(
    "chui",
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    add_help_option=False,
)
def chui(ctx: typer.Context) -> None:
    """The macOS terminal environment: install · update · configure · check · home · restore."""
    import subprocess

    root = chui_root()
    if root is None:
        typer.echo(
            "bashos: chui ships in the bashOS source tree, not the wheel.\n"
            "  gh repo clone bash-365/bashos ~/github/bashos\n"
            "  ~/github/bashos/bin/bashos chui install",
            err=True,
        )
        raise typer.Exit(1)
    # Plain shell, interactive menus included: hand it the terminal and pass its exit code on.
    raise typer.Exit(subprocess.call([str(root / "tui.sh"), *ctx.args]))


def os_layer_root() -> Path | None:
    """The os/ tree: $BASHOS_OS_LAYER_ROOT, else the source checkout this package runs from."""
    import os

    env = os.environ.get("BASHOS_OS_LAYER_ROOT")
    root = Path(env) if env else Path(__file__).resolve().parents[3] / "os"
    return root if (root / "os.sh").is_file() else None


@app.command(
    "os",
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    add_help_option=False,
)
def os_layer(ctx: typer.Context) -> None:
    """The Linux OS layer: install · update · status · harness · image (docs/OS.md)."""
    import subprocess

    root = os_layer_root()
    if root is None:
        typer.echo(
            "bashos: the OS layer ships in the bashOS source tree, not the wheel.\n"
            "  curl -fsSL https://raw.githubusercontent.com/bash-365/bashos/main/os/boot.sh | bash",
            err=True,
        )
        raise typer.Exit(1)
    # Plain shell that may ask for sudo: hand it the terminal and pass its exit code on.
    raise typer.Exit(subprocess.call([str(root / "os.sh"), *ctx.args]))


@app.command("desktop")
def desktop(
    model: str | None = typer.Option(None, "--model", "-m", help="model override"),
) -> None:
    """Launch the bashOS desktop — the windowed terminal environment."""
    from ..desktop import run_desktop

    run_desktop(model=model)


def main() -> None:
    load_dotenv()
    from ..runtime.tracing import init_tracing

    init_tracing()  # no-op unless Phoenix is configured
    app()


if __name__ == "__main__":
    main()
