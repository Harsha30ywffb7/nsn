import unittest,theme
class PaletteTest(unittest.TestCase):
    def test_all_presets_and_valid_custom(self):
        for k in theme.PALETTES:
            colors=theme.palette({'desktop_theme':k})
            self.assertEqual(len(colors),5)
            self.assertTrue(all(theme.valid(x) for x in colors))
        custom=theme.palette(dict(desktop_theme='Custom',desktop_side='#101820',desktop_surface='#FFEBCD',desktop_accent='#77AA99'))
        self.assertEqual(custom[0],'#101820');self.assertEqual(custom[1],'#FFEBCD')
    def test_invalid_custom_falls_back_and_contrast(self):
        self.assertEqual(theme.palette(dict(desktop_theme='Custom',desktop_side='bad')),theme.PALETTES['Navy & Sand'])
        self.assertEqual(theme.contrast_ink('#142941'),'#FFFFFF')
        self.assertEqual(theme.contrast_ink('#FAF1E4'),'#171717')
