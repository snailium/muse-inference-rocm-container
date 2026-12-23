# dsh-llm-session-header

A DeepSeek Harness host plugin that attaches a **stable per-conversation session
header** to model requests routed to configured providers.

The header name is **configurable**, so one plugin serves any backend that
implements conversation-affinity routing via a request header — SMG's
`X-SMG-Routing-Key`, OpenCode's `x-opencode-session`, and others.

| | |
|---|---|
| Verified against | dsh `0.1.7-rc.2`, `0.2.0-rc.2`, `0.2.1-rc.2`, `0.2.2-rc.1` **and `0.3.0-rc.1`** (session format 4) |
| Requires | Node `^22.19 \|\| >=24`; schemastery `>=3.18.4` for the settings card |
| On older dsh | the plugin loads and injects as usual; the settings card is simply absent |

The `peerDependencies` range on `@deepseek-ai/dsh-llm` is `^0.1.7-rc.2 || >=0.2.0-rc.1 <0.4.0-0`.
**dsh enforces that range at load time**: a plugin whose requirements do not match is
skipped with `skipping profile bundle … is incompatible with dsh <version>` and does not
mount at all, so a range that stops one patch-line short breaks the plugin on a release it
would otherwise run fine on.

Nothing needed to change for 0.2.0. The `llm/stream` contract, the settings service, the
settings API controller and the client settings layer are all **byte-identical** between
0.1.7-rc.2 and 0.2.0-rc.2; only the client primitives and plugin-manager bundles moved, and the
card renders correctly on the new ones. Verified in an isolated 0.2.0 instance: the card
renders every control, a save **persists to the profile patch**, and a route added through the
card *after* activation injects its header on the next model call (checked on the wire at a
header-recording mock).

Nothing needed to change for 0.2.1 either — only the peer range, which dsh enforces. Verified
on a real 0.2.1-rc.2 instance: the plugin activates, the card renders its full form, a route
picked from the dropdown saves to the profile patch, and the header reaches the wire. Note
that `@deepseek-ai/dsh-client-ui-primitives` is no longer installed as its own package in
0.2.1 (it was in 0.2.0); the Web frontend inlines it and seeds the client module table, so a
card that `require`s it by name is unaffected.

Nothing needed to change for 0.2.2 either — only the peer range again. Verified on a real
0.2.2-rc.1 instance: same full-chain pass (activation, card render, save persists, header on
the wire). All invariants a third-party plugin keys on are unchanged between 0.2.1 and 0.2.2
(session format version, token estimation constants, compact-spec arity, pruner allowed keys,
error-string counts).

Nothing needed to change for 0.3.0 either. `@deepseek-ai/dsh-llm` is **byte-identical** between
0.2.2 and 0.3.0 and the `llm/stream` call site is unchanged, so this was a version-declaration
fix rather than a compatibility fix. Verified on a real 0.3.0-rc.1 instance: same full-chain
pass (activation, card render, save persists, live save without restart, header on the wire),
and the full test suite passes with `DSH_020` pointed at the 0.3.0 install. The other 0.3.0
changes live in packages this plugin does not touch.

`npm test` runs `tests/compat-0.2.mjs`, which pins the schema and the live-save path against a
0.2.x install when one is pointed at: `DSH_020=<prefix> npm run test:0.2`.

> **Upgrading on a pnpm-managed profile.** dsh profiles installed with pnpm enforce a
> supply-chain minimum-release-age policy, so a version published minutes ago is refused
> until it is listed in `minimumReleaseAgeExclude` in
> `~/.dsh/profiles/<profile>/pnpm-workspace.yaml`. Keep the **old** entry listed while you
> upgrade — the policy checks the versions pinned in `pnpm-lock.yaml`, so replacing it too
> early fails on the version you are leaving. Then restart the service that reads the profile.

## Why

Some LLM relays pin every request sharing the same session header value to the
same upstream backend, which keeps the prompt/KV cache warm across the turns of
one conversation. Without the header those relays either reject the request
(OpenCode returns `400 MissingSessionID`) or route each turn to an arbitrary
backend, discarding the cache every turn.

The value only has to be opaque and stable per conversation, so the plugin
reuses the DSH session id that already travels with each model call — the same
identity the official DeepSeek adapter sends as `x-deepseek-harness-session-id`.

