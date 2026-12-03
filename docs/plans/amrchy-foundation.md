# Plan: Amrchy as bashOS's foundation

> bashOS stops carrying its own operating-system machinery and becomes an Amrchy product: the framework owns the machine (install, packages, updates, migrations, desktop, agents), and bashOS ships its AI runtime, policy and surfaces through Amrchy's extension points, extended where every layer needs them.

- **Status:** proposed, 2026-12-02. Decisions D1–D7 below are the maintainer's; each phase starts once the decisions it depends on are made.
- **Revises:** [ADR 0005](../adr/0005-bashos-is-amrchy-plus-a-layer.md) decisions 1, 5 and 7, and [ADR 0003](../adr/0003-bashos-on-omarchy.md) decision 3. ADR 0006 records the outcome.
- **Absorbs:** epic [#73](https://github.com/bash-365/bashos/issues/73) and issues #76–#80.
- **Tracked in:** epic #73, with one issue per phase, [#134](https://github.com/bash-365/bashos/issues/134) to [#139](https://github.com/bash-365/bashos/issues/139). Each phase's work items are its sub-issues, labelled `amrchy-foundation`.

## The shift

Today bashOS is a Python runtime that can also be a machine. amrchy sits in `amrchy/` as a squashed subtree, and bashOS reaches it through one narrow door: a layer script that copies `/opt/bashos` and arms a first-boot unit. That unit then rebuilds, beside Amrchy, much of what Amrchy already does: its own install phases, package lists, migrations, update command, heal timer, console autostart, kiosk, theme and window manager, plus a second base (Debian 13) to keep all of it working on.

After this plan, Amrchy is the platform and bashOS is what sits on it. The framework installs, updates and migrates the machine, draws the desktop, launches agents and holds their accounts. bashOS supplies what only it has: the kernel, the loops, the deny-by-default policy, the verified engine, the userland commands, the Harness Console and the brand. It plugs these into Amrchy's package repository, menu, shell plugins, hooks, themes and agent launcher. The runtime stays portable: macOS, ssh, Docker and CI keep working without Amrchy.

## Where things stand

- `amrchy/` holds Omarchy `175e63b6` (2026-11-01). bamr87/amrchy's main is at the same base; its open sync PR [amrchy#7](https://github.com/bamr87/amrchy/pull/7) moves it to `quattro@f0dc841c9` (1,036 changes). Against the local amrchy checkout, 4,108 paths already differ.
- amrchy is converting its own tree to Amrchy naming ([amrchy/plans/rebrand-conversion.md](https://github.com/bamr87/amrchy/blob/main/plans/rebrand-conversion.md)). Stage 1 is [amrchy#8](https://github.com/bamr87/amrchy/pull/8); stages 2 and 3 rewrite about 4,900 files and rename about 1,180 (`omarchy-*` → `amrchy-*`, `OMARCHY_*` → `AMRCHY_*`, `/usr/share/omarchy` → `/usr/share/amrchy`). The converted packages need a pacman repository and signing key that do not exist yet.
- The repository moved to `bash-365/bashos`; [#130](https://github.com/bash-365/bashos/pull/130) points the install, docs and metadata at it.
- The ISO builds and installs unattended in CI (`os-iso.yml`). First boot then installs the runtime from PyPI and the engine from npm, so a machine without network cannot finish.
- Names below use Amrchy's post-conversion spelling where it matters (`amrchy update`). Until stage 3 lands they are `omarchy …`.

## What Amrchy already does that bashOS rebuilds

| Concern | bashOS today | Amrchy provides | After this plan |
| --- | --- | --- | --- |
| Install | `os/install/*.sh` (7 phases), `os/lib.sh` fake root, `bashos-firstboot` fetching PyPI and npm | The installer, layers, the ISO's offline package mirror | bashOS installs as packages from the offline mirror; the layer does setup only |
| Packages | `os/packages/arch/*.list`, installed at first boot | Package lists, `pkg add`, its own pacman repository | A layer package list, plus `bashos` and `bashos-settings` packages |
| Updates | `bashos os update`, `bashos-heal.timer` | `amrchy update` with snapshots, channels and the update indicator | One path: `amrchy update`; bashOS updates arrive as packages |
| Migrations | `os/migrations/` (already Omarchy's naming and per-user state) | `migrate` runner, `--pending` | Layer migrations run by Amrchy's runner |
| Second base | Debian 13: `os/packages/*.list`, `os/image/` (mkosi), `bashos-provision`, `os-image.yml` | `aarch64` platforms (Raspberry Pi included); a planned server edition ([amrchy/plans/server.md](https://github.com/bamr87/amrchy/blob/main/plans/server.md)) | Retired (D3) |
| Console | Managed block in the user's `hypr/autostart.lua`; cage + foot + wayvnc kiosk | Hooks (`post-boot.d`), the Quake console | A post-boot hook; the kiosk goes with Debian |
| Window management | The Textual desktop's tiling WM, taskbar and launcher; the GUI's in-browser windows roadmap | Hyprland, Quickshell, the app launcher | Hyprland tiles bashOS's apps; the Textual WM stays for ssh and macOS (D6) |
| Status in the desktop | None ([#78](https://github.com/bash-365/bashos/issues/78)) | Shell plugins: bar widgets, panels, services | A `bashos` bar widget and panel |
| Menu and launchers | Two `.desktop` launchers | The menu (`omarchy-menu.jsonc`, guards, input mode) | A bashOS submenu |
| Agent launching | Its own CLI and desktop only | `agent` group: default agent, hotkey, Quake console, agents panel | bashOS selectable as the default agent |
| Accounts | Reads `~/.claude/.credentials.json` | Multi-account switching that swaps what `~/.claude` holds | Works as is: bashOS follows the active account |
| Engine | npm's latest OpenCode, sha512-checked, contract-verified, promoted daily | OpenCode as a package, published within the hour, auto-approve launch mode | Keep bashOS's verified engine, isolated (D4) |
| Local models | Ollama fallback ([#131](https://github.com/bash-365/bashos/pull/131), open) | Local models with an OpenAI-compatible endpoint (`127.0.0.1:11435/v1`) | The engine's local provider points at Amrchy's |
| Theme | GUI light/dark CSS, Textual themes | `colors.toml`, user-wide themed templates, `theme-set` hooks | bashOS surfaces render from the active theme; BASH Consulting ships as an Amrchy theme |
| Brand | Not started: the login screen says Omarchy | Boot splash, login screen, about, `bin/rebrand` | `bashos-settings` brands the product; framework names stay Amrchy's (D1) |

## Target shape

```text
 omacom/omarchy ──daily AI sync──▶ bamr87/amrchy ─────────────────────────── the foundation
                                     │ layers contract v2: packages · migrations · menu ·
                                     │ plugins · hooks · agents
                                     ▼ pinned (D2)
 bash-365/bashos
   os/layer/ ──▶ install/layers/bashos/    setup, package list, menu, plugin, hooks, migrations
   os/pkg/   ──▶ bashos, bashos-settings   the runtime and engine contract; the brand
   src/bashos, .claude/commands            the AI runtime: kernel, loops, policy, surfaces
   os/iso/   ──▶ the bashOS ISO ──one-os──▶ a machine
```

On a machine:

```text
 Amrchy desktop (Hyprland + Quickshell)
   bar widget · panel · menu · agent hotkey · Quake console    ◀── bashOS plugin, menu entries, harness
   windows: Console · Health · Engine · Trace · GUI web app    ◀── bashOS surfaces (views, never loops)
        │
        ▼
 bashOS kernel ─▶ loops ─▶ opencode/policy.py ─▶ managed engine (verified, isolated config)
        │
 Amrchy: installer · pacman repository · update + migrations · themes · agent accounts · local models
```

| Today | After |
| --- | --- |
| `amrchy/` (squashed subtree, 5,291 tracked files) | A pinned commit beside the builder pins in `os/iso/iso.conf`, fetched by the build and CI (D2) |
| `os/amrchy/layer/system.sh` | `os/layer/`: `system.sh`, `user.sh`, `packages`, `menu.jsonc`, `hooks/`, `migrations/`, `plugins/bashos/` |
| `os/install/*.sh`, `os/systemd/` | `os/pkg/bashos/` (runtime, units) and `os/layer/user.sh` |
| `os/migrations/` | `os/layer/migrations/` |
| `os/packages/*.list`, `os/packages/arch/*.list` | `os/layer/packages`, one Arch list |
| `os/image/`, `os/bin/bashos-provision`, the kiosk in `bashos-console`, `os-image.yml` | Removed (D3) |
| `os/amrchy/sync.sh` | Removed with the subtree (D2) |
| — | `os/pkg/bashos-settings/`: theme, boot and login screens, about |
| `src/bashos/desktop/` | Gains a single-app mode for Hyprland windows |
| `src/`, `.claude/`, `chui/`, `one-os/`, `docker/`, `tools/` | Unchanged |

## Decisions for the maintainer

| # | Decision | Recommended | Alternative | Why |
| --- | --- | --- | --- | --- |
| D1 | What bashOS is | An Amrchy product: the framework keeps Amrchy's names, and bashOS brands the product and its own surfaces | A second rebrand (Amrchy → bashOS at build time), or moving the runtime into bamr87/amrchy | A second rebrand repeats the `[preserve]` work amrchy's conversion just did, over a tree that moves daily. Moving the runtime in breaks amrchy's rule that the framework ships no layer |
| D2 | How amrchy sits in this repo | A pin: one commit beside the builder pins in `os/iso/iso.conf`, fetched by the build and CI | Keep the squashed subtree (ADR 0005) | The subtree fell 4,108 paths behind in a month. Stage 3 would land as one squash commit of thousands of renames, in this repo's history and the hub's. The rules already forbid editing `amrchy/` here except to push back. With a pin, framework work happens where the sync runs, and moving the framework is a one-line change. Cost: builds and layer tests fetch the tree, as they already fetch the builder |
| D3 | Debian 13 | Retire it: the Raspberry Pi path moves to Amrchy's `aarch64` platform, headless machines to the server edition when it exists | Keep it as a second base | Two bases double every `os/` change and its tests. ADR 0003 retired it, and ADR 0005 kept it only for machines already on it and for the Pi |
| D4 | The engine | Keep bashOS's managed, verified OpenCode, separate from Amrchy's `opencode` package | Use Amrchy's package and verify it in a post-update hook | A pacman update would put an unverified engine under the loops before any hook runs. The contract gate is what makes the policy hold |
| D5 | chui | Keep it as the macOS extra, untouched | Split it back out | Nothing here touches it; Amrchy machines do not use it |
| D6 | Desktop surfaces on Amrchy | Hyprland tiles bashOS's apps, Quickshell shows its status, the GUI runs as a web app, and the in-browser window-manager roadmap (`docs/frontend/`) pauses | Keep growing window management inside the GUI and the Textual desktop | A window manager inside a Hyprland window is a desktop in a desktop. Off Amrchy, the Textual desktop keeps its own |
| D7 | Where framework extensions live | bamr87/amrchy, fork-owned, then offered to omacom/omarchy | Propose them upstream first and wait | Phases 2–4 need them. Upstream adoption would later remove the divergence |

The maintainer decides these in [#141](https://github.com/bash-365/bashos/issues/141), which drafts ADR 0006.

## Phase 0: line up the two repositories

Tracked in [#134](https://github.com/bash-365/bashos/issues/134).

No redesign yet. This phase clears the ground and fixes one live issue.

1. The maintainer merges [amrchy#7](https://github.com/bamr87/amrchy/pull/7) (the upstream sync), [amrchy#8](https://github.com/bamr87/amrchy/pull/8) (rebrand stage 1) and [#130](https://github.com/bash-365/bashos/pull/130) (the move to bash-365).
2. Isolate the managed engine from the user's OpenCode configuration. The engine inherits the caller's whole environment (`spawn()` in `src/bashos/opencode/server.py` starts from `os.environ`), so it reads `~/.config/opencode/`. On Amrchy, `agent instructions` links the user's personal `AGENTS.md` there, and any global MCP servers the user adds live there too. Give the engine its own config and data directories. Extend `bashos opencode verify` with a hostile global config (an MCP server and an instructions file) that must not reach a loop. This is independent of every decision, so ship it first.
3. Propose ADR 0006 with D1–D7.
4. Bring the framework current: `bin/bashos os amrchy pull`, or the switch to a pin if D2 is decided. Move `os/iso/iso.conf`'s builder pins to the day of the new upstream base in the same change.

**Done when:** the framework matches bamr87/amrchy's main, `os-iso` builds and installs, and the engine contract passes with the hostile global config in place.

## Phase 1: layers contract v2, in bamr87/amrchy

Tracked in [#135](https://github.com/bash-365/bashos/issues/135). bamr87/amrchy has issues turned off, so its work is tracked here.

A layer today is two scripts. For anything else bashOS needs on the desktop, it would have to write into the user's own files: the menu extension, `hypr/autostart.lua`, the plugin directory. Both repositories forbid that. So extend the contract generically, one PR per contribution. Each PR gets a case in `test/shell.d/layers-test.sh`, a line in `default/upstream.toml`'s fork-owned paths, and a row in `docs/layers.md`.

| Contribution | Read by | What bashOS uses it for |
| --- | --- | --- |
| `packages` | The package defaults and the ISO's offline mirror | The runtime installs offline: no PyPI or npm at first boot |
| `migrations/*.sh` | The migrate runner, after the framework's, with per-layer state | Replaces `bashos os migrate`, which already follows the same conventions |
| `hooks/<name>.d/` | `hook`, before the user's own | The console at login (`post-boot`), engine re-verification (`post-update`), theme sync (`theme-set`) |
| `menu.jsonc` | The menu loader (`mergeMenuSources`), between the shipped defaults and the user's extension | The bashOS submenu |
| `plugins/<id>/` | The shell's plugin registry, as trusted built-ins | The bar widget and panel |
| `agents/<harness>` | `agent` and `default agent`, which reject any harness not in their list today | bashOS as a default agent: the hotkey, the Quake console |

Each contribution adds one call into an upstream file, against a contract designed to keep that cost at two lines. Keep every call a single line into a fork-owned helper. Land them after rebrand stages 2 and 3 merge, so nothing is written mid-conversion. Order: `packages`, `migrations` and `hooks` first (Phases 2 and 3 need them), then `menu`, `plugins` and `agents` (Phase 4).

**Done when:** a test layer using all six contributions installs in amrchy's VM tests and survives `apply system --upgrade` unchanged.

## Phase 2: bashOS as packages ([#76](https://github.com/bash-365/bashos/issues/76))

Tracked in [#136](https://github.com/bash-365/bashos/issues/136).

1. `os/pkg/bashos/PKGBUILD` puts `/opt/bashos` in place, with its virtualenv built at package time, `bashos` on `PATH`, and the units (harness, heal, engine update). It depends on the exact Python minor Arch ships and is rebuilt when Arch moves it: on a rolling release, a Python bump otherwise breaks the virtualenv.
2. `os/pkg/bashos-settings/PKGBUILD` holds the brand (Phase 5).
3. The ISO build builds both beside the framework's own packages, and the layer's `packages` list puts them on the offline mirror.
4. Publish them to Amrchy's pacman repository once it exists. That repository is the one piece of infrastructure amrchy's conversion still lacks (recipes, a build, the repository, a signing key), and bashOS should share it rather than run its own. Until then the packages ship only inside the ISO, and `bashos os install` on an existing Amrchy machine builds them locally with `makepkg`.
5. `bashos-firstboot` shrinks to the engine fetch (D4) and drops everything else.

**Done when:** `bashos os iso test` reaches `bashos os status` all OK, with PyPI unreachable at first boot.

## Phase 3: machine setup on Amrchy's mechanisms; Debian retired

Tracked in [#137](https://github.com/bash-365/bashos/issues/137).

1. Split the `os/install/` phases between the package (`runtime`, `system`, units) and the layer's `user.sh` (`console`, `harness`, `finish`). `preflight` and `packages` go away.
2. Move `os/migrations/` to the layer's migrations; the names and per-user state carry over unchanged.
3. `amrchy update` becomes the update path. `bashos os update` stays as a thin alias.
4. The console at login moves from the managed block in the user's `hypr/autostart.lua` to a `post-boot` hook. A migration removes the old block.
5. Retire Debian (D3): delete `os/image/`, `os/packages/*.list`, `os/bin/bashos-provision`, the kiosk in `bashos-console`, `os-image.yml` and every `debian` branch of `os_base`. Mark feature BASHOS-028 `deprecated`.
6. Keep `os/lib.sh`'s dry-run and fake-root helpers only where `bashos os` still writes to the machine.

**Done when:** no Debian branch is left in `os/`, `os/tests` runs against one base, and `bashos os install --dry-run` on Amrchy lists only the package and the user steps.

## Phase 4: bashOS in the Amrchy desktop ([#78](https://github.com/bash-365/bashos/issues/78), [#79](https://github.com/bash-365/bashos/issues/79))

Tracked in [#138](https://github.com/bash-365/bashos/issues/138).

1. **Shell plugin `bashos`.** A bar widget shows the engine, harness and policy verdict. A panel shows health, the engine and recent runs, with launch buttons. It is a view under hard rule 1: it reads `bashos os status --json` (new) and runs kernel lines only through `bashos run`. It reacts to events rather than polling, per Amrchy's background-work rule; an idle shell that spawns a process fails `shell-idle-spawn-test.sh`.
2. **Menu.** A bashOS submenu: Console, Ask (input mode into `bashos run`), Health, Engine, GUI, Update.
3. **Default agent.** `amrchy default agent bashos` makes the agent hotkey and the Quake console open the bashOS console. Every other harness there launches in an auto-approve mode; bashOS refuses approvals instead, and the picker should say so.
4. **Windows.** `bashos desktop --app console|health|engine|trace` (a new single-app mode) lets Hyprland tile bashOS's apps. The Textual window manager stays for ssh, macOS and any terminal without a compositor.
5. **GUI.** Install it as an Amrchy web app. The launcher fetches the per-process token, and the socket stays loopback-only.
6. **Theme.** A themed template renders bashOS's palette from the active theme, so `theme set` restyles the console, the desktop and the GUI.
7. **Commands machine-wide.** The layer's `user.sh` links `.claude/commands/*.md` into `~/.claude/commands/bashos/`. Every Claude Code session on the machine then has them, namespaced so they never shadow the user's own commands.
8. **Local models.** Rebase [#131](https://github.com/bash-365/bashos/pull/131) onto Amrchy's local-models endpoint as an engine provider. Loops still call only the engine.

**Done when:** each piece is checked in a running session per amrchy's `agents/skills/visual-verification.md`, and amrchy's CLI and shell tests pass with the layer installed.

## Phase 5: the brand and the image ([#77](https://github.com/bash-365/bashos/issues/77), [#80](https://github.com/bash-365/bashos/issues/80))

Tracked in [#139](https://github.com/bash-365/bashos/issues/139).

1. Ship a `bash` theme built from bash-365.com's brand (navy `#001138`, gold `#FFD42A`, the pyramid mark) as an Amrchy theme in `bashos-settings`.
2. The boot splash, the login screen and the about panel say bashOS. Framework commands and paths keep Amrchy's names (D1).
3. Name the ISO bashOS: the pinned framework, plus bashOS's packages and layer. Update the one-os catalog entry to match.
4. Installing on the X870E remains the maintainer's step.

**Done when:** the boot, login and about screens of the VM install say bashOS, and `os-iso` passes.

## Docs and governance, in every phase

Each PR updates the docs it affects, per AGENTS.md. Across the plan:

- ADR 0006.
- The `os` and `amrchy` sections of AGENTS.md.
- `docs/OS.md` and `docs/AMRCHY.md`, merged into one document.
- `features/features.yml`: BASHOS-027 to 031 and 039 to 041, plus new ids for the plugin, the menu and the packages.

Constitution §1 already says bashOS "boots as Amrchy … with bashOS as its layer", so no amendment is needed unless D1 changes how the product is described.

## What does not change

- The hard rules and the constitution's invariants. Nothing here touches `policy.py`. The plugin, the menu entries and the web app are views, like the desktop and the GUI. Approval requests are still refused, never awaited.
- The runtime stays portable: `pip install`, macOS, ssh, Docker and CI need no Amrchy.
- `.claude/commands/` stays the single source of userland, and `opencode.jsonc` stays generated and credential-free.
- one-os stays self-contained. Agents never write a real disk or merge a pull request.

## Risks

- **Divergence.** Phase 1 adds about six call sites in upstream files, and each one is a future sync conflict. Keeping each to one line into a fork-owned helper keeps conflicts small, and offering them upstream (D7) can remove them.
- **No pacman repository yet.** Until Amrchy has one, bashOS installs only from the ISO, or with a local build on an existing machine.
- **Rolling Python.** The vendored virtualenv breaks when Arch moves Python's minor version, so the package must pin that minor and be rebuilt.
- **The conversion window.** Framework work in Phase 1 waits for rebrand stages 2 and 3. Phase 0's pull happens before them, and another pull follows once they merge.
- **Shell budgets.** Amrchy's tests hold the shell to idle-spawn and latency budgets. The bashOS plugin has to meet them, or it fails amrchy's suite.
- **CI time.** Each framework, layer or package change runs the roughly hour-long ISO build and install.

## Issues and pull requests this touches

| Item | Where it goes |
| --- | --- |
| [#130](https://github.com/bash-365/bashos/pull/130), [amrchy#7](https://github.com/bamr87/amrchy/pull/7), [amrchy#8](https://github.com/bamr87/amrchy/pull/8) | Phase 0 |
| [#73](https://github.com/bash-365/bashos/issues/73) | The epic for this plan |
| [#76](https://github.com/bash-365/bashos/issues/76) | Phase 2 |
| [#78](https://github.com/bash-365/bashos/issues/78), [#79](https://github.com/bash-365/bashos/issues/79), [#131](https://github.com/bash-365/bashos/pull/131) | Phase 4 |
| [#77](https://github.com/bash-365/bashos/issues/77), [#80](https://github.com/bash-365/bashos/issues/80) | Phase 5 |
| [#81](https://github.com/bash-365/bashos/issues/81) | Built in bamr87/amrchy (`bin/upstream-sync`; #7 is one run). Close once the daily run is on |
| [#60](https://github.com/bash-365/bashos/issues/60), [#63](https://github.com/bash-365/bashos/issues/63), [#65](https://github.com/bash-365/bashos/issues/65) | forge and its Debian image: superseded by the X870E and D3. Close |
| [#66](https://github.com/bash-365/bashos/issues/66) | Snapshots and Secure Boot come with the foundation. Re-scope to what remains |

## First pull requests, in order

1. The maintainer merges amrchy#7, amrchy#8 and #130.
2. bashos: isolate the engine's config, with the hostile-config contract case ([#140](https://github.com/bash-365/bashos/issues/140)).
3. bashos: ADR 0006, carrying D1–D7, as proposed ([#141](https://github.com/bash-365/bashos/issues/141)).
4. bashos: bring the framework current, by pull or pin per D2, with `iso.conf`'s builder pins ([#142](https://github.com/bash-365/bashos/issues/142)).
5. amrchy: the layers contract's `packages`, `migrations` and `hooks` ([#143](https://github.com/bash-365/bashos/issues/143), [#144](https://github.com/bash-365/bashos/issues/144), [#145](https://github.com/bash-365/bashos/issues/145)).
6. bashos: `os/pkg/bashos`, built by the ISO build and listed in the layer ([#149](https://github.com/bash-365/bashos/issues/149), [#150](https://github.com/bash-365/bashos/issues/150)).
