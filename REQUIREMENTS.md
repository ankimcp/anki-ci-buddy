# anki-ci-buddy — Technical Requirements

Implementation spec for a small Anki add-on that (A) **locks the GUI** of a hosted / CI
Anki instance and (B) **forces managed-environment config** the locked GUI can no longer
reach (collection LaTeX rendering, sibling add-on UI). Written for an implementing agent.
Target: **PyPI `aqt` 26.11 (the headless-anki image pin), Python 3.12+**; verified
Anki versions are the exact-match matrix `SUPPORTED_ANKI_VERSIONS` in `core.py`. Line
numbers below are guidance, not contracts — resolve symbols by name.

> **Sync credentials: ci-buddy never touches them.** The former Part B
> (credential provisioning) was **removed in v1** — see [Part B](#part-b--sync-credentials-removed-in-v1)
> for the replacement posture (manual AnkiWeb login over VNC, persisted on the PVC).

The add-on is **service-context software** (not the general-purpose AnkiMCP add-on), so
service-branded messaging like *"Managed environment — locked"* is acceptable here. Keep
brand strings in one constant.

---

## 1. Goal & scope

`anki-ci-buddy` is **one add-on with two independent, config-gated modules**:

- **`locks.py`** — make Anki a locked appliance (no add-on install/remove/config, no
  Preferences, no app upgrade), while collection editing, Note Types, and self-service
  profile management (switch / add / rename / delete — v0.7.0, Seam 9 locks the
  profile-manager's dangerous buttons) stay fully usable. The Decks screen's Get
  Shared / Import File buttons are removed (v0.9.0, Seam 11); Create Deck stays.
- **`provisioners.py`** — force managed-environment config the locked GUI can't reach:
  the collection's `RENDER_LATEX` flag, and the sibling AnkiMCP add-on's UI-surface
  config keys. `provisioners.py` MUST NOT import `locks.py` (keep the two concerns
  decoupled).

**In scope:** the GUI lock; the collection/sibling config provisioners.

**Out of scope (other repos — do NOT build here):**
- **Sync execution.** The **AnkiMCP server add-on** owns all sync via an async job model
  (`sync()` → `job_id` → poll → `resolve`).
- **Sync credentials, in any form.** Removed in v1 (see Part B): the user logs into
  AnkiWeb manually over VNC; no component mints, delivers, or injects an hkey.
- Provisioning dashboards, persistent-volume durability, VNC plumbing.

---

# Part A — GUI Lock

## A.2. Mechanism — software shim, NOT filesystem perms

Implement the lock with **public `aqt` GUI hooks + a `writeConfig` monkeypatch** — the
same technique NixOS's injected lock add-on uses. It is the only correct approach here:

1. PyPI `aqt` has **no `ANKI_ADDONS` env-var patch** (nixpkgs-only), so the Nix injection
   path is unavailable.
2. A read-only add-ons dir does **not** disable any control — buttons stay clickable and
   throw `OSError` → warning dialog. It also breaks add-ons' own runtime writes (§C.1).
   Genuinely *disabled* controls require the hook approach.

Hooks used exist and are stable across 25.x (no renames observed): `main_window_did_init`,
`dialog_manager_did_open_dialog`, `addons_dialog_will_show`, `top_toolbar_did_init_links`.

## A.3. What to lock — ranked seams (implement in this order)

Prefer disabling the **menu action** over disabling a shown dialog: nothing gets
constructed, no visible flash, and `mw.form` action names (`_aqt/forms/main_qt6.py`) are
stable across versions.

### Seam 1 (primary): disable menu actions on `main_window_did_init`

| Action attr on `mw.form`      | Menu item                | Lock? |
|-------------------------------|--------------------------|-------|
| `actionPreferences`           | Tools → Preferences      | YES   |
| `actionAdd_ons`               | Tools → Add-ons          | YES   |
| `actionSwitchProfile`         | File → Switch Profile    | **NO — keep enabled** (multi-profile support, v0.7.0; the profile-manager screen it opens is locked down per-button instead) |
| `actionNoteTypes`             | Tools → Manage Note Types | **NO — keep enabled** |

Default to `setVisible(False)` (item disappears); `setEnabled(False)` (greyed-visible) is
a config choice (§4, `hide_vs_disable`). Re-apply on `profile_did_open` **only if** you
empirically observe another add-on re-enabling them — don't add it speculatively.

### Seam 2 (belt-and-suspenders): `dialog_manager_did_open_dialog`, filtered
Catches *programmatic* opens that bypass the menu. `setEnabled(False)` **only** for:

```
name in {"Preferences", "AddonsDialog"}
```

> ⚠️ **CRITICAL — never run this handler unfiltered.** The same DialogManager registry
> also serves `AddCards`, `Browser`, `EditCurrent`, `FilteredDeckConfigDialog`,
> `DeckStats`. An unfiltered `setEnabled(False)` would break the collection-editing UI we
> must keep working. Match exact names only. (Fires *after* `show()` → brief flash;
> acceptable as a secondary guard — Seam 1 prevents the normal path.)

### Seam 3: `addons_dialog_will_show` → `dialog.setEnabled(False)`
Greys the entire Add-ons dialog before it shows. Optionally set the window title to the
`managed_by_label`. This is the exact seam NixOS uses.

### Seam 4: neuter add-on config persistence — override `writeConfig`
Replace `mw.addonManager.writeConfig` with a **wrap-and-delegate** shim that does **not**
call through (silently drops writes; optionally logs). Save the original reference.
`mw.addonManager` exists early, so install at add-on import or in the init hook.

> Config + enabled/disabled state persist to `<addons21>/<module>/meta.json` via
> `writeConfig → writeAddonMeta`. Blocking it makes config changes non-durable without
> touching the filesystem.
>
> **Do not neuter ci-buddy's / other add-ons' ability to *read* their own config**, and
> ensure ci-buddy reads its own config *before* the shim would interfere (it only
> blocks writes, so reads are fine — but read early to be safe).

### Seam 5 (config-gated): sync surfaces
Sync is **not** a menu item. For a fully deterministic, operator-driven-only sync setup,
the add-on can strip the top-toolbar sync link via `top_toolbar_did_init_links` (filter
the link whose id is `sync`) and disable native auto-sync (in-memory `autoSync` flag).

> **Hosted defaults (platform decision 14 — supersedes the earlier "hosted → true"
> guidance):** the hosted pod behaves like a regular Anki desktop device, with the sync
> link visible and native auto-sync **ON** — so `strip_sync_link` /
> `disable_native_auto_sync` stay `false` in the hosted config too. The toolbar sync
> link is also the user's AnkiWeb **login surface** (Part B): clicking Sync while logged
> out opens Anki's stock sync-login prompt over VNC.

### Seam 10 (config-gated, v0.8.0): unsupported-Anki warning — a warning, NOT a gate
ci-buddy ships baked next to a pinned `aqt`, and every seam above is fail-open — so an
unverified Anki degrades silently. On a version not in the hardcoded
`SUPPORTED_ANKI_VERSIONS` matrix (`core.py`, exact `anki.buildinfo.version` strings;
zero-padded month — PyPI `anki==26.5` declares `'26.05'`, `anki==26.9` declares `'26.09'`),
ci-buddy prints a loud multi-line stderr warning (greppable marker
`CI_BUDDY_UNSUPPORTED_ANKI`) and shows a red bold banner in the deck browser plus a
persistent toolbar badge. Anki still starts and all seams still apply. Operator workflow:
verify the seams on the new Anki, add its version string to the matrix, release a new
ci-buddy. Gated by `warn_unsupported_anki` (§4).

### Seam 11 (config-gated, v0.9.0): deck-browser bottom-bar buttons
Remove **Get Decks** ("Get Shared" before Anki 26.11) and **Import File** from the main
Decks screen's bottom bar; **Create Deck** stays. aqt builds that bar from the class
attribute `aqt.deckbrowser.DeckBrowser.drawLinks` (`[shortcut, cmd, label]` entries,
commands `shared` / `create` / `import`; verified against aqt 26.8.1–26.11) and exposes no hook
for it, so ci-buddy replaces it at add-on load time with a copy filtered by **command**
(labels are translated). Load time, not a hook: the patch must be in place before the
first `_drawButtons` call, and a load-time patch has no dependency on hook ordering.
Gated by `lock_deck_browser_get_shared` / `lock_deck_browser_import` (§4). The Import
File button calls `mw.onImport()`, the same dialog File → Import opens; the File-menu
item stays under its own key (`lock_import`), so **both** `lock_import` and
`lock_deck_browser_import` are needed to remove the menu and button entry points to that
dialog. Drag-and-drop of a file onto the Decks screen (`MainWebView.dropEvent`) is not
covered by either key.

### Seam 12 (config-gated, v0.10.0): profile-picker auto-reopen
On the hosted appliance the AnkiMCP add-on's HTTP server runs only while a profile is
open; closing a profile (File → Switch Profile) stops it and nothing restarts it until
a profile opens again, so a user who leaves the picker showing locks themselves out of
MCP until a pod restart (anki-mcp-saas#73). Decision (2026-10-20): when the picker has
been showing for N seconds with no profile open, reopen the selected profile — the one
that was open before unless the user moved the selection — as if **Open** were clicked;
no Switch Profile lockout, no liveness probe. Decision (2026-10-28, v0.11.0): a **hard
deadline with a visible countdown** — a `QProgressBar` at the bottom of the picker
starts full the moment the picker shows and drains to zero over N; nothing resets it;
at zero any open modal (Add / Rename / Delete confirmation / warning) is **rejected**
(a cancelled prompt makes aqt's handlers return early, touching nothing) and the
profile reopened. Mechanism: a wrap of `mw.showProfileManager` (Seam 9's wrap point;
aqt moves state before building the form, so `state_did_change` is too early for the
bar) appends the bar to `profileForm.verticalLayout_3` and starts a 1 s tick `QTimer`;
a tick outside the `profileManager` state stops it; at zero, reject the modal, then
`mw.onOpenProfile()` on the next event-loop turn (verified identical across aqt
26.8.1–26.11). Every showing restarts from full, so a failed open retries once per N,
never in a tight loop. Gated by `auto_reopen_profile_after_s` (§4; default 60 since
v0.10.1, `0` disables). Coupled to the hosted operator's readiness probe: the MCP port
is down from profile close until the reopen finishes, so the operator's readiness
window (period × failureThreshold; 90 s, operator ≥ 0.12.1) must stay longer than
this delay plus profile-load time, or the pod flips NotReady mid-switch and the
dashboard hides the VNC viewer. Change both together.

### Borderline actions — config-gated (default = locked)
Destructive (can replace/destroy the whole collection): `actionImport` (File → Import),
`action_open_backup` (File → Open Backup) → default **LOCK**. Low-risk maintenance:
`actionFullDatabaseCheck` (Check Database), Check Media → default **UNLOCKED**, toggle
exposed.

## A.4. Must stay enabled (never disable)
Add, Browse, Study/Review, Decks, Stats, per-deck options, Undo/Redo, and **Manage Note
Types** (explicit product decision — users edit templates/CSS). If unsure whether a
dialog name is safe to touch, do nothing rather than risk breaking Add/Browse.

---

# Part B — Sync credentials: REMOVED in v1

**Platform decision (2026-07): the hosted platform's GUI credential channel is removed
from v1.** Earlier revisions of this spec defined a full credential-provisioning channel
here (§B.1–§B.8: hkey minting control-plane-side, a mounted
`/run/ankimcp/sync-credentials.json` file contract with monotonic `serial`, injection via
`mw.pm.set_sync_key`, an endpoint allowlist, clear-key-on-close, fingerprint-only
logging). **All of it is deleted** — the lifecycle service no longer performs the
password→hkey exchange, no per-user sync-credentials k8s Secret is written or mounted,
and ci-buddy never touches sync credentials. The old §B.x numbers are retained here only
so cross-references in other docs resolve to this notice.

**The replacement posture:**

- The user logs into AnkiWeb **manually inside Anki, over the VNC remote desktop** —
  Anki's stock sync-login prompt (e.g. from the toolbar Sync button) is the login
  surface. Preferences stays locked (Part A).
- The login persists in `prefs21.db` on the **per-user persistent volume** across pod
  restarts and scale-to-zero sleep — **exactly like desktop Anki**. There is deliberately
  **no clear-on-close**: a retained clear-key hook would silently log the user out on
  every profile close.
- The login is wiped only when the **instance (and its PVC) is deleted**.
- `prefs21.db` at rest on the PVC therefore carries the user's AnkiWeb sync key, exactly
  as on any desktop install. Treat the volume as secret-grade — it already holds the full
  collection, so this adds no new custody class.
- **ci-buddy must not read, write, log, or clear any sync credential.** No password, no
  hkey, and no k8s credential ever enters the add-on.
- Cross-repo note (kept from old §B.7): the AnkiMCP sync job builds `SyncAuth` fresh per
  run from `mw.pm.sync_auth()`, so a re-login over VNC is picked up by the next sync
  with no restart.

---

## 4. Config surface (`config.json`)

Every behavior is individually toggleable. Proposed **add-on defaults** (conservative —
they are also the hosted defaults; the hosted image no longer flips any sync option,
platform decision 14):

```json
{
  "managed_by_label": "Managed environment — settings are locked",
  "hide_vs_disable": "hide",

  "lock_preferences": true,
  "lock_addons": true,
  "lock_addon_config_writes": true,
  "lock_profile_switch": false,
  "lock_note_types": false,
  "lock_import": true,
  "lock_export": true,
  "lock_create_backup": true,
  "lock_open_backup": true,
  "lock_exit": true,
  "lock_database_check": false,
  "lock_file_menu": false,
  "lock_profile_manager_open_backup": true,
  "lock_profile_manager_quit": true,
  "lock_profile_manager_downgrade": true,
  "lock_deck_browser_get_shared": true,
  "lock_deck_browser_import": true,
  "auto_reopen_profile_after_s": 60,
  "strip_sync_link": false,
  "disable_native_auto_sync": false,
  "warn_unsupported_anki": true
}
```

- `hide_vs_disable`: `"hide"` → `setVisible(False)`; `"disable"` → `setEnabled(False)`.
- Unknown/typo keys → `print()` a warning (visible in container logs), never crash.
  Retired keys (`RETIRED_CONFIG_KEYS` in `core.py`, currently `lock_upgrade_downgrade`)
  are ignored without a warning, so deployed configs that still carry them stay quiet.

## 5. Non-goals / guardrails
- Do **not** disable any collection-editing surface (§A.4). When in doubt, do nothing.
- Do **not** implement filesystem read-only locking here (§A.2, §C.1).
- Do **not** touch sync credentials (Part B), hardcode a dashboard URL, drive sync, or
  reach the k8s API. ci-buddy calls Anki APIs — nothing more.
- **Fail open for the collection, closed for settings:** any exception in a lock or
  provisioner handler must be caught and logged, never crash startup or block the
  collection.

## C. Interaction with headless-anki / the operator (deployment constraints)
The implementing agent should surface these to the operator / headless-anki repos; they
are *their* responsibility but ci-buddy's correctness depends on them:

1. **Why the shim, not FS perms (§A.2):** Anki writes inside the add-on dir at runtime —
   config → `<addons21>/<module>/meta.json`; add-ons keep `user_files/` *inside* their own
   dir (the AnkiMCP add-on writes `user_files/credentials.json`, `user_files/ankimcp.log`).
   A blanket read-only `addons21` mount breaks these and first-run `meta.json` creation.
2. **Credential delivery: REMOVED in v1** (see Part B). There is no sync-credentials
   Secret, no mount, and no Secret-watching sidecar — AnkiWeb login happens manually over
   VNC and persists on the PVC. ci-buddy holds **no** k8s creds.
3. **Durability — `preStop` sync is NOT a safety net.** A `preStop` MCP sync is bounded by
   `terminationGracePeriodSeconds` (media-heavy syncs can be SIGKILLed mid-flight) and
   never runs on OOM/eviction/node-loss. An ungraceful pod death loses everything since
   the last sync. The **real** safety net is `/data` on a **per-user persistent volume**
   (and/or periodic syncs); `preStop` sync is best-effort polish on top.
4. Profile-level state (`prefs21.db`) lives outside the add-ons dir, on the PVC. After the
   user's manual AnkiWeb login it carries their sync key at rest (Part B) — treat that
   volume as secret-grade (it already holds the full collection).

## 6. Add-on structure
Tiny, dependency-free (stdlib + `aqt`/`anki` only — no vendoring, no `user_files`).

```
ci_buddy/
├── __init__.py        # entry: register hooks, install writeConfig shim
├── locks.py           # GUI lock (Part A) — must NOT import provisioners
├── provisioners.py    # collection + sibling add-on config coercion — must NOT import locks
├── config.json        # defaults (§4)
├── config.md          # human-readable config docs
└── manifest.json      # {"package": "ci_buddy", "name": "...", ...}
```

- **Relative imports only** (AnkiWeb installs use the numeric add-on id as the folder
  name; absolute imports break).
- **Load order is alphabetical by folder name.** If another baked add-on re-enables a
  locked action, ensure `ci_buddy` sorts after it (or re-apply on `profile_did_open`).
- Pure-logic helpers (config parsing, the action allow/deny map, the sibling-config
  plan) should be plain functions with **no `aqt` import** so they're
  unit-testable directly.

## 7. Packaging & CI
- `package.sh` / `make package`: zip `ci_buddy/` (with `manifest.json` at root) into
  `ci_buddy.ankiaddon`. No wheels, no vendor step.
- Deliverable for headless-anki: the `.ankiaddon` or the raw `ci_buddy/` dir to drop into
  `/data/addons21/ci_buddy/`.
- CI (GitHub Actions): build the package + run tests (§8). Mirror the AnkiMCP repo's CI
  conventions where reasonable.

## 8. Testing
Pure-GUI locking is hard to unit-test without a running Anki → lean on an **E2E test in
headless-anki over VNC**, asserting:

**Lock:**
1. `mw.form.actionPreferences.isVisible()` (or `.isEnabled()`) is `False`; same for
   Add-ons. Switch Profile stays **visible** (multi-profile support, v0.7.0), while the
   profile-manager screen's Open Backup / Quit / Downgrade buttons are locked.
2. `aqt.dialogs.open("Preferences", mw)` → dialog `not isEnabled()`; `open("AddonsDialog",
   mw)` likewise.
3. **Regression guard:** `open("AddCards", mw)` and `open("Browser", mw)` produce
   **enabled** windows (catches an over-broad dialog filter).
4. `mw.addonManager.writeConfig("some.module", {...})` then re-read → unchanged.
5. Note Types stays enabled.
5b. `[l[1] for l in aqt.deckbrowser.DeckBrowser.drawLinks] == ["create"]` with the
   default config (Seam 11), and the Create Deck button still creates a deck.

**Config provisioners** (unit-testable with fake `col` / `addonManager` objects — no
real Anki needed):
6. `ensure_latex_generation` → `RENDER_LATEX` forced on at `collection_did_load` and
   after `sync_did_finish`; idempotent (no write when already on).
7. `hide_ankimcp_*` → the gated AnkiMCP config keys forced false in one
   `getConfig`/`writeConfig` pass, through the Seam-4 shim's preserved original;
   safe no-op when AnkiMCP is absent.

Where a headless assertion is impractical, document a manual VNC checklist — don't claim
coverage you don't have.

## 9. Acceptance checklist
- [ ] Preferences, Add-ons gone/disabled per config; Switch Profile usable with the
      profile-manager screen's dangerous buttons locked; `writeConfig` neutered.
- [ ] Add / Browse / Study / Decks / Stats / Note Types still open and work.
- [ ] Programmatic `dialogs.open("Preferences"|"AddonsDialog")` disabled; other dialogs unaffected.
- [ ] File → Switch Profile: a progress bar at the bottom of the picker starts full and
      drains over 60 s; at zero the previous profile reopens on its own and the AnkiMCP
      port is listening again; the pod never flips NotReady. An Add/Rename prompt left
      open at zero is cancelled (no profile created/renamed) and the reopen still
      happens.
- [ ] Decks screen bottom bar shows only Create Deck (no Get Decks / Import File), and
      Create Deck still works.
- [ ] ci-buddy never reads/writes/clears any sync credential (Part B): a manual AnkiWeb
      login over VNC survives profile close and pod restart (persisted on the PVC).
- [ ] ci-buddy never triggers sync itself; no k8s creds in the add-on.
- [ ] No exception path can crash Anki startup or block the collection.
- [ ] Packaged as `.ankiaddon`; bakes cleanly into a headless-anki image.
- [ ] Tests (or a documented manual checklist) cover lock + keep-enabled guards + the
      config provisioners.

---

## Appendix — key aqt/anki reference points (compiled against 25.9.2, not re-verified against 26.11 — verify by symbol)

> **Re-verification note (2026-09-14):** all ten seams were re-verified by source diff
> against aqt 26.9 (buildhash e62e7739); the reference points below were not re-checked
> line by line — verify by symbol.

> **Re-verification note (2026-09-18):** all ten seams were re-verified by source diff
> against aqt 26.9.2 (buildhash bb0dd6d1) vs 26.9. The only changed Python source in aqt
> is `aqt/webview.py` (new `_is_internal_url()`; `AuthInterceptor.interceptRequest` and
> `AnkiWebPage.acceptNavigationRequest` tightened to Anki's own server authority) — a
> subsystem ci-buddy does not touch. The bundled `_aqt/data/web/sveltekit/` assets were
> also rebuilt (rehashed chunk filenames, `version.json`, `index.html` CSP hash/preloads);
> after normalising chunk names the content is identical apart from minifier identifier
> renames — a rebuild artifact, no behaviour change. `gui_hooks`, `_aqt/hooks.py`, and
> all generated forms are byte-identical. In the `anki` package only `buildinfo.py` and
> the compiled `_rsbridge` binary differ; the binary can't be source-diffed and is outside
> the scope of this verification. The reference points below were not re-checked line by
> line — verify by symbol.

> **Re-verification note (2026-09-25):** all ten seams were re-verified by source diff
> against aqt 26.9.3 (buildhash 29bb700b) vs 26.9.2. Per the upstream release notes,
> 26.9.3 carries no security fix of its own — those landed in 26.9 and 26.9.2. Three
> Python files changed in aqt, none touched by ci-buddy: `aqt/__init__.py` moves the
> `safeMode` computation from `AnkiQt.__init__` into `AnkiApp.__init__` (the `QApplication`
> subclass) so it is known before the profile manager loads, and gates the video driver
> to `VideoDriver.Software` in safe mode. The flag's source also changes: it used to come
> from argparse's `self.opts.safemode`, now it's a raw `"--safemode" in argv` check (plus
> the Shift-key modifier) — so argparse prefix abbreviations like `--safe` no longer
> trigger it. Safe mode (Shift at launch or `--safemode`) skips all add-ons, including
> ci-buddy, so it disables the entire lock; 26.9.3 leaves those two triggers unchanged.
> `aqt/__init__.py` also reorders startup: `setupGL(...)` and
> `os.environ["QT_SCALE_FACTOR"] = ...` now run after `app = AnkiApp(argv)` (in 26.9.2
> they ran before the `QApplication` was created) — doesn't touch any lock seam, but
> worth checking UI scale over VNC in the headless image. `aqt/main.py` just reads
> `self.app.safeMode` instead of recomputing it — `showProfileManager` itself is
> unchanged; `aqt/preferences.py` reworks `Preferences.update_video_driver()` to return a
> bool instead of showing its own restart-required dialog, and suppresses the
> experiments-dirty restart check while in safe mode. The bundled
> `_aqt/data/web/sveltekit/` assets were also rebuilt (rehashed chunk filenames,
> `version.json`, `index.html` CSP hash/preloads); after normalising hashed chunk names,
> what remains is minifier identifier renames, the `__sveltekit` build id, `version.json`,
> and the CSP hash — a rebuild artifact, no behaviour change. `gui_hooks`,
> `_aqt/hooks.py`, and all generated forms (including `forms/main.py` and
> `forms/profiles.py`) are byte-identical. In the `anki` package only `buildinfo.py` and
> the compiled `_rsbridge` binary differ; the binary can't be source-diffed and is outside
> the scope of this verification. The reference points below were not re-checked line by
> line — verify by symbol.

> **Re-verification note (2026-11-04):** all twelve seams were re-verified by source diff
> against aqt 26.9.4 (buildhash c06370ff) vs 26.9.3. 26.9.4 is a security-hardening
> point release; three Python files changed in aqt, none touched by ci-buddy:
> `aqt/webview.py` narrows `AuthInterceptor.interceptRequest` so the API bearer token is
> attached only to POST XHR requests to Anki's own server; `aqt/mediasrv.py` makes the
> `openLink` bridge refuse non-`https:` URLs and makes `_redirectWebExports` return
> `NotFound` (instead of falling through) for any add-on path it can't resolve;
> `aqt/utils.py` passes the path to `show_in_folder`'s macOS AppleScript as an `argv`
> argument instead of interpolating it into the script source, and factors the Linux
> file-manager lookup into `_available_linux_file_manager()`. The bundled
> `_aqt/data/web/sveltekit/` assets were rebuilt; after normalising hashed chunk names,
> what remains is minifier identifier renames, the `__sveltekit` build id, `version.json`,
> and the CSP hash — a rebuild artifact, no behaviour change. `gui_hooks`,
> `_aqt/hooks.py`, all generated forms (including `forms/main.py` and
> `forms/profiles.py`), `aqt/main.py`, `aqt/deckbrowser.py`, `aqt/about.py` and
> `aqt/errors.py` are byte-identical. In the `anki` package only `buildinfo.py` and the
> compiled `_rsbridge` binary differ; the binary can't be source-diffed and is outside the
> scope of this verification. The reference points below were not re-checked line by
> line — verify by symbol.

> **Re-verification note (2026-12-02):** all twelve seams were re-verified by source diff
> against aqt 26.9.5 (buildhash c2d0ab09) vs 26.9.4. Per the upstream release notes,
> 26.9.5 is a security release (GHSA-3rcg-pf7w-gcx9: shared decks could embed links with
> dangerous URL schemes in JavaScript popups). One Python file changed in aqt, not touched
> by ci-buddy: `aqt/webview.py` adds a `_js_dialog()` helper, and
> `AnkiWebPage.javaScriptAlert` / `javaScriptConfirm` now show a plain-text `QMessageBox`
> built by it instead of calling `showInfo` / `askUser`. The bundled
> `_aqt/data/web/sveltekit/` assets were rebuilt; after normalising hashed chunk names,
> what remains is minifier identifier renames, the `__sveltekit` build id, `version.json`,
> and the CSP hash — a rebuild artifact, no behaviour change. Every other file in `aqt`
> and `_aqt` — including `gui_hooks`, `_aqt/hooks.py`, all generated forms,
> `aqt/main.py`, `aqt/deckbrowser.py`, `aqt/about.py`, `aqt/errors.py` and
> `aqt/utils.py` — is byte-identical. In the `anki` package only `buildinfo.py` and the
> compiled `_rsbridge` binary differ; the binary can't be source-diffed and is outside the
> scope of this verification. No lock code changed. The reference points below were not
> re-checked line by line — verify by symbol.

> **Re-verification note (2026-12-09):** all twelve seams were re-verified by source diff
> against aqt 26.11 (buildhash 3bd44804) vs 26.9.5. Every file a seam depends on is
> byte-identical: `aqt/main.py`, `aqt/profiles.py`, `aqt/update.py`,
> `aqt/debug_console.py`, `aqt/errors.py`, `aqt/toolbar.py`, `gui_hooks`,
> `aqt/qt/__init__.py`, `forms/profiles_qt6.py` and `forms/main_qt6.py`. Changed, none
> touched by ci-buddy: `aqt/about.py` (credits name and a `tr.about_copyright()` line;
> `show()` / `on_copy` still call `supportText()` / `addon_debug_info()`), `aqt/addons.py`
> (macOS Fusion-style workaround in `ChooseAddonsToUpdateList`), `aqt/utils.py`
> (`qtMenuShortcutWorkaround` also applies to submenus), `aqt/__init__.py`
> (`force_safemode` parameter on `AnkiApp`, new `shift_held_before_app()` helper),
> `_aqt/hooks.py` (a `TYPE_CHECKING` import only), some generated forms (duplicated
> `# type: ignore` dropped), and `aqt/deckbrowser.py` (URLs only: the shared-decks link
> loses its trailing slash, two FAQ links move to docs.ankiweb.net; `drawLinks` is
> unchanged). In the `anki` package, `anki/db.py` changes `isolation_level` from `""` to
> `"DEFERRED"` and `anki/consts.py` moves `HELP_SITE` to `/manual/`. One user-visible
> rename (ankitects/anki#5747): the English text of ftl key `decks-get-shared` changes
> from "Get Shared" to "Get Decks"; the key, `tr.decks_get_shared()` and the `shared`
> pycmd command are unchanged, so Seam 11 (which filters by command) is unaffected. Qt
> stays PyQt6 6.11.0 / Qt 6.11.2; `pyqt6-sip` 13.12.0 → 13.13.0. No lock code changed.
> The reference points below were not re-checked line by line — verify by symbol.

> **Support note (2026-12-11, v0.12.0):** Anki 26.05 was dropped from `SUPPORTED_ANKI_VERSIONS`
> (nothing runs it any more); the oldest supported version is now 26.08.1. With it went
> the Seam 1 Tools → Upgrade/Downgrade lock: upstream removed `action_upgrade_downgrade`
> in ankitects/anki#5019, so it existed only in 25.07–26.05 and every newer version
> logged a "lock skipped" warning at startup. The `lock_upgrade_downgrade` key is now a
> retired key — still accepted, ignored without a warning.

- `actionPreferences` → `main.py onPrefs` → `dialogs.open("Preferences", mw)`;
  `Preferences(QDialog)` in `preferences.py` (sync login/logout + custom URL live here).
- `dialog_manager_did_open_dialog` — fires from `aqt/dialogs.py open()` (create + reactivate);
  serves the whole registry → mandatory name filter.
- `addons_dialog_will_show(dialog)` — `aqt/addons.py`; the NixOS lock seam.
- `AddonManager.writeConfig` — `aqt/addons.py`; persists to `meta.json`.
- `actionSwitchProfile` → `unloadProfileAndShowProfileManager` (`main.py`).
- `top_toolbar_did_init_links` — strip the `sync` link (`toolbar.py`); native auto-sync in
  `main.py` on open/close.
- `mw.pm.sync_auth()` — `profiles.py`; re-reads the profile per call, so the AnkiMCP sync
  picks up a fresh VNC login without a restart (Part B cross-repo note).
- Load order: `allAddons` sorts folders alphabetically.
