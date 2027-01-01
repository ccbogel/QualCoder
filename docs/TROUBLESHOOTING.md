# QualCoder Troubleshooting Guide

## Linux Video Playback

> **Scope:** Video playback, video embedding, and video window lifecycle issues on Linux, with a focus on Wayland vs. X11/XCB, libVLC, and the Qt Multimedia (FFmpeg) fallback.
>
> **Status:** Confirmed working on Fedora Workstation 45, Ubuntu 26.04, and CachyOS (niri) under both Wayland and X11/XCB. Fedora KDE, Ubuntu 24.04, Linux Mint, Windows, and macOS results are pending. See [Status & tested configurations](#status--tested-configurations).

**Contents**

- [Why?](#why?)
- [Quick fixes](#quick-fixes)
- [Configuration: Automatic (GUI) vs. Manual (Environment Variables)](#configuration-automatic-gui-vs-manual-environment-variables)
- [Background: why Linux behaves differently](#background-why-linux-behaves-differently)
- [Which backend is QualCoder using?](#which-backend-is-qualcoder-using)
- [Checking your environment](#checking-your-environment)
- [Compositor / X11 backend reference](#compositor--x11-backend-reference)
- [Verifying your backend](#verifying-your-backend)
- [Common symptoms and what to try](#common-symptoms-and-what-to-try)
- [Reporting an issue](#reporting-an-issue)
- [Status & tested configurations](#status--tested-configurations)
- [Testing session logs (to be populated)](#testing-session-logs-to-be-populated)
- [Related issues and PRs](#related-issues-and-prs)
- [Notes](#notes)

---

### Why?

Linux video playback is not the same as on Windows or macOS, so QualCoder ships Linux-only settings to work around four real problems:

- **libVLC 3 can't embed video in native Wayland.** It needs an X11 window handle (`winId()`), so it only works under X11/XWayland. On native Wayland, QualCoder falls back to Qt Multimedia (FFmpeg).
- **Native surfaces aren't ready when the app asks for them.** A widget existing ≠ its window handle or rendering surface being usable by an external multimedia component. Detaching, reparenting, or reattaching the Video Window can invalidate them.
- **Hardware decoding varies by driver and GPU.** VA-API / VDPAU / NVDEC can misbehave on some setups, so there's a switch to force software decoding.
- **Wayland vs. X11/XCB changes which backend is available.** That's why **Force x11/xcb** exists — to opt into the X11 path when you need VLC or hit surface-lifecycle bugs.

**In short:** the **Settings → Linux only** page is the supported way to work around these; environment variables are the manual equivalent for debugging, CI, and headless runs.

---

### Quick fixes

| Symptom | Try this first |
| :--- | :--- |
| Graphical issues / black window / scaling problems | **Settings → Linux only → Display:** enable **Force x11/xcb** (and adjust **Enable GLX** if needed), then restart QualCoder. |
| Video pane stays black / videos do not play correctly | **Settings → Linux only → Video playback:** toggle **Disable FFmpeg Hardware Decoding** and/or **Disable VLC**, then restart QualCoder. |
| Video window breaks after detach/re-attach | Update to a build containing the lifecycle fixes; restart QualCoder. |
| VLC is greyed out / not selectable | Expected on **native Wayland**. VLC is intentionally guarded to **X11/XCB only**. Enable **Force x11/xcb** if you specifically need VLC and Xwayland is available. |
| Need manual control / headless testing | Use the environment variable equivalents in [Manual configuration via environment variables](#manual-configuration-via-environment-variables). |

> **Prefer automatic configuration first.** QualCoder provides a dedicated **Linux only** settings page (`Settings → Linux only`) that applies these adjustments safely without requiring shell wrappers or environment variables. Use manual environment variables only when you cannot launch the GUI, are debugging, or are automating tests.

---

### Configuration: Automatic (GUI) vs. Manual (Environment Variables)

#### Automatic configuration (recommended)

Open **Settings → Linux only** in QualCoder. This page contains Linux-specific options that are automatically guarded according to your session/backend.

![QualCoder Linux Settings Dialog](../.github/assets/linux-setting-dialog.png)

**Display**

> *"Try these if you have graphical problems."*

- **Force x11/xcb**
  - Forces Qt to use the `xcb` platform plugin (X11 or XWayland) instead of native Wayland.
  - Recommended if you experience window/surface lifecycle issues or need libVLC embedding.
  - Requires a working Xwayland/X11 integration for your compositor (see [Compositor / X11 backend reference](#compositor--x11-backend-reference)).
- **Enable GLX**
  - Controls XCB GLX integration when running under X11/XCB.
  - Appears greyed out when **Force x11/xcb** is not active (or when not applicable to the current platform plugin).

**Video playback**

> *"Try these if videos do not play correctly."*

- **Disable FFmpeg Hardware Decoding**
  - Forces software decoding in the Qt Multimedia FFmpeg backend.
  - Useful on systems with buggy VA-API / VDPAU / NVDEC drivers or hybrid GPU setups.
- **Disable VLC**
  - Disables libVLC as a playback backend and forces Qt Multimedia (FFmpeg).
  - Automatically enforced/guarded under native Wayland (shown greyed out when VLC cannot be used), since libVLC 3 lacks native Wayland subsurface embedding.

> **Note:** Some changes apply only after **restarting QualCoder** (as indicated at the bottom of the settings dialog).

#### Manual configuration via environment variables

You can override or replicate the GUI settings using environment variables. This is useful for troubleshooting, CI/testing, or wrapper scripts.

| GUI option (`Linux only`) | Effect | Manual equivalent / environment variable |
| :--- | :--- | :--- |
| **Force x11/xcb** | Use Qt `xcb` platform plugin | `QT_QPA_PLATFORM=xcb` |
| **Enable GLX** | Enable XCB GLX integration | `QT_XCB_GL_INTEGRATION=xcb_glx` (disable with `none` or force software with `QT_OPENGL=software` / `LIBGL_ALWAYS_SOFTWARE=1`) |
| **Disable FFmpeg Hardware Decoding** | Software-only FFmpeg decoding in Qt Multimedia | QualCoder config/env flag (e.g. `QUALCODER_DISABLE_FFMPEG_HW_DECODE=1`) and/or Qt/FFmpeg control such as clearing `QT_FFMPEG_DECODING_HW_DEVICE_TYPES` |
| **Disable VLC** | Force Qt Multimedia (FFmpeg) | `QC_DISABLE_VLC=1` (also automatically applied under native Wayland) |

> **Note:** For Flatpak or Snap builds, pass environment variables through the sandbox override mechanism (e.g. `flatpak override --env=... <app-id>`).

**Examples**

```bash
# Run QualCoder under X11/XCB (to enable VLC on Wayland sessions with Xwayland)
QT_QPA_PLATFORM=xcb qualcoder

# Run natively on Wayland (default on Wayland sessions; VLC guarded off)
QT_QPA_PLATFORM=wayland qualcoder

# Debug Qt plugin selection
QT_DEBUG_PLUGINS=1 QT_QPA_PLATFORM=xcb qualcoder 2>&1 | grep -i "platform"
```

---

### Background: why Linux behaves differently

Linux multimedia support differs from Windows and macOS in several ways:

- **Fragmented multimedia stack.** Mature frameworks exist (FFmpeg, GStreamer, VLC), but codec availability, hardware acceleration, and integration vary by distribution, installed plugins, drivers, and licensing.
- **Platform-specific implementations.** Windows and macOS have their own multimedia frameworks; behaviour is not necessarily identical across operating systems.
- **Native window/surface management.** Qt abstracts much of this, but the underlying window systems (**X11** and **Wayland**) have different resource lifecycles and rendering mechanisms. A `QWidget` existing does **not** mean its native window handle or rendering surface is ready for an external multimedia component. These resources can be recreated or invalidated when widgets are detached, reparented, or reattached.

#### The libVLC 3 limitation

libVLC 3's Linux video embedding interface relies on **XWindow handles** (`winId()`) and does **not** provide native **Wayland subsurface** integration.

- Under **XWayland**, VLC embedding works because an X11 window handle exists.
- Under **native Wayland**, VLC cannot embed the same way — so it is disabled in the affected configurations.

#### The fallback: Qt Multimedia (FFmpeg)

QualCoder already ships **Qt Multimedia** as an alternative playback implementation using its **FFmpeg backend**. This keeps video playback available when libVLC cannot be used (native Wayland).

#### Timing and lifecycle issues

Some of the observed problems were **timing and lifecycle** bugs, not codec bugs:

- The application could attempt to populate or attach the video output **before** the corresponding native surface was ready.
- It could rely on **window handles that were no longer valid** after a widget was detached, reparented, or reattached.
- This manifested particularly during **Video Window detach/re-attach** testing on Fedora and Ubuntu.

The redesign therefore:

- Guards VLC to **X11 only** (with **Disable VLC** exposed/enforced in the Linux-only settings).
- Ensures the **video host** and its underlying window are ready before attaching/initializing video output.
- Uses **bounded asynchronous retries** instead of assuming widgets and native resources are immediately available.
- Adds Linux-only configuration options and a Linux-specific GUI (`Settings → Linux only`).

---

### Which backend is QualCoder using?

QualCoder chooses based on the Qt platform plugin and the Linux-only settings:

| Platform plugin | Session | VLC available? | Playback backend |
| :--- | :--- | :--- | :--- |
| `xcb` | X11 or XWayland | ✅ Yes (unless **Disable VLC** is checked) | libVLC or Qt Multimedia (FFmpeg) |
| `wayland` | Native Wayland | ❌ No (guarded / **Disable VLC** greyed out) | Qt Multimedia (FFmpeg) |

> **Note:** Running a Wayland session does **not** automatically mean the app uses the `wayland` plugin. Qt apps may run under XWayland (`xcb`) depending on environment variables, compositor defaults, or the **Force x11/xcb** setting.

---

### Checking your environment

```bash
# Session type (wayland or x11)
echo "$XDG_SESSION_TYPE"

# Qt platform plugin actually in use (may be unset → Qt default)
echo "$QT_QPA_PLATFORM"

# Compositor / desktop
echo "$XDG_CURRENT_DESKTOP"
echo "$WAYLAND_DISPLAY"
echo "$DISPLAY"
```

- If `XDG_SESSION_TYPE=wayland` **and** `QT_QPA_PLATFORM` is unset/`wayland` (and **Force x11/xcb** is off), QualCoder runs natively on Wayland → **VLC disabled, Qt Multimedia used**.
- If `QT_QPA_PLATFORM=xcb` or **Force x11/xcb** is enabled, QualCoder runs on X11/XCB → **VLC available** (unless explicitly disabled).

---

### Compositor / X11 backend reference

| Compositor | Default X11 Backend | Integration & Notes |
| :--- | :--- | :--- |
| **niri** | **xwayland-satellite** | Built-in on-demand integration since v25.08; creates sockets, exports `$DISPLAY`, and spawns/restarts `xwayland-satellite` automatically. |
| **GNOME (Mutter)** | **Native Xwayland** | Built-in rootless Xwayland managed directly by Mutter; spawns on demand by default. |
| **KDE Plasma (KWin)** | **Native Xwayland** | Built-in rootless Xwayland managed directly by KWin; supports X11 scaling options in Display settings. |
| **COSMIC (cosmic-comp)** | **Native Xwayland** | Built-in Xwayland integration managed by `cosmic-comp`. |
| **Sway** | **Native Xwayland** | Built-in via wlroots (`xwayland enable` by default; can be disabled in config). |
| **Hyprland** | **Native Xwayland** | Built-in via Aquamarine/wlroots (`xwayland` enabled by default; supports `force_zero_scaling`). |
| **River** | **Native Xwayland** | Built-in via wlroots if compiled with `-Dxwayland=true` (can also run `xwayland-satellite` externally if built without Xwayland). |
| **Labwc** | **Native Xwayland** | Built-in via wlroots; spawns Xwayland on demand when X11 clients connect. |
| **Wayfire** | **Native Xwayland** | Built-in via wlroots (`xwayland = true` in `[core]` config). |
| **Weston** | **Native Xwayland** | Built-in via `xwayland.so` module when enabled in `weston.ini`. |

---

### Verifying your backend

#### Check which Qt platform plugin is loaded

```bash
QT_DEBUG_PLUGINS=1 qualcoder 2>&1 | grep -i "platform"
```

You should see either `xcb` or `wayland` in the plugin loading output.

#### Check Qt Multimedia FFmpeg backend availability

QualCoder relies on Qt Multimedia's FFmpeg backend on native Wayland. Verify Qt can see it:

```bash
QT_MEDIA_BACKEND=ffmpeg qualcoder
```

> On most distributions the FFmpeg backend is the default on Linux. If playback fails on native Wayland, ensure your Qt 6 Multimedia package is installed (e.g. `qt6-multimedia` / `qt6-qtmultimedia`) and that FFmpeg libraries are present.

#### Check libVLC availability (X11 only)

```bash
# Confirm libvlc is installed
ldconfig -p | grep -i vlc

# Confirm VLC can run under X11
QT_QPA_PLATFORM=xcb vlc --version
```

If libVLC is missing, install it (`vlc`, `libvlc5`, `libvlc-dev`, etc.). QualCoder will still play video via Qt Multimedia, but the VLC option will not be offered.

---

### Common symptoms and what to try

#### 1. Video pane stays black on Wayland

- **Cause:** VLC cannot embed in native Wayland; or the surface was not ready when VLC tried to attach.
- **Fix:** Ensure you are on a build with the lifecycle fixes. Confirm QualCoder is using the `wayland` plugin (**Disable VLC** should be enforced/greyed out) and that Qt Multimedia/FFmpeg is available. If using VLC intentionally, enable **Force x11/xcb** in **Settings → Linux only** or launch with `QT_QPA_PLATFORM=xcb`. Restart the app.

#### 2. Videos freeze, glitch, or show artifacts

- **Cause:** Hardware decoding issues in the FFmpeg backend (driver/GPU-specific).
- **Fix:** In **Settings → Linux only → Video playback**, enable **Disable FFmpeg Hardware Decoding**, then restart QualCoder.

#### 3. Graphical problems (blank window, scaling, GL issues)

- **Cause:** Wayland/XCB or GLX integration mismatch.
- **Fix:** In **Settings → Linux only → Display**, try **Force x11/xcb** and/or **Enable GLX**. Restart QualCoder. If it does not help, revert the toggle and check your compositor's Xwayland status.

#### 4. VLC is greyed out / not selectable

- **Cause:** Expected on native Wayland — VLC is guarded to X11/XCB only.
- **Fix:** Use Qt Multimedia, or enable **Force x11/xcb** (if Xwayland is available for your compositor).

#### 5. Video window breaks after detach / re-attach

- **Cause:** Timing/lifecycle bug — video output attached to a stale or not-yet-ready native surface.
- **Fix:** Update to a build containing the redesign (bounded async retries + readiness checks). If it still reproduces, note the compositor, session type, backend (VLC vs. Qt Multimedia), and whether it happens on first detach or after several cycles.

#### 6. No playback at all, no error

- **Cause:** Missing multimedia backend or codec support.
- **Fix:** Verify FFmpeg backend. On X11, also verify libVLC. Check terminal output for plugin-loading errors. Try toggling **Disable FFmpeg Hardware Decoding**.

#### 7. niri users: `$DISPLAY` not set

- **Cause:** `xwayland-satellite` not running or not on `PATH`.
- **Fix:** Ensure niri ≥ 25.08 with xwayland-satellite installed; niri should spawn it on demand and export `$DISPLAY`. Check `echo $DISPLAY` in a terminal inside the session.

---

#### Reporting an issue

Please include:

1. **Distribution and version** (e.g. Fedora Workstation 45, Ubuntu 26.04, CachyOS).
2. **Desktop/compositor** and version (e.g. GNOME 49 / Mutter, KDE Plasma 6.x / KWin, niri 25.x).
3. **Session type:** `echo $XDG_SESSION_TYPE`.
4. **Qt platform plugin:** `QT_DEBUG_PLUGINS=1` output or `echo $QT_QPA_PLATFORM`.
5. **Settings → Linux only state:** whether **Force x11/xcb**, **Enable GLX**, **Disable FFmpeg Hardware Decoding**, and **Disable VLC** were enabled/disabled.
6. **Backend in use:** VLC or Qt Multimedia (FFmpeg).
7. **Reproduction steps**, including whether detach/re-attach is involved.
8. **Terminal output** (stderr) from launching QualCoder.
9. Whether the issue reproduces with `QT_QPA_PLATFORM=xcb` and/or `QT_QPA_PLATFORM=wayland`.

---

#### Status & tested configurations

##### Confirmed working

| Distribution | Edition / DE | Session | Backend tested | Result |
| :--- | :--- | :--- | :--- | :--- |
| Fedora Workstation 45 | GNOME | Wayland & X11/XCB | VLC (X11), Qt Multimedia (Wayland) | ✅ |
| Ubuntu 26.04 | GNOME | Wayland & X11/XCB | VLC (X11), Qt Multimedia (Wayland) | ✅ |
| CachyOS | niri | Wayland & X11/XCB | VLC (X11), Qt Multimedia (Wayland) | ✅ |

> CachyOS was tested with niri only (the contributor's daily driver), but the fix is expected to work across the other compositors Arch/CachyOS ship.

##### Pending

| Target | Notes |
| :--- | :--- |
| Fedora KDE | Different DE/compositor (KWin) |
| Ubuntu 24.04 | Older LTS |
| Linux Mint | Cinnamon — additional compatibility considerations |
| Windows 11 | Tested via [WinBoat](https://www.winboat.app/) (VM-based Windows environment); no easy access to a physical Windows PC |
| macOS | **Not tested** — no Apple Silicon Mac available; Intel Mac unavailable for Homebrew/Python testing (and Apple hardware is expensive in Brazil) |

##### Distribution selection rationale

The Linux distributions chosen for testing are not random. They follow a request to test **recent and widely used** distributions rather than obscure ones:

1. **Ubuntu** — one of the most widely used Linux distributions; testing two releases (26.04 and 24.04).
2. **Fedora** — already known to have issues with QualCoder; testing both main desktop editions, Workstation (GNOME) and KDE Plasma, which use different desktop environments and compositors.
3. **CachyOS** — currently ranked first on DistroWatch; Arch-based and the contributor's daily driver.
4. **Linux Mint** — currently ranked second on DistroWatch; Ubuntu/Debian-based with its own desktop environment, Cinnamon, which may introduce additional compatibility considerations.

> **Note:** DistroWatch rankings are based on page-hit statistics rather than actual installation numbers or market share, but they provide another reference point when selecting distributions.

---

#### Testing session logs (to be populated)

##### Fedora session

> *Populate with actual session output from Fedora Workstation (GNOME) and Fedora KDE Plasma.*

| Field | GNOME (Wayland) | GNOME (X11/XCB) | KDE Plasma (Wayland) | KDE Plasma (X11/XCB) |
| :--- | :--- | :--- | :--- | :--- |
| Fedora version | | | | |
| `echo $XDG_SESSION_TYPE` | | | | |
| `echo $QT_QPA_PLATFORM` | | | | |
| `echo $XDG_CURRENT_DESKTOP` | | | | |
| `QT_DEBUG_PLUGINS=1` platform | | | | |
| GUI: Force x11/xcb | | | | |
| GUI: Enable GLX | | | | |
| GUI: Disable FFmpeg HW Decode | | | | |
| GUI: Disable VLC | | | | |
| Manual env vars used | | | | |
| VLC result | | | | |
| Qt Multimedia (FFmpeg) result | | | | |
| Detach/re-attach result | | | | |
| Notes / errors | | | | |

```bash
# Fedora session diagnostics (to be populated)
```

---

##### Ubuntu session

> *Populate with actual session output from Ubuntu 26.04 and Ubuntu 24.04.*

| Field | 26.04 (Wayland) | 26.04 (X11/XCB) | 24.04 (Wayland) | 24.04 (X11/XCB) |
| :--- | :--- | :--- | :--- | :--- |
| Ubuntu version | | | | |
| `echo $XDG_SESSION_TYPE` | | | | |
| `echo $QT_QPA_PLATFORM` | | | | |
| `echo $XDG_CURRENT_DESKTOP` | | | | |
| `QT_DEBUG_PLUGINS=1` platform | | | | |
| GUI: Force x11/xcb | | | | |
| GUI: Enable GLX | | | | |
| GUI: Disable FFmpeg HW Decode | | | | |
| GUI: Disable VLC | | | | |
| Manual env vars used | | | | |
| VLC result | | | | |
| Qt Multimedia (FFmpeg) result | | | | |
| Detach/re-attach result | | | | |
| Notes / errors | | | | |

```bash
# Ubuntu session diagnostics (to be populated)
```

---

#### Related issues and PRs

- **#1675** — in progress; must be completed before further changes are made here.
- **#889** — pre-existing issue investigated alongside this work (with some AI assistance to better understand parts of what was happening).

---

#### Notes

- VLC is intentionally **disabled on native Wayland** in the affected configuration; Qt Multimedia (FFmpeg) handles playback there.
- The redesign covers `code_av`, `view_av`, and timing issues around populating `subsurface`/`video_output` and `video_host`, plus configuration-system changes (including Linux-only options and a Linux-specific GUI under **Settings → Linux only**).
- Always try the automatic **Linux only** settings first; use environment variables manually only when needed.
- This document will be updated as Fedora KDE, Ubuntu 24.04, Linux Mint, Windows, and macOS results come in.

---

*AI was used in drafting parts of this document; the underlying changes and their behaviour are understood by the author, though some explanations were refined with AI assistance.*