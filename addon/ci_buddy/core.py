"""Pure-logic helpers for ci-buddy — NO ``aqt``/``anki`` imports.

Everything here is a plain function so it can be unit-tested directly, without
a running Anki. The GUI-touching code lives in ``locks.py`` /
``provisioners.py`` and delegates the decisions to these helpers.

Kept deliberately dependency-free (stdlib only).
"""

from __future__ import annotations

import html
from typing import Any, Callable, Iterable

# --------------------------------------------------------------------------- #
# Branding
# --------------------------------------------------------------------------- #

#: Human-facing label for the managed/locked appliance. Single source of truth
#: (spec: "Keep brand strings in one constant").
DEFAULT_MANAGED_BY_LABEL = "Managed environment — settings are locked"

# --------------------------------------------------------------------------- #
# Config surface (spec §4)
# --------------------------------------------------------------------------- #

#: The complete set of add-on defaults. Mirrors ``config.json`` exactly; the two
#: must stay in sync. ``config.json`` is the shipped default that Anki merges the
#: user's overrides onto; this dict is the fallback used when a key is missing.
DEFAULT_CONFIG: dict[str, Any] = {
    "managed_by_label": DEFAULT_MANAGED_BY_LABEL,
    "hide_vs_disable": "hide",
    "lock_preferences": True,
    "lock_addons": True,
    "lock_addon_config_writes": True,
    # Multi-profile support (v0.7.0): hosted users manage their own Anki
    # profiles, so the File menu and Switch Profile stay usable by default;
    # every other File item is locked per-item below.
    "lock_profile_switch": False,
    "lock_check_for_updates": True,
    "lock_note_types": False,
    "lock_import": True,
    "lock_export": True,
    "lock_create_backup": True,
    "lock_open_backup": True,
    "lock_exit": True,
    "lock_database_check": False,
    "lock_file_menu": False,
    "lock_profile_manager_open_backup": True,
    "lock_profile_manager_quit": True,
    "lock_profile_manager_downgrade": True,
    "lock_deck_browser_get_shared": True,
    "lock_deck_browser_import": True,
    # Seam 12 (v0.10.0): hard deadline for the profile picker — a countdown
    # bar drains over this many seconds, then any modal is closed and the
    # last profile reopened; 0 disables. COUPLED to the hosted operator's
    # readiness probe: the MCP port is down from profile close until the
    # reopen finishes, so the operator's readiness window (period ×
    # failureThreshold; 90 s, operator ≥ 0.12.1) must stay longer than this
    # delay plus profile-load time, or the pod flips NotReady mid-switch.
    # Changing this means changing the operator's threshold with it.
    "auto_reopen_profile_after_s": 60,
    "lock_debug_console": True,
    "sanitize_copy_debug_info": True,
    "disable_update_checks": True,
    "strip_sync_link": False,
    "disable_native_auto_sync": False,
    "ensure_latex_generation": True,
    "hide_ankimcp_toolbar_indicator": True,
    "hide_ankimcp_settings_menu_item": True,
    # Anki compatibility tripwire (v0.8.0, Seam 10): loud warning — never a
    # gate — when the running Anki is not in SUPPORTED_ANKI_VERSIONS.
    "warn_unsupported_anki": True,
}

#: Known config keys (used to warn about typos / stale keys — never crash).
KNOWN_CONFIG_KEYS: frozenset[str] = frozenset(DEFAULT_CONFIG)

#: Keys ci-buddy no longer reads. Deployed configs may still carry them, so
#: they are ignored silently instead of tripping the unknown-key warning.
RETIRED_CONFIG_KEYS: frozenset[str] = frozenset(
    {
        # Tools → Upgrade/Downgrade (retired v0.12.0): upstream removed the
        # action in Anki 26.08 (ankitects/anki#5019), so no supported version
        # has it.
        "lock_upgrade_downgrade",
    }
)