### Why the header is injected rather than derived

A relay's alternative to an explicit key is deriving stickiness from a **prefix
hash** of the prompt. That approach **does not work for DSH**, and it was
verified experimentally rather than assumed: DSH sends a large *shared system
prompt*, so distinct sessions hash to the same value and pin to the same
backend. Extending the hashed prefix cannot fix it, because the shared preamble
*is* the hash input.

The plugin is therefore not an optimisation on top of a working router — it is
what makes per-conversation pinning work at all.

## Install

```bash
dsh plugin --profile <profile> add dsh-llm-session-header
```

Or from a local checkout:

```bash
dsh plugin --profile <profile> add /abs/path/to/dsh-llm-session-header
```

The package declares `dsh.bundle`, so `dsh plugin add` reconciles it into
`dsh.profile.bundles` automatically and it becomes a profile layer. **Restart
dsh once** for the change to take effect.

On boot you should see:

```
[llm-session-header] active for providers [opencode=x-opencode-session] with mode session-id
```

## Configuration

The row above is inserted by this package's own bundle layer with the defaults
shown. A profile customises it with an **id-targeted `config` override**, never
a second `insert`:

```yaml
- id: llm-session-header
  config:
    headerName: x-opencode-session   # default
    providers: [opencode, opencode-go]
    mode: session-id
    debug: false
```

| Field | Default | Meaning |
|---|---|---|
| `headerName` | `x-opencode-session` | Header to attach when `providers` is a list |
| `providers` | `[opencode, opencode-go]` | Which route keys get a header, and which header |
| `mode` | `session-id` | `session-id` reuses the DSH session id; `uuid` derives a process-stable uuid |
| `debug` | `false` | Log every streamed call that receives a header |
| `debugFile` | — | Append one JSON line per injected call to this path |

### `providers` accepts two shapes

**A list** — every listed route gets `headerName`:

```yaml
config:
  headerName: X-SMG-Routing-Key
  providers: [b70-smg]
```

**A map** — each route names its own header, overriding `headerName`:

```yaml
config:
  providers:
    opencode: x-opencode-session
    opencode-go: x-opencode-session
    b70-smg: X-SMG-Routing-Key
```

A list and a map cannot be mixed. The map form is how **one plugin instance
serves multiple backends with different header names**. It is also what makes
swapping the router behind a route a one-line config change:

```diff
-      b70-olla: X-Olla-Session-ID
+      b70-smg: X-SMG-Routing-Key
```

### Editing from the Web UI

The plugin ships a settings card, so the whole mapping is editable from the
Plugins page without touching YAML:

**Plugins → Installed → LLM session header → the `llm-session-header`
component → Configure.**

The card edits:

- the default header name, the value mode and the debug flag;
- the route table itself — **Add route** appends a row, each row names a route
  key and (optionally) its own header, and **Remove** drops one.

**Each route is picked from a dropdown** of the routes the deployment actually
composes, so a typo cannot silently produce a route that never matches. The list
is read from the composed configuration (the `llm-pi-ai` providers, the
`agent-default-model` route, and the `llm-*` namespaces), not hardcoded. A route
already in your config but not in that list is kept as its own option, and
**+ Custom route…** switches a row to a free-text field for anything the list
does not know about.

> **The plugin's display name is localised.** `locale/en.json` and
> `locale/zh.json` carry the title and description the Plugins page shows, so the
> bundle appears as **"LLM session header"** / **"LLM 会话路由请求头"** rather
> than as the package name. Anything keying on the package name in the UI — a
> script, a bookmarklet, a test selector — must use the localised title instead.

> **Why it lives on the row, not in the Official list.** The page's slot contract
> marks `plugins.item` as *"OCCUPIED by the official settings pages, one companion
> package per host-plane namespace; a bundle's configuration belongs in
> `plugins.bundle.config` or `plugins.row.config` instead"*. A third-party bundle
> therefore registers into **`plugins.row.config`**, keyed
> `dsh-llm-session-header#llm-session-header`, which is what puts a **Configure**
> button on the row. Our settings namespace *is* the row id, so the row is the
> right owner. (Verified on dsh 0.1.7-rc.2, 0.2.0-rc.2, 0.2.1-rc.2, 0.2.2-rc.1 and 0.3.0-rc.1, whose slot
> contracts are byte-identical.)

