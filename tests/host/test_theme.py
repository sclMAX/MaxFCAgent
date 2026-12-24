"""S6 chat theme tokens (freecad/maxfcagent/chat/theme.py): every color follows the active palette."""

import os
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent.chat import theme  # noqa: E402

DARK = {
    "window": (37, 42, 58), "base": (28, 32, 48), "alternate_base": (44, 50, 68), "text": (87, 199, 217),
    "window_text": (220, 224, 232), "button": (58, 74, 102), "button_text": (230, 234, 240),
    "highlight": (48, 140, 198), "highlighted_text": (255, 255, 255), "mid": (70, 76, 94),
    "placeholder_text": (120, 128, 146),
}
LIGHT = {
    "window": (239, 239, 239), "base": (255, 255, 255), "alternate_base": (247, 247, 247), "text": (20, 20, 20),
    "window_text": (20, 20, 20), "button": (225, 225, 225), "button_text": (20, 20, 20),
    "highlight": (48, 140, 198), "highlighted_text": (255, 255, 255), "mid": (160, 160, 160),
    "placeholder_text": (128, 128, 128),
}


def luminance(rgb):
    def channel(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def parse(hex_color):
    return tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))


class ProviderColorTest(unittest.TestCase):
    def test_each_agent_has_its_own_and_the_others_one_by_kind(self):
        ids = ("claude", "codex", "gemini", "antigravity", "api:1", "custom")
        self.assertEqual(len({theme.provider_color(i) for i in ids}), len(ids))
        self.assertEqual(theme.provider_color("api:1"), theme.provider_color("api:2"))
        self.assertEqual(theme.provider_color("custom"), theme.provider_color("custom:1"))


class ThemeTokensTest(unittest.TestCase):
    def test_dark_and_light_palettes_are_detected_from_the_base_color(self):
        self.assertTrue(theme.tokens(DARK)["is_dark"])
        self.assertFalse(theme.tokens(LIGHT)["is_dark"])

    def test_palette_roles_pass_through_as_hex(self):
        t = theme.tokens(DARK)
        self.assertEqual(t["base"], "#1c2030")
        self.assertEqual(t["text"], "#57c7d9")
        self.assertEqual(t["accent"], "#308cc6")
        self.assertEqual(t["accent_text"], "#ffffff")

    def test_blends_sit_between_their_two_roles(self):
        self.assertEqual(theme.blend((0, 0, 0), (255, 255, 255), 0.0), (0, 0, 0))
        self.assertEqual(theme.blend((0, 0, 0), (255, 255, 255), 1.0), (255, 255, 255))
        self.assertEqual(theme.blend((0, 0, 0), (200, 100, 50), 0.5), (100, 50, 25))

    def test_derived_tokens_change_with_the_palette(self):
        dark, light = theme.tokens(DARK), theme.tokens(LIGHT)
        for key in ("user_bubble", "agent_bubble", "border", "muted", "code_bg"):
            self.assertNotEqual(dark[key], light[key], key)

    def test_every_token_is_a_hex_color_except_is_dark(self):
        for palette in (DARK, LIGHT):
            for key, value in theme.tokens(palette).items():
                if key != "is_dark":
                    self.assertRegex(value, r"^#[0-9a-f]{6}$", key)

    def test_text_and_semantic_tints_stay_readable_on_both_palettes(self):
        for palette in (DARK, LIGHT):
            t = theme.tokens(palette)
            for bg in ("base", "user_bubble", "agent_bubble"):
                self.assertGreaterEqual(contrast(parse(t["text"]), parse(t[bg])), 4.5, bg)
                for tint in ("error", "warning", "success"):
                    self.assertGreaterEqual(contrast(parse(t[tint]), parse(t[bg])), 3.0, (tint, bg))
            self.assertGreaterEqual(contrast(parse(t["muted"]), parse(t["base"])), 3.0)
            self.assertGreaterEqual(contrast(parse(t["accent_text"]), parse(t["accent"])), 3.0)

    def test_stylesheet_probes_override_a_palette_the_theme_did_not_set(self):
        # FreeCAD themes are an application stylesheet; the QPalette stays the desktop's (here dark).
        qss_light = dict(LIGHT, base=(250, 250, 250), text=(30, 30, 30))
        probes = {
            # FreeCAD.qss paints the main background on QMainWindow/QDockWidget, not on plain QWidgets:
            # a plain widget keeps the desktop's dark window color and only gets the text color.
            "widget": dict(qss_light, window=DARK["window"], window_text=(26, 26, 26)),
            "dock": dict(qss_light, window=(240, 240, 240), window_text=(26, 26, 26)),
            "text_edit": dict(qss_light, base=(255, 255, 255), text=(26, 26, 26), highlight=(42, 130, 218),
                              highlighted_text=(255, 255, 255)),
            "button": dict(qss_light, button=(224, 224, 224), button_text=(17, 17, 17)),
        }
        roles = theme.overlay_roles(DARK, probes)
        self.assertEqual((roles["window"], roles["window_text"]), ((240, 240, 240), (26, 26, 26)))
        self.assertEqual((roles["base"], roles["text"]), ((255, 255, 255), (26, 26, 26)))
        self.assertEqual((roles["highlight"], roles["highlighted_text"]), ((42, 130, 218), (255, 255, 255)))
        self.assertEqual((roles["button"], roles["button_text"]), ((224, 224, 224), (17, 17, 17)))
        # The palette's dark alternate base, mid and placeholder would clash with the light base: derived instead.
        self.assertEqual(roles["alternate_base"], (255, 255, 255))
        self.assertNotEqual(roles["placeholder_text"], DARK["placeholder_text"])
        t = theme.tokens(roles)
        self.assertFalse(t["is_dark"])
        self.assertGreaterEqual(contrast(parse(t["text"]), parse(t["agent_bubble"])), 4.5)
        self.assertGreaterEqual(contrast(parse(t["muted"]), parse(t["base"])), 3.0)

    def test_without_probes_the_palette_passes_through(self):
        self.assertEqual(theme.overlay_roles(DARK, None), DARK)
        self.assertEqual(theme.overlay_roles(DARK, {}), DARK)

    def test_missing_roles_raise_instead_of_guessing(self):
        with self.assertRaises(KeyError):
            theme.tokens({"base": (0, 0, 0)})


if __name__ == "__main__":
    unittest.main()