#: Maps a boolean config key to the ``mw.form`` action attribute it locks.
#: ``actionNoteTypes`` is intentionally absent: Manage Note Types must stay
#: usable (spec §A.4). The ordering matches the Seam-1 table in the spec.
LOCK_ACTION_MAP: dict[str, str] = {
    "lock_preferences": "actionPreferences",
    "lock_addons": "actionAdd_ons",
    "lock_profile_switch": "actionSwitchProfile",
    # Tools → Check for Updates. The action only exists on Anki 26.05+; on
    # versions without it the applier skips the attr with a logged warning —
    # never a crash.
    "lock_check_for_updates": "action_check_for_updates",
    "lock_note_types": "actionNoteTypes",
    "lock_import": "actionImport",
    # The remaining File-menu items (object names verified against aqt
    # forms/main.ui): with the v0.7.0 defaults — file menu unlocked for
    # multi-profile support — these keep everything except Switch Profile
    # locked, so the File menu shows only Switch Profile.
    "lock_export": "actionExport",
    "lock_create_backup": "action_create_backup",
    "lock_open_backup": "action_open_backup",
    "lock_exit": "actionExit",
    "lock_database_check": "actionFullDatabaseCheck",
}

#: Maps a boolean config key to the ``mw.form`` **QMenu** attribute it locks.
#: A QMenu is not a QAction — hiding/greying a whole menu goes through
#: ``menu.menuAction()`` — so menus live in their own map rather than
#: ``LOCK_ACTION_MAP``. ``menuCol`` is the File menu ("&File": Switch Profile /
#: Import / Export / Create Backup / Open Backup / Exit; object name and
#: contents verified against aqt ``forms/main.ui``).
LOCK_MENU_MAP: dict[str, str] = {
    "lock_file_menu": "menuCol",
}

#: Maps a boolean config key to the ``mw.profileForm`` **QPushButton** attribute
#: it locks on the profile-manager screen (Seam 9) — the screen File → Switch
#: Profile opens, and the one shown at startup when no profile auto-loads.
#: Button object names verified against aqt ``forms/profiles.ui``. Deliberately
#: absent: ``login`` / ``add`` / ``rename`` / ``delete_2`` — product decision:
#: hosted users manage their own profiles, including delete. Locked by default:
#: ``openBackup`` (destructive collection restore, same surface as File → Open
#: Backup), ``quit`` (exits Anki inside the pod → supervisor restart loop) and
#: ``downgrade_button`` (schema downgrade + quit).
PROFILE_MANAGER_LOCK_MAP: dict[str, str] = {
    "lock_profile_manager_open_backup": "openBackup",
    "lock_profile_manager_quit": "quit",
    "lock_profile_manager_downgrade": "downgrade_button",
}

#: Maps a boolean config key to the deck-browser bottom-bar button it removes
#: (Seam 11), keyed by the button's ``pycmd`` command — NOT its label, which is
#: translated. ``aqt.deckbrowser.DeckBrowser.drawLinks`` is a list of
#: ``[shortcut, cmd, label]`` entries: ``shared`` (Get Decks; "Get Shared"
#: before 26.11), ``create`` (Create Deck), ``import`` (Import File) —
#: verified against aqt 26.8.1–26.11.
#: ``create`` is deliberately absent: Create Deck must stay usable (§A.4).
DECK_BROWSER_BUTTON_LOCK_MAP: dict[str, str] = {
    "lock_deck_browser_get_shared": "shared",
    "lock_deck_browser_import": "import",
}

#: The ``mw.pm`` setters that ``disable_update_checks`` forces to ``False``:
#: ``set_update_check`` (all modern versions) gates ``setup_auto_update``'s
#: "new version released" prompt, and ``set_check_for_addon_updates`` (26.05+
#: only — it does not exist on any Anki ≤ 25.09) gates the 24h-throttled
#: add-on update fetch. Both are global (pm.meta / prefs21.db), not
#: per-profile. On ≤ 25.09 only the app-update prompt is suppressed: the
#: add-on-update check has no pm gate there and stays active, and the applier
#: skips the absent setter with a logged warning each boot — never a crash.
UPDATE_CHECK_SETTERS: tuple[str, ...] = (
    "set_update_check",
    "set_check_for_addon_updates",
)

