# Generated IRremoteESP8266 AC encoders

The AC detail-screen **AC protocol / model** selector covers all **66 identifiers** advertised by
IRremoteESP8266's common AC API at commit
`1e2f0f3ef0a93cbf2a8ddb2e95130f8f4c584b3f`, with **91 protocol/model combinations**.
It also offers **4 experimental choices** captured from open upstream pull requests
(see [Experimental encoders from open upstream PRs](#experimental-encoders-from-open-upstream-prs))
and **10 experimental Samsung/Daewoo remotes** captured from IRext
(see [Experimental IRext remotes](#experimental-irext-remotes)).
The selector contains these 105 generated variants plus **Learn AC states**.
The former standalone protocol choices have been retired. Existing saved values
map to the closest generated variant on startup. Matching captured waveforms does
not establish compatibility with a particular physical AC or TS1201 firmware.

## Select a protocol and remote model

1. Create an AC child and open its device screen.
2. Select one **AC protocol / model** option. Variant identifiers appear in the
   option label, for example `LG2 2: AKB75215403`.
3. Use power, mode, the single temperature slider, fan and supported swing controls.

Selecting **Learn AC states** enables the separate learning controls; selecting
a complete protocol/model hides them. The selector capability must be registered
with `capabilities/register-tv-ui.ps1` before packaging. Model numbers are upstream
enum values, not numbers printed on the indoor unit. When the upstream model list
has a single entry, the selector shows the protocol without a variant suffix.
The 6711A90006C remote is not an upstream LG model; the family name alone does
not confirm its compatibility. Exact-state learning remains available.

## Supported controls and boundaries

The generated input domain is integer Celsius temperatures 10–32, five common
modes, four fan settings, power on/off, and off/automatic swing on each axis.
The UI advertises each model's normalized modes, temperature range and effective
swing axes. Native setters retain their restrictions: for example, fan or auto
modes can force particular fan speeds or temperatures. Returned desired state
reflects those normalized settings. Unsupported modes/models/swing fail before
sending. Fahrenheit display converts to integer Celsius as before.

Timers, clock, fixed vane positions, half-degree settings, quiet/turbo/economy,
light, sleep and other optional controls are outside this domain. Optional
features use upstream defaults with booleans disabled and timers unset.
This catalog does not implement every low-level AC format or every appliance
model mentioned anywhere in IRremoteESP8266. Raw-only formats such as additional
Carrier variants, Daikin200, Kelon168, Sanyo152 and TCL96 lack common-state
setters upstream and still need independently established state mappings.

Toggle formats compare against the last **completed** transfer for the same
protocol/model. A failed transfer does not advance this baseline. A new child or
changed protocol/model starts with an assumed off/no-swing state. IR provides no
feedback: using the original remote, a power failure, or a transfer that reached
the appliance despite a missing acknowledgment can desynchronize that assumption.
The switch reports commanded state, not measured AC power.

Some native idle gaps exceed the blaster format's 16-bit duration. These are
represented exactly as 65,535 µs idle plus a zero-duration mark and the remaining
idle; all other zero durations are rejected. This preserves software waveforms,
but zero-mark continuation behavior needs a check on the physical blaster.

## How the port works

`tools/ac_catalog/generate.py` builds a temporary native executable from the
pinned upstream source. Its instrumentation captures the actual transmitters'
carrier and pulse durations after applying the common AC setters. It captures
all input combinations, including previous power/swing for toggle protocols.
Each output duration is reduced to a shared decision graph. The hub evaluates
those graphs in Lua; no Arduino runtime, C++ executable or network service is
required. Model data loads on demand, with a four-model cache.

YORK is listed by upstream `isProtocolSupported` but has no `sendAc` case in this
revision. Its adapter calls the native York setters/transmitter and documented
raw power/swing fields. This is separately identified experimental behavior.
Mirage's class is inside upstream's decoder compile guard, so the capture build
also enables `DECODE_MIRAGE`. Neither workaround changes upstream frame coding.

The capture zeroes the stack before each state. Upstream
`IRHitachiAc296::stateReset` leaves byte 25 partly uninitialized, so earlier
captures inherited a stray fan bit (byte 25 bit 7) from previous calls. That
made the Hitachi AC296 encoder look swing-dependent and set an invalid fan code
in nearly every state. The scrubbed capture sends 0 there, matching upstream's
real-remote test frame (`0x57` for Auto/Auto), and no longer offers swing.

## Experimental encoders from open upstream PRs

Upstream `master` was still at the pinned commit when these were added
(2026-12-25), so new protocols exist only as open pull requests. Each PR in
`tools/ac_catalog/pr_sources.json` is merged **alone** onto the pinned commit,
captured with the same adapter, and verified like the base catalog. Selector
labels end in `[exp. @author]` (Korean: `[실험 @author]`), and
`src/ac/catalog_index.lua` marks those models `experimental=true`.

| Choice | Upstream PR | Author | Head |
| --- | --- | --- | --- |
| `DAIKIN200` | [#2300](https://github.com/crankyoldgit/IRremoteESP8266/pull/2300) Daikin 200-bit | @Saitejjampula | `bfe4a1a` |
| `ISLANDAIRE_AC` | [#2297](https://github.com/crankyoldgit/IRremoteESP8266/pull/2297) Islandaire PTAC | @ipopov | `20a92ac` |
| `BLUESTAR` | [#2301](https://github.com/crankyoldgit/IRremoteESP8266/pull/2301) Blue Star (non-Heavy) | @Yureien | `d50a414` |
| `GREE 4: YAPOFB14` | [#2298](https://github.com/crankyoldgit/IRremoteESP8266/pull/2298) Gree YAPOFB14 128-bit | @shirok1 | `f089c7c` |

Inclusion criteria: the PR adds an `IRac::sendAc` common-state case, merges
cleanly onto the pinned commit, and has upstream unit tests (or passing CI).
Excluded at this time:

- No common-state API: #2305 (Kelon168 swing/economy), #2265
  (Mitsubishi Heavy 64, changes requested), #2288 (Blomberg, failing CI, class only).
- No change to state framing: #2308 (Kelvinator model note) and #2068 (Bosch float temperature).
- Stale and conflicting with the pinned commit: #2131 (Electrolux EACM), #2113 (Funiki),
  #2030 (Fujitsu 264) and #2195 (Delonghi N*). They can be added after a rebase.

PR code is unreviewed and may change or be rejected; a merged-tree hash in
`pr_sources.json` makes regeneration fail if a PR head changes. Within a PR
only the listed protocol/model is captured, so pinned choices (for example
GREE models 1–3) never change. Drop an entry when upstream merges or rejects
its PR: the next `generate_pr.py` run removes that PR's models and Lua files. Reproduce the PR captures after the base catalog, using the same work
directory and a git clone of upstream:

```sh
python tools/ac_catalog/generate_pr.py --repo /path/to/IRremoteESP8266-clone --work /path/to/scratch
```

## Experimental IRext remotes

[IRext](https://github.com/irext/core) (MIT) stores one parameter file per
remote and builds full-state frames with a C decoder.
`tools/ac_catalog/generate_irext.py` builds that decoder with
`irext_capture.c`, captures every common state for the remotes in
`tools/ac_catalog/irext_sources.json`, and reduces them to the same Lua graphs.
`verify.py` checks them like every other model.

| Selector label | IRext remote file | Modes | Setpoint (cool) | Fan |
| --- | --- | --- | --- | --- |
| `Samsung #2807` / `Daewoo #2807` | `irda_new_ac_2807.bin` (shared by both brands) | all five | 16–30 °C | 4 speeds |
| `Samsung #3237` | `irda_new_ac_3237.bin` | all five | 19–30 °C | 4 speeds |
| `Samsung #7202` | `irda_new_ac_7202.bin` | cool, heat, dry | 16–30 °C | 4 speeds |
| `Samsung #10007` | `irda_new_ac_10007.bin` | cool, heat | 18–30 °C | auto only |
| `Samsung #11842` | `irda_new_ac_11842.bin` | all five | 16–30 °C | 4 speeds |
| `Samsung #25096` | `irda_new_ac_25096.bin` | all five | 16–30 °C | 4 speeds |
| `Daewoo #3022` | `irda_new_ac_3022.bin` | all five | 16–30 °C | 4 speeds |
| `Daewoo #3327` | `irda_new_ac_3327.bin` | all five | 18–30 °C | 4 speeds |
| `Daewoo #11272` | `irda_new_ac_11272.bin` | all five | 17–30 °C | 4 speeds |

Labels end in `[exp. IRext]` (Korean `[실험 IRext]`); the model number is the
IRext remote number. These remotes were chosen because their frames match no
frame shape in the IRremoteESP8266 catalog. Disabled IRext entries (4872) and
LG remotes, which overlap the catalog's LG 28-bit family, are excluded.

Boundaries:

- Modes, setpoint ranges and fan speeds come from IRext's own capability report
  for each remote file (`get_supported_mode`, `get_temperature_range`,
  `get_supported_wind_speed`). IRext silently keeps default bits for forbidden
  values, so the generator also requires every advertised setpoint and fan speed
  to produce a distinct frame, and fails otherwise.
- Per-mode limits are normalized like IRremoteESP8266's setters. A setpoint
  outside a mode's range is clamped, and a forbidden fan speed becomes the nearest
  allowed one (for example Fan mode often has no auto speed). The hub reports the
  normalized state. Modes that ignore temperature or fan speed report the request
  unchanged or auto. Power off works from any mode.
- Turning the unit on sends IRext's Power-key frame. Changes while it is on send
  the Mode-key frame, which carries the full state. Off sends the Power-key frame.
- IRext's swing is key-driven, so these choices offer no swing control.
- The carrier is fixed at 38 kHz because IRext does not model the carrier.
- Unlike IRremoteESP8266, IRext has no unit tests comparing frames to real
  remotes, so treat these as unconfirmed until tested on hardware.

```sh
python tools/ac_catalog/generate_irext.py --core /path/to/irext-core \
    --binaries /path/to/irext-binaries_20260929 --work /path/to/scratch --cc gcc
```

## Reproduce

Use an unmodified source archive for the pinned commit, Python with NumPy, and
a C++11 compiler. `zig c++` (pip package `ziglang`) reproduces the shipped
tables byte for byte on Windows. Source hashes are checked before either build or capture.

```sh
python tools/ac_catalog/generate.py --upstream /path/to/IRremoteESP8266 --work /path/to/scratch
python tools/ac_catalog/verify.py --work /path/to/scratch
lua tests/ac_catalog.lua
```

The second command requires `lupa` with Lua 5.3. Generation checks every decision
graph output against its captured matrix. The verifier independently runs the
shipped Lua encoder for every captured input and compares every carrier/duration.
`manifest.json` records the upstream revision, model coverage, state counts and
SHA-256 of each native capture. `--resume` reuses existing capture metadata; use
a fresh scratch directory when changing the generator or capture instrumentation.

`tests/edge_zigbee_sdk.lua` serializes complete on/off chunk transfers through
the official SmartThings SDK for all 105 generated protocol/model choices.
`tests/gui_sdk.lua` checks completed-transfer persistence and timeout behavior.
These software checks do not confirm physical reception.

The initial catalog generation recorded **518,880 states** and **143,568,912
timing values**. An earlier source revision passed 16 repository check scripts
and produced a local SmartThings CLI package of about 133 KiB. This is historical
baseline information only; it is not evidence that the current checkout's tests
pass or that its package fits SmartThings' 655,360-byte limit. Run the current
checks and measure the package built from the exact release commit, as described
in the [public release checklist](public-release.md).

Generated tables and the capture/runtime port are LGPL-2.1-only. See the
[upstream license](../tools/ac_catalog/LICENSE.IRremoteESP8266.txt) and
[copyright notices](../tools/ac_catalog/NOTICE.IRremoteESP8266.txt). The generator,
capture adapter and editable Lua output are included for modification/rebuilding.
