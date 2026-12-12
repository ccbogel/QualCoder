# -*- coding: utf-8 -*-

"""
This file is part of QualCoder.

QualCoder is free software: you can redistribute it and/or modify it under the
terms of the GNU Lesser General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later version.

QualCoder is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
See the GNU Lesser General Public License for more details.

You should have received a copy of the GNU Lesser General Public License along with QualCoder.
If not, see <https://www.gnu.org/licenses/>.

Cross-platform CJK font fallback helpers for Pillow/WordCloud and Matplotlib.
"""

from contextlib import contextmanager
from functools import lru_cache
import logging
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
from typing import Optional

logger = logging.getLogger(__name__)

_CJK_RE = re.compile(
    r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]"
)

_LINUX_CJK_CANDIDATES = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/wenquanyi/wqy-zenhei/wqy-zenhei.ttc",
    "/usr/share/fonts/wenquanyi/wqy-microhei/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
)

_WINDOWS_CJK_CANDIDATES = (
    "msyh.ttc",
    "msyh.ttf",
    "simhei.ttf",
    "simsun.ttc",
    "Deng.ttf",
    "YuGothR.ttc",
    "meiryo.ttc",
    "malgun.ttf",
)

_MACOS_CJK_CANDIDATES = (
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
)

# Grouped by script (Chinese, Japanese, Korean) so each OS picks one primary
# family per script (e.g. Microsoft YaHei + Yu Gothic + Malgun Gothic on Windows)
# without pulling in lower-priority duplicates that may lack normal/bold weights.
_MATPLOTLIB_CJK_FAMILY_GROUPS = (
    (
        "Noto Sans CJK SC",
        "Noto Sans SC",
        "Source Han Sans SC",
        "PingFang SC",
        "Hiragino Sans GB",
        "STHeiti",
        "Microsoft YaHei",
        "SimHei",
        "Microsoft JhengHei",
        "PingFang TC",
        "WenQuanYi Zen Hei",
        "WenQuanYi Micro Hei",
    ),
    (
        "Noto Sans CJK JP",
        "Noto Sans JP",
        "Source Han Sans JP",
        "Hiragino Sans",
        "Yu Gothic",
        "Meiryo",
        "MS Gothic",
        "IPAexGothic",
        "IPAGothic",
    ),
    (
        "Noto Sans CJK KR",
        "Noto Sans KR",
        "Source Han Sans KR",
        "Apple SD Gothic Neo",
        "Malgun Gothic",
        "NanumGothic",
        "UnDotum",
    ),
)

_MATPLOTLIB_CJK_FALLBACK_FAMILIES = (
    "Noto Sans CJK TC",
    "Source Han Sans TC",
    "Arial Unicode MS",
)

_MATPLOTLIB_CJK_FAMILIES = tuple(
    dict.fromkeys(
        fam
        for group in (*_MATPLOTLIB_CJK_FAMILY_GROUPS, _MATPLOTLIB_CJK_FALLBACK_FAMILIES)
        for fam in group
    )
)


def contains_cjk(text: Optional[str]) -> bool:
    """Return True if *text* contains Chinese, Japanese, or Korean characters."""
    return bool(text and _CJK_RE.search(text))


def _can_load_pillow_font(path: Path) -> bool:
    """Verify Pillow can open *path* as a TrueType/OpenType font."""
    try:
        from PIL import ImageFont
        ImageFont.truetype(str(path), size=16)
        return True
    except Exception:
        return False


def _platform_cjk_candidates() -> list[Path]:
    """Build ordered candidate font paths for the current OS."""
    system = platform.system()
    paths: list[Path] = []
    if system == "Windows":
        windir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        local_fonts = Path.home() / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts"
        for name in _WINDOWS_CJK_CANDIDATES:
            paths.append(windir / name)
            paths.append(local_fonts / name)
    elif system == "Darwin":
        for p in _MACOS_CJK_CANDIDATES:
            paths.append(Path(p))
    else:
        for p in _LINUX_CJK_CANDIDATES:
            paths.append(Path(p))
        fc_match = shutil.which("fc-match")
        if fc_match:
            for query in (":lang=zh-cn", ":lang=zh", ":lang=ja", ":lang=ko"):
                try:
                    out = subprocess.check_output(
                        [fc_match, "-f", "%{file}\n", query],
                        stderr=subprocess.DEVNULL,
                        text=True,
                        timeout=2,
                    ).strip()
                    if out:
                        paths.append(Path(out))
                except Exception:
                    continue
    return paths