#: The harmless text that About's "Copy Debug Info" button puts on the
#: clipboard when ``sanitize_copy_debug_info`` is on. Deliberately explains
#: itself, so a support thread that receives it reads as intentional.
DEBUG_INFO_PLACEHOLDER = "Debug info is disabled in this managed environment."

#: Maps each ``aqt.about`` module global that the About dialog's *Copy Debug
#: Info* click handler resolves at CLICK time → the constant string the
#: sanitized stand-in returns instead (Seam 8). ``supportText`` (imported into
#: ``aqt.about`` from ``aqt.utils``) carries OS/version/paths/driver details
#: and is the body of the copied text, so it becomes the placeholder;
#: ``addon_debug_info`` (imported from ``aqt.errors``) is the installed add-on
#: list, *appended* to the body — its replacement is the empty string so the
#: placeholder is not duplicated. Verified against the 26.05 source
#: (``qt/aqt/about.py`` lines 10/12/36-42).
ABOUT_DEBUG_INFO_PATCHES: dict[str, str] = {
    "supportText": DEBUG_INFO_PLACEHOLDER,
    "addon_debug_info": "",
}

#: Maps a boolean config key to the exact ``aqt.DialogManager`` registry name
#: that Seam 2 disables when that key is set. EXACT match only — an over-broad
#: filter would break AddCards/Browser/EditCurrent/etc.
DIALOG_LOCK_MAP: dict[str, str] = {
    "lock_preferences": "Preferences",
    "lock_addons": "AddonsDialog",
}


def locked_dialog_names(config: dict[str, Any]) -> set[str]:
    """Return the set of dialog registry names Seam 2 should disable, derived
    from config: ``"Preferences"`` iff ``lock_preferences`` and
    ``"AddonsDialog"`` iff ``lock_addons`` (spec §A.3 Seam 2).

    Keeps ``on_dialog_opened`` config-gated instead of hardcoded, so a deployment
    that unlocks Preferences/Add-ons doesn't get a stray programmatic-open guard.
    """
    return {
        name
        for cfg_key, name in DIALOG_LOCK_MAP.items()
        if bool(config.get(cfg_key, False))
    }


def merge_config(user: dict[str, Any] | None) -> dict[str, Any]:
    """Return DEFAULT_CONFIG overlaid with the user's values.

    Anki already merges ``config.json`` defaults with the user's ``meta.json``,
    but we defensively re-apply our in-code defaults so a partial/None config
    (e.g. a hand-mounted file that omits keys) can never raise ``KeyError``.
    """
    merged = dict(DEFAULT_CONFIG)
    if user:
        merged.update(user)
    return merged


def unknown_config_keys(config: dict[str, Any]) -> list[str]:
    """Return config keys that are not recognised (typos / stale keys).
    Retired keys are recognised: they are ignored without a warning."""
    return sorted(
        k
        for k in config
        if k not in KNOWN_CONFIG_KEYS and k not in RETIRED_CONFIG_KEYS
    )


def warn_unknown_keys(
    config: dict[str, Any], printer: Callable[[str], None] = print
) -> list[str]:
    """Print a warning for every unrecognised config key. Never raises."""
    unknown = unknown_config_keys(config)
    for key in unknown:
        printer(f"[ci_buddy] warning: unknown config key {key!r} (ignored)")
    return unknown


def hide_actions(config: dict[str, Any]) -> bool:
    """True → ``setVisible(False)``; False → ``setEnabled(False)`` (grey out).

    Anything other than the exact string ``"disable"`` means hide (the safe,
    spec-default behaviour).
    """
    return config.get("hide_vs_disable", "hide") != "disable"


