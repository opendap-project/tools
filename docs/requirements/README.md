# Tools requirements

Requirements TK-001, TK-009, TK-010 and TK-011 in [cli](https://github.com/opendap-project/host/blob/main/cli/docs/requirements/README.md) apply to every folder of this root.

The requirements of the former toolkit repositories, gathered here (HL-71). Their TK IDs are legacy: never renumbered and never extended; new TK requirements are the host CLI's.

## Hardware (electronics, mechanical, parts, sim)

| ID | Requirement | Priority | Status |
|---|---|---|---|
| TK-014 | Product-side 3D animations and interactive previews that do not need Blender may be standalone HTML documents using libraries such as three.js or anime.js. | should | Confirmed |
| TK-015 | Product presentation videos may be produced from the standalone HTML previews: captured frame by frame with Playwright and assembled with ffmpeg. | should | Confirmed |

- Video capture must be deterministic: the page's clock is stepped frame by frame (three.js clock, anime.js `seek`, a controlled `requestAnimationFrame`) instead of recording in real time, so every frame is exact regardless of host speed.

## Verification (measure)

| ID | Requirement | Priority | Status |
|---|---|---|---|
| TK-012 | Verification shall rely on simulations and on samples captured from sessions, on the virtual T1 now and on physical prototypes later. Dedicated lab instruments are not assumed. | must | Confirmed |
| TK-013 | The verification method in [`workspace/docs/specs/verification.md`](../../workspace/docs/specs/verification.md) is approved, without lab instruments. | must | Confirmed |
| TK-016 | Every release shall pass scale tests on the virtual T1 and on hardware: synthetic libraries well beyond the largest real ones (for example 500,000 tracks), long playlists and large files, with browse, search, scan and start-up times measured against fixed budgets. | must | Confirmed |
| TK-017 | Every release shall pass endurance tests: days of continuous playback and UI use without a restart, tracking memory, file descriptors, CPU and response times, failing on any upward trend. | must | Confirmed |

- TK-012, TK-013 — audio without instruments: bit-perfect is a property of the digital stream, so it is verified by comparing captured bits. (1) Virtual T1: `snd-aloop` capture of the playback engine output, with negative controls. (2) Prototype: a passive tap of the I2S/DSD lines at test pads, captured by the board's RP2350 (PIO) and streamed to the host; a passive listener is not in the data path. (3) Analog output: recordings with a consumer USB audio interface, or with the recorder HAT's ADC, for relative measurements and regressions, not calibrated figures.

## Image and host setup

No requirements of their own yet. Context for image: [RFC 0008](https://github.com/opendap-project/rfcs/blob/main/text/0008-repository-restructure.md), which moved those tools here from blackbird-os `build/` and system `scripts/`.

## Accepted RFCs applied here

- [RFC 0003](https://github.com/opendap-project/rfcs/blob/main/text/0003-blackbird-os.md): the tools name the operating system Blackbird OS (`env/Brewfile`, `env/setup.sh`, the component export contract).
- [RFC 0005](https://github.com/opendap-project/rfcs/blob/main/text/0005-blackbird-ui.md): links to the design system point to Blackbird UI, the `blackbird` root's `ui/` folder.
- [RFC 0006](https://github.com/opendap-project/rfcs/blob/main/text/0006-development-workflow.md): the [development workflow guide](../../env/docs/guides/maintainers/development-workflow.md) states it; `env/Brewfile` installs `zig` and `lima`, `env/setup.sh` installs `cargo-zigbuild`.
- [RFC 0007](https://github.com/opendap-project/rfcs/blob/main/text/0007-virtual-devices.md): the development workflow guide runs software on the virtual devices of the `blackbird` root's `emulator/` folder, as runtimes.
- [RFC 0012](https://github.com/opendap-project/rfcs/blob/main/text/0012-composer-and-os-shell.md): the development workflow guide names the composer; no tool or document here uses the former `odap-shell` name.