@lru_cache(maxsize=1)
def find_cjk_font_path() -> Optional[Path]:
    """Return the first usable system TrueType/OpenType CJK font path, or None."""
    seen = set()
    for candidate in _platform_cjk_candidates():
        if candidate in seen or not candidate.is_file():
            continue
        seen.add(candidate)
        if _can_load_pillow_font(candidate):
            return candidate
    return None


def resolve_font_path(text: Optional[str], default_font_path: Path) -> Path:
    """Return a CJK-capable font when *text* contains CJK characters; else *default_font_path*."""
    if contains_cjk(text):
        cjk_font = find_cjk_font_path()
        if cjk_font is not None:
            return cjk_font
    return default_font_path


@lru_cache(maxsize=1)
def find_matplotlib_cjk_families() -> tuple[str, ...]:
    """Discover installed Matplotlib font families covering Chinese, Japanese,
    and Korean scripts without mutating global ``matplotlib.rcParams``.

    Returns an immutable tuple of available family names (empty if none found).
    """
    try:
        from matplotlib import font_manager
    except Exception:
        return ()

    installed_names = {f.name for f in font_manager.fontManager.ttflist}
    chosen: list[str] = []
    for group in _MATPLOTLIB_CJK_FAMILY_GROUPS:
        for fam in group:
            if fam in installed_names:
                if fam not in chosen:
                    chosen.append(fam)
                break

    if not chosen:
        for fam in _MATPLOTLIB_CJK_FALLBACK_FAMILIES:
            if fam in installed_names:
                chosen.append(fam)
                break

    # On Linux, .ttc fonts (e.g. NotoSansCJK-Regular.ttc / wqy-zenhei.ttc) may not
    # be indexed in older matplotlib font caches unless explicitly registered.
    if not chosen:
        cjk_file = find_cjk_font_path()
        if cjk_file is not None:
            try:
                font_manager.fontManager.addfont(str(cjk_file))
                prop = font_manager.FontProperties(fname=str(cjk_file))
                fam_name = prop.get_name()
                if fam_name:
                    chosen.append(fam_name)
            except Exception as err:
                logger.debug("Could not register CJK font %s for matplotlib: %s", cjk_file, err)

    return tuple(chosen)


@contextmanager
def matplotlib_cjk_font_context():
    """Temporarily append installed CJK font families to ``rcParams['font.family']``
    as per-glyph fallbacks inside a local ``matplotlib.rc_context``.

    Appending to ``font.family`` (rather than ``font.sans-serif``) keeps the
    primary font (e.g. ``DejaVu Sans``) first while letting Matplotlib 3.6+ fall
    back per glyph for Chinese, Japanese, and Korean text. ``font.sans-serif``,
    ``axes.unicode_minus``, and global ``rcParams`` outside the context are left
    completely unchanged.
    """
    cjk_families = find_matplotlib_cjk_families()
    if not cjk_families:
        yield
        return
    try:
        import matplotlib
    except Exception:
        yield
        return

    current_family = matplotlib.rcParams.get("font.family", ["sans-serif"])
    if isinstance(current_family, str):
        base_families = [current_family]
    else:
        base_families = list(current_family)

    merged_families = list(base_families)
    for fam in cjk_families:
        if fam not in merged_families:
            merged_families.append(fam)

    with matplotlib.rc_context({"font.family": merged_families}):
        yield


def apply_cjk_font_fallback_to_texts(texts) -> None:
    """Append installed CJK font families to Matplotlib ``Text`` artists returned
    by ``nx.draw_networkx_labels()`` while keeping each artist's primary font first.

    Because NetworkX documents ``font_family`` as ``str | dict`` rather than a
    list, updating the returned ``Text`` artists avoids relying on undocumented
    NetworkX list handling while preserving the primary font and font weight.
    """
    cjk_families = find_matplotlib_cjk_families()
    if not cjk_families or not texts:
        return

    artists = texts.values() if isinstance(texts, dict) else texts
    for text in artists:
        current = text.get_fontfamily()
        if isinstance(current, str):
            families = [current]
        else:
            families = list(current)
        updated = list(families)
        for fam in cjk_families:
            if fam not in updated:
                updated.append(fam)
        if updated != families:
            text.set_fontfamily(updated)