def action_lock_plan(config: dict[str, Any]) -> dict[str, bool]:
    """Map ``mw.form`` action attr → whether it should be locked.

    Only truthy config flags produce a locked action; keeps locks.py a dumb
    iterator over a decision made here (unit-testable).
    """
    return {
        attr: bool(config.get(cfg_key, False))
        for cfg_key, attr in LOCK_ACTION_MAP.items()
    }


def menu_lock_plan(config: dict[str, Any]) -> dict[str, bool]:
    """Map ``mw.form`` QMenu attr → whether the whole menu should be locked.

    Mirrors ``action_lock_plan`` for ``LOCK_MENU_MAP`` — the decision lives
    here (unit-testable); locks.py just applies it via ``menu.menuAction()``.
    """
    return {
        attr: bool(config.get(cfg_key, False))
        for cfg_key, attr in LOCK_MENU_MAP.items()
    }


def profile_manager_lock_plan(config: dict[str, Any]) -> dict[str, bool]:
    """Map ``mw.profileForm`` button attr → whether it should be locked
    (Seam 9).

    Mirrors ``action_lock_plan`` for ``PROFILE_MANAGER_LOCK_MAP`` — the
    decision lives here (unit-testable); locks.py just applies it to the
    profile-manager buttons.
    """
    return {
        attr: bool(config.get(cfg_key, False))
        for cfg_key, attr in PROFILE_MANAGER_LOCK_MAP.items()
    }


def deck_browser_button_lock_plan(config: dict[str, Any]) -> dict[str, bool]:
    """Map deck-browser bottom-bar ``pycmd`` command → whether its button
    should be removed (Seam 11). Mirrors ``action_lock_plan`` for
    ``DECK_BROWSER_BUTTON_LOCK_MAP``.
    """
    return {
        cmd: bool(config.get(cfg_key, False))
        for cfg_key, cmd in DECK_BROWSER_BUTTON_LOCK_MAP.items()
    }


def deck_browser_link_cmd(link: Any) -> str | None:
    """The ``pycmd`` command of one ``DeckBrowser.drawLinks`` entry
    (``[shortcut, cmd, label]``), or ``None`` when the entry is not shaped
    like that."""
    if isinstance(link, (list, tuple)) and len(link) >= 2:
        cmd = link[1]
        if isinstance(cmd, str):
            return cmd
    return None


def filter_deck_browser_links(links: list[Any], removed_cmds: set[str]) -> list[Any]:
    """Return a NEW list of ``drawLinks`` entries without the ones whose
    command is in ``removed_cmds``. Entries that are not ``[shortcut, cmd,
    label]``-shaped are kept untouched (fail open)."""
    return [link for link in links if deck_browser_link_cmd(link) not in removed_cmds]


# --------------------------------------------------------------------------- #
# Seam 12 — profile-picker auto-reopen
# --------------------------------------------------------------------------- #

#: The ``mw.state`` value while the profile picker is showing (aqt/main.py
#: ``showProfileManager`` → ``moveToState("profileManager")``).
PROFILE_MANAGER_STATE = "profileManager"


def auto_reopen_profile_delay_s(config: dict[str, Any]) -> int:
    """Whole seconds the profile picker may stay open before ci-buddy closes
    any modal and reopens the last profile (Seam 12), or ``0`` when the seam
    is off.

    ``auto_reopen_profile_after_s`` must be a number of at least ``1``;
    fractions are truncated, and ``0``, negatives, bools and anything
    non-numeric disable the seam (fail open — a typo in config never turns
    into a tight reopen loop).
    """
    value = config.get("auto_reopen_profile_after_s", 0)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    seconds = int(value)
    return seconds if seconds > 0 else 0


# --------------------------------------------------------------------------- #
# Sync surfaces (Seam 5)
# --------------------------------------------------------------------------- #


