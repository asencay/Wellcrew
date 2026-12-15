"""Renk düzenleri: her düzen aynı renkleri tanımlar, yazılar okunur, ölçüm renkleri kartın üstünde seçilir ve
Streamlit'in config.toml'daki renkleri tokens.py ile aynıdır."""
import tomllib
from pathlib import Path

import pytest

from wellcrew.ui import tokens

ROOT = Path(__file__).resolve().parents[1]
METRICS = ("hrv", "heart", "sleep", "steps", "fuel", "body")
STATUS = ("low", "mid", "good")


def _lum(hex_color):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    h = hex_color.lstrip("#")
    r, g, b = (lin(int(h[i:i + 2], 16)) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_every_palette_defines_the_same_colors():
    keys = set(tokens.PALETTES[tokens.DEFAULT_PALETTE])
    for name, palette in tokens.PALETTES.items():
        assert set(palette) == keys, name
    assert set(tokens.METRIC_COLOR.values()) <= keys


@pytest.mark.parametrize("name", sorted(tokens.PALETTES))
def test_palette_is_readable(name):
    p = tokens.PALETTES[name]
    assert contrast(p["ink"], p["surface"]) >= 7
    for ground in ("surface", "bg", "inset"):
        assert contrast(p["ink2"], p[ground]) >= 4.5, ground
    assert contrast(p["coach_ink"], p["coach"]) >= 7
    assert contrast(p["coach_ink2"], p["coach"]) >= 4.5
    assert contrast(p["accent_ink"], p["accent"]) >= 4.5
    for key in METRICS + STATUS + ("accent",):
        assert contrast(p[key], p["surface"]) >= 3, key


def test_metric_colors_differ():
    p = tokens.PALETTES[tokens.DEFAULT_PALETTE]
    assert len({p[k] for k in METRICS}) == len(METRICS)
    assert tokens.metric_color("sleep_hours") == tokens.C["sleep"]
    assert tokens.metric_color("bilinmeyen") == tokens.C["accent"]


def test_streamlit_config_matches_tokens():
    theme = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))["theme"]
    for key, value in tokens.streamlit_theme(tokens.DEFAULT_PALETTE).items():
        assert theme[key].upper() == value.upper(), key