Leave a row's header blank to inherit the default header name. Saving writes the
whole `providers` field in one fenced revision-checked mutation, so a concurrent
edit elsewhere in the profile is rejected rather than silently overwritten.

Saves take effect **on the next model call — no restart**. Every field is
declared `.volatile()`, so the Host rewrites the live config reference in place
instead of remounting the plugin; the route table is re-resolved on each
`llm/stream` call.

### Serving OpenCode and SMG together

The map form is what the production profile actually uses — one row covering
every route, each with the header name its own backend expects:

```yaml
- id: llm-session-header
  config:
    headerName: x-opencode-session
    providers:
      opencode: x-opencode-session
      opencode-go: x-opencode-session
      opencode-go-v41: x-opencode-session
      b70-smg: X-SMG-Routing-Key
    mode: session-id
    debug: false
```

> **Note:** the `config` of a patch row **replaces wholesale** — it does not
> merge. Restate every key you want to keep, `headerName` included.

> **Do not `insert` this row from a profile patch.** The package ships its own
> `dsh.bundle` layer that already inserts the `llm-session-header` row, so a
> second `insert` at the profile layer produces a **duplicate row id and a boot
> failure**. Use the id-targeted `config` form above, exactly as shown.

### Verifying the deployed composition

```bash
dsh --profile <profile> --dump-config | grep -A11 "id: llm-session-header"
```

Expect exactly **one** row, carrying `name: dsh-llm-session-header`.

## How it works

1. **`llm/stream` waterfall** — calls whose `options.provider` is a configured
   route and which carry a `sessionId` are wrapped.
2. **AsyncLocalStorage** — the header name and value are held in an ALS store.
   The plugin wraps the downstream iterator so every pull executes inside
   `als.run(...)`, which is what makes the value visible to the code that
   eventually issues the HTTP request.
3. **`globalThis.fetch` patch** — patched once, fiber-scoped via `ctx.effect`.
   While a store is active it merges `<headerName>: <value>` into the outgoing
   request headers. An existing header of that name always wins.

On plugin stop/update/unload the listener is removed and the original `fetch`
restored.

Requests that are not routed to a configured provider, requests with no
`sessionId`, and model-discovery requests pass through untouched.

## Verifying a live deployment

The header is *injected* into an outgoing request, so a passing unit test is not
proof that a deployed router is receiving it. Check the **routing decider**, not a
counter.

SMG echoes the worker it chose on every response:

```
x-smg-routed-worker-id: http://<worker-host>:<port>
```

Send several requests carrying the **same** routing key and confirm this header
**always names the same worker**. That is stable per-key assignment — the exact
property this plugin exists to produce — and it is directly observed rather than
inferred.

- Same worker every time → stickiness works → the header was received.
- Worker varies across requests → the key is not driving assignment.

> **Do not verify with `GET <smg>/workers`' `load` field.** It is a single field
> that does not distinguish "assigned routing keys" from "in-flight requests", and
> on current builds it renders the latter — so it reads `0` whenever the gateway is
> idle, including while sticky routing is working correctly. Relying on it produces
> both false negatives and (as happened here once) false positives. See
> [docs/smg-load-field-correction.md](docs/smg-load-field-correction.md) for the
> measurement and the reasoning.

## Notes and limitations

- **Provider keys are matched case-sensitively** against `options.provider`.
  A custom route key must be listed explicitly — it is not inferred.
- **The model-listing flow (`GET <baseURL>/models`) does not receive the
  header.** It is a separate code path and is not session-scoped.
- **The plugin relies on DSH outbound LLM requests going through Node's global
  `fetch`.** If a future dsh version changes its network stack, injection stops
  (symptom: the upstream rejection returns).
- **Only one `llm/stream` listener is registered per plugin instance.** Do not
  mount two rows of this plugin with overlapping provider sets — the outer
  wrapper would win and inner configuration would be ignored. Use one row with
  the map form instead.

## Development

```bash
# Run full test suite
npm test

# Build client bundle from src/client/
npm run build:client
```