def is_sync_toolbar_link(link_html: str) -> bool:
    """True if the toolbar link HTML is the built-in *sync* link.

    Anki builds it with ``id="sync"`` (aqt/toolbar.py ``_create_sync_link``);
    match that exact attribute. The nested spinner uses ``id=sync-spinner``
    (no quotes), so this does not false-positive on it.
    """
    return 'id="sync"' in link_html


# --------------------------------------------------------------------------- #
# Sibling add-on coercion — hide the AnkiMCP top-toolbar indicator
# --------------------------------------------------------------------------- #

#: Attribute under which locks Seam 4's write-dropping ``writeConfig`` shim
#: stashes the genuine original ``writeConfig``. Single source of truth for the
#: producer (``locks.install_write_config_shim``) and the consumer
#: (``provisioners._real_write_config``) — both modules already import ``core``,
#: so the contract has one name and can't silently drift between them.
ORIGINAL_WRITE_CONFIG_ATTR = "_ci_buddy_original"

#: The AnkiMCP server add-on's manifest ``package`` field — the STABLE identity
#: ci-buddy searches for among installed add-ons. This is NOT necessarily the
#: on-disk directory name: on the hosted image AnkiMCP is installed under the
#: directory ``ankimcp`` while its ``manifest.json`` still declares
#: ``"package": "anki_mcp_server"``. Anki keys ``addonManager.getConfig`` /
#: ``writeConfig`` by the *directory* name, so ci-buddy resolves the directory
#: from this package (see ``resolve_addon_dir_by_package``) instead of assuming
#: the two are equal — they only coincide on a source/dev install.
ANKIMCP_PACKAGE = "anki_mcp_server"

#: The AnkiMCP config key that renders the persistent "[• AnkiMCP]" button in
#: Anki's top toolbar. ci-buddy forces this false in the managed environment.
ANKIMCP_TOOLBAR_INDICATOR_KEY = "show_toolbar_indicator"

#: The AnkiMCP config key that adds the "AnkiMCP Server Settings..." entry to
#: Anki's Tools menu. ci-buddy forces this false in the managed environment.
ANKIMCP_SETTINGS_MENU_ITEM_KEY = "show_settings_menu_item"

#: Maps each ci-buddy "hide" gate to the AnkiMCP config key it forces false.
#: The two are independent UI surfaces, each gated separately in ci-buddy's own
#: config: a gate only forces its AnkiMCP key when that gate is enabled. Single
#: source of truth for both the planner (``plan_hide_ankimcp_ui``) and the
#: register-time gating in ``provisioners.register``.
ANKIMCP_HIDE_KEY_MAP: dict[str, str] = {
    "hide_ankimcp_toolbar_indicator": ANKIMCP_TOOLBAR_INDICATOR_KEY,
    "hide_ankimcp_settings_menu_item": ANKIMCP_SETTINGS_MENU_ITEM_KEY,
}


def resolve_addon_dir_by_package(
    installed: Iterable[tuple[str, str | None]],
    package: str,
    printer: Callable[[str], None] = print,
) -> str | None:
    """Return the *directory* name of the installed add-on whose manifest
    ``package`` equals ``package``, or ``None`` if none match.

    ``installed`` is an iterable of ``(dir_name, manifest_package)`` pairs — one
    per installed add-on. ``manifest_package`` is ``None`` for an add-on with no
    or unreadable manifest, which therefore never matches.

    Anki keys ``addonManager.getConfig``/``writeConfig`` by the on-disk directory
    name, but that name is not stable across installs: on the hosted image
    AnkiMCP lives in directory ``ankimcp`` while its manifest still declares
    ``package = "anki_mcp_server"``. Matching on the manifest package and
    returning the *directory* is what lets ci-buddy address the sibling add-on
    regardless of how it was installed (the historical bug assumed the directory
    name equalled the package and silently no-op'd on the hosted image).

    First match wins (deterministic, in iteration order). On a multi-match a
    distinctive line is logged and the first is used; on no match a distinctive,
    greppable warning is logged (fail-open — the caller then no-ops). ``printer``
    is injected so this stays pure and unit-testable.
    """
    matches = [dir_name for dir_name, pkg in installed if pkg == package]
    if not matches:
        printer(
            f"[ci_buddy] CI_BUDDY_ADDON_PACKAGE_NOT_FOUND — no installed add-on "
            f"declares manifest package {package!r}; cannot resolve its "
            "directory (dependent feature no-op)"
        )
        return None
    if len(matches) > 1:
        printer(
            f"[ci_buddy] multiple add-ons declare manifest package {package!r} "
            f"({matches!r}); using the first ({matches[0]!r})"
        )
    return matches[0]


