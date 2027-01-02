# QualCoder Troubleshooting Guide

## Linux Video Playback

> **Scope:** Video playback, video embedding, and video window lifecycle issues on Linux, with a focus on Wayland vs. X11/XCB, libVLC, and the Qt Multimedia (FFmpeg) fallback.
>
> **Status:** Confirmed working on Fedora Workstation 45 (GNOME), Ubuntu 26.04, CachyOS (niri), Fedora 45 KDE, and Linux Mint 27 in the configurations listed below. Windows, and macOS results are pending. See [Status & tested configurations](#status--tested-configurations).

**Contents**

- [Quick fixes](#quick-fixes)
- [Configuration: Automatic (GUI) vs. Manual (Environment Variables)](#configuration-automatic-gui-vs-manual-environment-variables)
- [Distro Configuration](#distro-configuration)
- [Checking your environment](#checking-your-environment)
- [Which backend is QualCoder using?](#which-backend-is-qualcoder-using)
- [Verifying your backend](#verifying-your-backend)
- [Why?](#why?)
- [Compositor / X11 backend reference](#compositor--x11-backend-reference)
- [Common symptoms and what to try](#common-symptoms-and-what-to-try)
- [Reporting an issue](#reporting-an-issue)
- [Status & tested configurations](#status--tested-configurations)
- [Related issues and PRs](#related-issues-and-prs)
- [Notes](#notes)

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

#### Distro Configuration

Essentially, you'll need to guarantee that you have the following so QualCoder runs flawlessly on your machine:

- The Qt 6 interface for Wayland (`qt6-wayland`)
- `vlc` and its codecs/libs
- `ffmpeg` and its codecs/libs
- Qt 6 version of `libxcursor` — for allowing use of the `xcb` backend on Linux
  - Some Qt libraries - may not come pre-installed

>[!warning]
> The names and locations of packages may vary from distro to distro, so please do your due diligence and check whether any name was changed or differs from this document, and please warn us.

##### Fedora setup

Fedora has some quirks related to proprietary drivers and codecs, so enabling RPM Fusion non-free is **REQUIRED**.
> [!Warning]
> Tested with Fedora 45 Workstation and Fedora 45 KDE


```bash

# Fedora setup commands
sudo dnf update
sudo dnf config-manager setopt fedora-cisco-openh264.enabled=1
sudo dnf install https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-$(rpm -E %fedora).noarch.rpm https://mirrors.rpmfusion.org/nonfree/fedora/rpmfusion-nonfree-release-$(rpm -E %fedora).noarch.rpm
sudo dnf install vlc vlc-plugins-freeworld ffmpeg ffmpeg-libs openssl-libs xdpyinfo libXxf86dga xcb-util-cursor qt6-wayland --skip-broken --skip-unavailable

```

---

##### Debian/Ubuntu

> [!Warning]
> Tested with Ubuntu-based distros (Ubuntu itself and Mint); Debian's (or other Debian-based distros') repositories may have different package names.

```bash
# Ubuntu-based/Debian setup command
sudo apt update && sudo apt upgrade -y
sudo apt install vlc ffmpeg libxcb-cursor0 qt6-wayland libqt6openglwidgets6 libqt6sql6 libqt6sql6-sqlite libqt6test6 libqt6xml6 libqt6widgets6 -y
```

---

##### Arch
> [!Warning]
> Tested with CachyOS + niri

```bash
# Arch-based/CachyOS setup command
sudo pacman -Syu vlc vlc-plugins-all ffmpeg xcb-util-cursor qt6-base qt6-wayland openssl xorg-xdpyinfo libxxf86dga
```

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

### Which backend is QualCoder using?

QualCoder chooses based on the Qt platform plugin and the Linux-only settings:

| Platform plugin | Session | VLC available? | Playback backend |
| :--- | :--- | :--- | :--- |
| `xcb` | X11 or XWayland | ✅ Yes (unless **Disable VLC** is checked) | libVLC or Qt Multimedia (FFmpeg) |
| `wayland` | Native Wayland | ❌ No (guarded / **Disable VLC** greyed out) | Qt Multimedia (FFmpeg) |

> **Note:** Running a Wayland session does **not** automatically mean the app uses the `wayland` plugin. Qt apps may run under XWayland (`xcb`) depending on environment variables, compositor defaults, or the **Force x11/xcb** setting.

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

### Why?

In short, **Linux behaves differently**.

Linux multimedia support differs from Windows and macOS in several ways:

- **Fragmented multimedia stack.** Mature frameworks exist (FFmpeg, GStreamer, VLC), but codec availability, hardware acceleration, and integration vary by distribution, installed plugins, drivers, and licensing.
- **Platform-specific implementations.** Windows and macOS have their own multimedia frameworks; behaviour is not necessarily identical across operating systems.
- **Native window/surface management.** Qt abstracts much of this, but the underlying window systems (**X11** and **Wayland**) have different resource lifecycles and rendering mechanisms. A `QWidget` existing does **not** mean its native window handle or rendering surface is ready for an external multimedia component. These resources can be recreated or invalidated when widgets are detached, reparented, or reattached.

##### The libVLC 3 limitation

libVLC 3's Linux video embedding interface relies on **XWindow handles** (`winId()`) and does **not** provide native **Wayland subsurface** integration.

- Under **XWayland**, VLC embedding works because an X11 window handle exists.
- Under **native Wayland**, VLC cannot embed the same way — so it is disabled in the affected configurations.

##### The fallback: Qt Multimedia (FFmpeg)

QualCoder already ships **Qt Multimedia** as an alternative playback implementation using its **FFmpeg backend**. This keeps video playback available when libVLC cannot be used (native Wayland).

##### Timing and lifecycle issues

Some of the previously (pre #1929) observed problems were **timing and lifecycle** bugs, not codec bugs:

- The application could attempt to populate or attach the video output **before** the corresponding native surface was ready.
- It could rely on **window handles that were no longer valid** after a widget was detached, reparented, or reattached.
- This manifested particularly during **Video Window detach/re-attach** testing on Fedora and Ubuntu.

The redesign therefore:

- Guards VLC to **X11 only** (with **Disable VLC** exposed/enforced in the Linux-only settings).
- Ensures the **video host** and its underlying window are ready before attaching/initializing video output.
- Uses **bounded asynchronous retries** instead of assuming widgets and native resources are immediately available.
- Adds Linux-only configuration options and a Linux-specific GUI (`Settings → Linux only`).


---

### Compositor / X11 backend reference

Different compositors or Desktop Managers (DMs) deal with Xwayland (Wayland's X11 compatibility layer) differently. Below one can find a **non-exhaustive** list of famous DMs and compositors and how to allow them to use Xwayland.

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
> This table is AI-generated; please do your due diligence (test and research) to see what works. If anything is wrong, please contact us.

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

|Distro|Processor|GPU|Desktop Manager/Visual Shell|Compositor|Display|Video|
|---|---|---|---|---|---|---|
|CachyOS|i7-8550U|NVidia MX150 (~GTX GT 1030¹) + Intel UHD 620|Noctalia|niri|Wayland|[here](https://youtu.be/d0_Ok8s1ZSk)²
|Linux Mint|i7-10700|NVidia RTX 5060Ti³|Cinammon|Muffin|x11⁴|[here](https://youtu.be/i9eK523J6vA)
|Fedora KDE|i7-10700|NVidia RTX 5060Ti|KDE Plasma|Kwin|Wayland|[here](https://youtu.be/m1yC5YpzwOc)
|Fedora Wokstation|i7-10700|NVidia RTX 5060Ti|GNOME|mutter|Wayland|[here](https://youtu.be/-cklza2p2Iw)
|Ubuntu 26.04|i7-10700|NVidia RTX 5060Ti|GNOME|mutter|Wayland|[here](https://youtu.be/EEZqvcE4vdI)
> Notes:
> 1. The MX 150 is a Laptop onlt GPU it's closest quivalent is a GT 1030, althought with more VRAM overall (2 or 4 Gb) 
> 2. This video contain also some explantaions about what I did
> 3. This PC has its iGPU BIOS/UEFI disabled
> 4. Mint 27 deafult session is x11 on Cinammon, althought Wayland is supported via muffin

##### Pending

| OS/Hardware constraints | Notes |
| :--- | :--- |
| Windows 11 | Tested via [WinBoat](https://www.winboat.app/) (VM-based Windows environment); WIP; video WIP. |
| macOS | **Not tested** — no Apple Silicon Mac available; Intel Mac unavailable for Homebrew/Python testing (and Apple hardware is expensive in Brazil). |
| AMD GPU Tests | For broader compatibility checks - AMD tend to not be problemattic, but for sanity it may be checked |
---

#### Related issues and PRs

- [**#1675**](https://github.com/ccbogel/QualCoder/issue/1675/) - report of CachyOS (Arch-based) issues
- [**#889**](https://github.com/ccbogel/QualCoder/issue/889/) - longstanding Fedora issue
- [**#1929**](https://github.com/ccbogel/QualCoder/pull/1929/) - PR that added this document

---

#### Notes

- VLC is intentionally **disabled on native Wayland** in the affected configuration; Qt Multimedia (FFmpeg) handles playback there.
- The redesign covers `code_av`, `view_av`, and timing issues around populating `subsurface`/`video_output` and `video_host`, plus configuration-system changes (including Linux-only options and a Linux-specific GUI under **Settings → Linux only**).
- Always try the automatic **Linux only** settings first; use environment variables manually only when needed.
- This document will be updated as Fedora KDE, Ubuntu 24.04, Linux Mint, Windows, and macOS results come in.

---

*AI was used in drafting parts of this document; the underlying changes and their behaviour are understood by the author, though some explanations were refined with AI assistance.*