| Layer | File | What it proves |
|---|---|---|
| Unit | `tests/test.mjs` | Config resolution, value modes, fetch injection, stream wrapping, BoundedMap, and schema/locale metadata |
| Config updates | `tests/config-update.test.mjs` | A live save reaches a running instance through volatile references |
| Integration | `tests/integration.mjs` | Real `fetch` patch + **real HTTP** to a local mock; per-route headers |
| Slot contract | `tests/slot-contract.mjs` | Verifies `plugins.row.config` registration and contract compliance |
| Coexistence | `tests/coexistence.mjs` | Byte-parity with the original, and both mounted together |

### Client Bundle Architecture (`src/client/`)

The client settings card is modularized under `src/client/`:
- `constants.js`: Slot keys (`PACKAGE`, `ENTRY_ID`), modes, default headers, and styles.
- `locales.js`: Localization dictionaries (`en`, `zh`).
- `store.js`: Minimal zustand-compatible state store (`createLocalStore`).
- `controller.js`: Draft management and revision-checked save mutation (`CardController`).
- `card.js`: Presentational React components (`LlmSessionHeaderCard`).
- `lifecycle.js`: Plugin lifecycle hook and `plugins.row.config` slot registration (`apply`).

To build the client bundle into `lib/client.js`, run `npm run build:client`.

> **`lib/client.js` is a committed build artifact.** The browser only ever loads
> that file, so editing `src/client/` without rebuilding ships a stale card —
> and nothing fails: the bundle still parses and the tests still pass, because
> they exercise whatever is committed. `tests/client-bundle.test.mjs` loads the
> built bundle through a stub module loader (so a broken concatenation is caught
> rather than assumed), and CI **and** the publish workflow both rebuild and
> `git diff --exit-code lib/client.js`, so drift fails the build instead of
> reaching npm.

### Settings Page Row Metadata

Row title and description shown on DSH's Plugins list page are resolved by `@deepseek-ai/dsh-app-boot` from `locale/en.json` and `locale/zh.json`:
- English: `LLM session header`
- Chinese: `LLM 会话路由请求头`

### Settings page artwork and detail document

Both are dsh-native and need no client code of our own — they are read from the
package, not rendered by the card.

**The icon.** The manifest declares one top-level field:

```json
"icon": "./assets/plugin-icon.svg"
```

dsh reads it relative to the manifest's directory, turns the image into a data
URL, and shows it in three places: the row on the Plugins list, the header of
the detail page, and each component row. The image is rendered, never parsed as
markup, so it must be self-contained. `assets/` is in `files`, because a file
that npm does not ship cannot be read. Supported formats are SVG, PNG, JPEG and
WebP up to 256 KiB; without this field dsh falls back to its default artwork
for third-party bundles. `tests/test.mjs` pins the declaration, the `files`
entry, the size bound and the absence of external references.

**The detail document** is the Markdown shown below the plugin's title. dsh
picks the first that exists:

1. the `meta.detail` path in `locale/<language>.json` (a `/`-separated path
   relative to the package root, ending in `.md`; the language chain falls back
   to `en`),
2. the package's own `README.md`,
3. for a plugin-index entry only, the README of the package's repository.

We do not set `meta.detail`, so this page shows `README.md` as-is, including
its tables, code fences and inline code. That is the same mechanism
`dsh-mobile` uses. A curated `meta.detail` document is the escape hatch if the
developer-facing README ever needs to differ from what a user should read first.

The integration test boots the plugin, patches `fetch`, drives a real HTTP
request through a local mock, and asserts per-route header routing. It covers
the shipping `b70-smg` route by name, plus `x-opencode-session` parity.

To render the settings card in a throwaway instance (never production), see the
workspace skill `.dsh/skills/dsh-plugin-settings-card/`; it provisions an
isolated `DSH_HOME`, a prefix with its own dsh, and a mock provider.

> **Never point a test at production DSH.** Use an isolated `DSH_HOME` under a
> **durable** path (not `/tmp`, which can be swept between commands), and set it
> in the *same* shell invocation as the command:
>
> ```bash
> ISO=~/dsh-build/iso-home
> DSH_HOME="$ISO" dsh plugin --profile boot-test add /abs/path/to/this/plugin
> ```
>
> If the variable is lost, `DSH_HOME` silently falls back to `~/.dsh` and the
> command writes to the production profile. Verify isolation afterwards.

## Credits

Derived from [dsh-opencode-session](https://github.com/nobu121/dsh-opencode-session)
by nobu121 (MIT), generalised from a hardcoded header to a configurable one.

## License

MIT