def ankimcp_keys_to_force(ci_buddy_config: dict[str, Any]) -> list[str]:
    """Return the AnkiMCP config keys ci-buddy is configured to force false, in
    ``ANKIMCP_HIDE_KEY_MAP`` order.

    A key is included iff its ci-buddy gate (``hide_ankimcp_*``) is truthy. The
    two surfaces are independent, so disabling one gate drops only its key.
    """
    return [
        ankimcp_key
        for gate, ankimcp_key in ANKIMCP_HIDE_KEY_MAP.items()
        if bool(ci_buddy_config.get(gate, False))
    ]


def plan_hide_ankimcp_ui(
    ci_buddy_config: dict[str, Any],
    ankimcp_config: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Decide what (if anything) to write back into AnkiMCP's config to hide the
    UI surfaces ci-buddy is configured to force off (toolbar indicator and/or
    Tools-menu settings item).

    For each ci-buddy ``hide_ankimcp_*`` gate that is enabled (see
    ``ankimcp_keys_to_force``), the mapped AnkiMCP key is forced ``False``.
    Returns a NEW config dict (a shallow copy of ``ankimcp_config`` with those
    keys set ``False``) when at least one enabled key isn't already ``False``,
    or ``None`` for a safe no-op:

    - ``ankimcp_config`` is ``None``/empty → AnkiMCP is not installed or exposes
      no config → nothing to do.
    - every enabled key is already exactly ``False`` → idempotent no-op (same
      write-only-when-needed spirit as
      ``CollectionConfigProvisioner.ensure_render_latex``), so ci-buddy never
      re-writes ``meta.json`` on a subsequent load.

    Pure/decision-only: the caller performs the actual write (and can diff the
    result against ``ankimcp_config`` to learn which keys it forced).
    """
    if not ankimcp_config:
        return None
    needed = [
        key
        for key in ankimcp_keys_to_force(ci_buddy_config)
        if ankimcp_config.get(key) is not False
    ]
    if not needed:
        return None
    new_config = dict(ankimcp_config)
    for key in needed:
        new_config[key] = False
    return new_config


# --------------------------------------------------------------------------- #
# Seam 10 — Anki compatibility matrix (a WARNING, never a gate)
# --------------------------------------------------------------------------- #

#: The exact ``anki.buildinfo.version`` strings ci-buddy has been manually
#: verified against. ci-buddy is baked into the managed image together with a
#: pinned ``aqt``, and every lock seam is fail-open by design — so running on an
#: unverified Anki silently degrades. This matrix is the tripwire: on any
#: version NOT listed here, Seam 10 prints a loud CI_BUDDY_UNSUPPORTED_ANKI
#: stderr warning and shows a red banner in the GUI. Anki still starts and
#: every seam still applies normally.
#:
#: OPERATOR WORKFLOW: bump the image's pinned aqt → boot it → the warning shows
#: during the VNC sanity check → manually verify every lock seam against the
#: new Anki → add its exact version string here → release a new ci-buddy.
#: EXACT match only — no ranges, no prefix magic: every Anki bump is a
#: deliberate matrix edit.
#:
#: NOTE the version-string format: the PyPI wheel ``anki==26.5`` declares
#: ``version = '26.05'`` in ``anki/buildinfo.py`` (zero-padded month, verified
#: empirically from the shipped wheel) — NOT ``'26.5'``.
SUPPORTED_ANKI_VERSIONS: tuple[str, ...] = (
    "26.08.1",
    "26.09",
    "26.09.2",
    "26.09.3",
    "26.09.4",
    "26.09.5",
    "26.11",
)

#: Greppable marker on every stderr line of the unsupported-Anki warning
#: (stable token for pod-log grepping, like CI_BUDDY_DEBUG_CONSOLE_LOCK_FAILED).
UNSUPPORTED_ANKI_MARKER = "CI_BUDDY_UNSUPPORTED_ANKI"


def anki_version_supported(version: str | None) -> bool:
    """True iff ``version`` is EXACTLY one of ``SUPPORTED_ANKI_VERSIONS``.

    ``None``/empty (buildinfo unreadable) → unsupported. No normalisation —
    ``"26.5"`` does not match ``"26.05"`` — because the matrix pins the literal
    ``anki.buildinfo.version`` string and any drift must trip the warning.
    """
    if not version:
        return False
    return version in SUPPORTED_ANKI_VERSIONS


def unsupported_anki_warning_lines(
    found: str | None, ci_buddy_version: str
) -> list[str]:
    """The multi-line stderr warning for an unverified Anki, one string per
    line, every line carrying the greppable ``UNSUPPORTED_ANKI_MARKER``.
    """
    found_label = found if found else "unknown"
    prefix = f"[ci_buddy] {UNSUPPORTED_ANKI_MARKER}"
    return [
        f"{prefix} " + "=" * 60,
        f"{prefix} ci-buddy {ci_buddy_version} is NOT verified against "
        f"Anki {found_label}.",
        f"{prefix} supported Anki versions: "
        f"{', '.join(SUPPORTED_ANKI_VERSIONS)}",
        f"{prefix} every lock seam is fail-open, so managed locks may be "
        "silently degraded on this version.",
        f"{prefix} This is a warning, not a gate — Anki starts and all seams "
        "still apply.",
        f"{prefix} verify all lock seams, then add this version to "
        "SUPPORTED_ANKI_VERSIONS in core.py.",
        f"{prefix} " + "=" * 60,
    ]


def unsupported_anki_banner_text(found: str | None, ci_buddy_version: str) -> str:
    """The human-facing warning sentence shared by both GUI surfaces."""
    found_label = found if found else "unknown"
    return (
        f"⚠ ci-buddy {ci_buddy_version} is NOT verified against Anki "
        f"{found_label} — managed locks may be silently degraded. Test and "
        "update the supported-versions matrix."
    )


def unsupported_anki_deck_banner_html(
    found: str | None, ci_buddy_version: str
) -> str:
    """Big red bold banner ``<div>`` prepended to the deck-browser content
    (the landing screen of the operator's VNC sanity check). Inline styles
    only; the version strings are HTML-escaped."""
    text = html.escape(unsupported_anki_banner_text(found, ci_buddy_version))
    return (
        '<div style="color:red;font-weight:bold;font-size:1.4em;'
        'border:2px solid red;padding:12px;margin:8px;">'
        f"{text}</div>"
    )


def unsupported_anki_toolbar_html(
    found: str | None, ci_buddy_version: str
) -> str:
    """Small red bold non-link element appended to the top-toolbar links so
    the warning persists on every screen. The toolbar hook's ``links`` is a
    plain list of HTML strings joined with newlines (aqt/toolbar.py
    ``_centerLinks``), so a ``<span>`` — deliberately NOT an ``<a>``/pycmd
    link — is a valid entry. Full text goes in the tooltip."""
    tooltip = html.escape(unsupported_anki_banner_text(found, ci_buddy_version))
    return (
        f'<span style="color:red;font-weight:bold;" title="{tooltip}">'
        "⚠ unverified Anki</span>"
    )
