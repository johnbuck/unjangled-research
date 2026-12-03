"""Theme contract checks: the demo rendered under neutral and under a second
theme folder differs in the :root block, font family, footer label, logo
presence, and motif presence with no code change; a malformed theme.json
raises a ValueError naming the bad key; a theme whose fonts.css or logo
resolves outside its folder (../ path, absolute path, or symlink) fails
to load naming the field, while subfolder assets still load; the shipped
CSS carries no hex literal; generated output stays free of external
references; every shipped theme's embedded fonts percent-decode and
base64-decode to valid WOFF.

Shipped themes (E4-R1, E4-R2): every folder under themes/ loads through the
contract with a qa.mode of light or dark and a fonts.css that resolves
inside its folder and fetches nothing; a licence file sits beside any
embedded font; every text/background pair the report CSS paints clears the
WCAG floors the theme gate itself enforces (scripts/check_theme.py
CONTRAST_FLOORS, read here rather than restated); and the shipped looks sit
apart in surface, accent and secondary colour, type family and footer label,
so no two are a token swap of near-identical colours.
"""
import base64
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
SCRIPTS = os.path.join(ROOT, "scripts")
RENDER_CSS = os.path.join(ROOT, "assets", "render")
THEMES_DIR = os.path.join(ROOT, "themes")
ALT = os.path.join(HERE, "fixtures", "themes", "alt")

HEX_IN_CSS = re.compile(r"#[0-9a-fA-F]{3,8}\b")
FONT_DATA_URI = re.compile(r"url\(data:font/woff;base64,([A-Za-z0-9+/=%]+)\)")
CSS_URL = re.compile(r"url\(\s*([^)]*)")

sys.path.insert(0, SCRIPTS)
from check_theme import CONTRAST_FLOORS  # noqa: E402

# The one pair list the gate enforces (story 4.2); the shipped set is held
# to it here through this module's own WCAG arithmetic, so the gate's
# formula and the test's must agree for a theme to pass both.
SHIPPED_MODES = {"neutral": "light", "paper": "light", "slate": "light", "ink": "dark"}


def shipped_theme_names():
    """Every folder under themes/ holding a theme.json, sorted."""
    return sorted(n for n in os.listdir(THEMES_DIR)
                  if os.path.isfile(os.path.join(THEMES_DIR, n, "theme.json")))


def _token(colors, name):
    """colors[name], resolving a `key[i]` tint reference."""
    if "[" in name:
        key, idx = name[:-1].split("[")
        return colors[key][int(idx)]
    return colors[name]


def _contrast(fg, bg):
    """WCAG 2.x contrast ratio of two #RRGGBB colours."""
    def lum(h):
        def lin(byte):
            c = int(byte, 16) / 255
            return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        return 0.2126 * lin(h[1:3]) + 0.7152 * lin(h[3:5]) + 0.0722 * lin(h[5:7])
    a, b = lum(fg), lum(bg)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def _de76(a, b):
    """CIE76 colour distance (Euclidean in CIE L*a*b*, sRGB, D65) of two
    #RRGGBB colours; about 2.3 is one just-noticeable step."""
    def lab(h):
        r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))

        def f(c):
            return c ** (1 / 3) if c > 0.008856 else 7.787 * c + 16 / 116

        x = f((0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047)
        y = f((0.2126 * r + 0.7152 * g + 0.0722 * b) / 1.00000)
        z = f((0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883)
        return (116 * y - 16, 500 * (x - y), 200 * (y - z))
    return math.sqrt(sum((p - q) ** 2 for p, q in zip(lab(a), lab(b))))


def run_demo(d, theme=None):
    cmd = [sys.executable, os.path.join(SCRIPTS, "render_lib.py"), "--demo", d]
    if theme:
        cmd += ["--theme", theme]
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    with open(os.path.join(d, "demo-page.html"), encoding="utf-8") as f:
        page_html = f.read()
    with open(os.path.join(d, "demo-deck.html"), encoding="utf-8") as f:
        deck_html = f.read()
    return page_html, deck_html


def _root_block(text):
    i = text.index(":root{")
    return text[i:text.index("}", i)]


def test_neutral_theme_helpers():
    sys.path.insert(0, SCRIPTS)
    from theme import load_theme, css_vars, font_css, logo_data_uri, footer_label
    t = load_theme("neutral")
    block = css_vars(t)
    assert block.startswith(":root{--rf-surface:#FFFFFF")
    assert "--rf-accent:#4F46E5" in block and '"Lato"' in block
    fonts = font_css(t)
    assert fonts.lstrip().startswith("@font-face") and "Lato Brand" not in fonts
    assert logo_data_uri(t) is None
    assert footer_label(t, "Report", "Q4") == "Report — Q4"


def test_alt_theme_changes_rendered_output():
    with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
        n_page, n_deck = run_demo(d1)
        a_page, a_deck = run_demo(d2, ALT)
        for neutral, alt in ((n_page, a_page), (n_deck, a_deck)):
            n_root, a_root = _root_block(neutral), _root_block(alt)
            assert n_root != a_root, ":root block did not follow the theme"
            assert "--rf-accent:#4F46E5" in n_root
            assert "--rf-accent:#1E6B3A" in a_root
            assert '"Lato"' in n_root and '"Iowan Old Style"' in a_root
        assert "@font-face" in n_page and "@font-face" not in a_page
        assert "Sample Research Dashboard — Sample data" in n_page
        assert "Sample data · Sample Research Dashboard" in a_page
        assert 'src="data:image/svg+xml;base64,' in a_page and 'class="rf-logo"' in a_page
        assert 'data:image' not in n_page
        assert 'data:image/svg+xml;base64,' in a_deck
        for neutral in (n_page, n_deck):
            assert 'class="motif"' in neutral, "neutral must render the motif grid"
        for alt in (a_page, a_deck):
            assert 'class="motif"' not in alt, "alt disables the motif"


def test_malformed_theme_names_bad_key():
    sys.path.insert(0, SCRIPTS)
    from theme import load_theme
    breakages = [
        ("colors.accent_tints", lambda t: t["colors"].__setitem__("accent_tints", ["#EEEEEE"]), ""),
        ("colors.accent", lambda t: t["colors"].__setitem__("accent", "blue"), ""),
        ("colors.secondary_tints", lambda t: t["colors"].__setitem__("secondary_tints", ["#111111", "#222222", "#333333", "#444444", "x"]), ""),
        ("footer", lambda t: t.pop("footer"), ""),
        ("motif.line", lambda t: t["motif"].__setitem__("line", "#XYZXYZ"), ""),
        ("motif.ratio", lambda t: t["motif"].__setitem__("ratio", 2), ""),
        ("fonts.family", lambda t: t["fonts"].__setitem__("family", ""), ""),
        ("qa.mode", lambda t: t["qa"].pop("mode"), "missing key"),
        ("qa.mode", lambda t: (t["qa"].pop("mode"),
                               t["qa"].__setitem__("forbid_dark_surfaces", True)),
         'missing key -- replace "forbid_dark_surfaces": true with "mode": "light", '
         'or "mode": "dark" for a dark theme'),
        ("qa.mode", lambda t: t["qa"].__setitem__("mode", "blue"),
         'expected "light" or "dark", got \'blue\''),
        ("qa.mode", lambda t: t["qa"].__setitem__("mode", True),
         "expected a non-empty string"),
    ]
    for key_path, break_it, phrase in breakages:
        with tempfile.TemporaryDirectory() as d:
            for fn in os.listdir(ALT):
                shutil.copyfile(os.path.join(ALT, fn), os.path.join(d, fn))
            path = os.path.join(d, "theme.json")
            with open(path, encoding="utf-8") as f:
                t = json.load(f)
            break_it(t)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(t, f)
            raised = ""
            try:
                load_theme(d)
            except ValueError as e:
                raised = str(e)
            assert key_path in raised, f"{key_path} not named in error: {raised!r}"
            if phrase:
                assert phrase in raised, (key_path, phrase, raised)


def test_theme_assets_stay_in_the_theme_folder():
    """A theme whose fonts.css or logo resolves outside its folder — a ../
    relative path, an absolute path, or a symlink pointing out — fails to
    load with a ValueError naming the field; assets in subfolders of the
    theme folder still load and read back."""
    sys.path.insert(0, SCRIPTS)
    from theme import font_css, load_theme, logo_data_uri

    font_css_text = "@font-face{font-family:'X';src:url(data:font/woff;base64,AAAA);}\n"
    svg_text = "<svg xmlns='http://www.w3.org/2000/svg'></svg>"
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "outside.css"), "w", encoding="utf-8") as f:
            f.write(font_css_text)
        with open(os.path.join(tmp, "outside.svg"), "w", encoding="utf-8") as f:
            f.write(svg_text)

        def make_theme(name):
            d = os.path.join(tmp, name)
            os.makedirs(os.path.join(d, "assets"))
            with open(os.path.join(ALT, "theme.json"), encoding="utf-8") as f:
                spec = json.load(f)
            spec["fonts"]["css"] = "assets/fonts.css"
            spec["logo"] = "assets/logo.svg"
            with open(os.path.join(d, "assets", "fonts.css"), "w", encoding="utf-8") as f:
                f.write(font_css_text)
            with open(os.path.join(d, "assets", "logo.svg"), "w", encoding="utf-8") as f:
                f.write(svg_text)
            with open(os.path.join(d, "theme.json"), "w", encoding="utf-8") as f:
                json.dump(spec, f)
            return d, spec

        # control: subfolder assets load and the helpers read them back
        d, spec = make_theme("good")
        t = load_theme(d)
        assert font_css(t) == font_css_text
        assert logo_data_uri(t).startswith("data:image/svg+xml;base64,")

        # control: a symlinked theme folder, and a relative folder path, load
        os.symlink(d, os.path.join(tmp, "linked"))
        t = load_theme(os.path.join(tmp, "linked"))
        assert font_css(t) == font_css_text
        cwd = os.getcwd()
        try:
            os.chdir(tmp)
            assert font_css(load_theme("./good")) == font_css_text
        finally:
            os.chdir(cwd)

        escapes = [
            ("fonts.css", "../outside.css", False),
            ("fonts.css", os.path.join(tmp, "outside.css"), False),  # absolute
            ("fonts.css", "fonts.css", True),                        # symlink out
            ("logo", "../outside.svg", False),
            ("logo", os.path.join(tmp, "outside.svg"), False),       # absolute
            ("logo", "logo.svg", True),                              # symlink out
            ("fonts.css", "assets/../../outside.css", False),        # .. via subdir
        ]
        for i, (field, value, symlink) in enumerate(escapes):
            d, spec = make_theme(f"escape{i}")
            if field == "fonts.css":
                spec["fonts"]["css"] = value
            else:
                spec["logo"] = value
            if symlink:
                target = os.path.join(tmp, "outside.css" if field == "fonts.css" else "outside.svg")
                os.symlink(target, os.path.join(d, value))
            with open(os.path.join(d, "theme.json"), "w", encoding="utf-8") as f:
                json.dump(spec, f)
            raised = ""
            try:
                load_theme(d)
            except ValueError as e:
                raised = str(e)
            assert raised.startswith(f"{field}: "), (field, value, raised)
            assert "outside the theme folder" in raised, (field, value, raised)

        # a NUL byte in an asset path fails naming the field
        d, spec = make_theme("nul")
        spec["fonts"]["css"] = "fonts\x00.css"
        with open(os.path.join(d, "theme.json"), "w", encoding="utf-8") as f:
            json.dump(spec, f)
        raised = ""
        try:
            load_theme(d)
        except ValueError as e:
            raised = str(e)
        assert raised.startswith("fonts.css: "), raised


def test_no_hex_literal_in_render_css():
    for fn in sorted(os.listdir(RENDER_CSS)):
        with open(os.path.join(RENDER_CSS, fn), encoding="utf-8") as f:
            text = f.read()
        assert not HEX_IN_CSS.search(text), f"hex literal survived in {fn}"


def test_output_has_no_external_references():
    with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
        for page, deck in (run_demo(d1), run_demo(d2, ALT)):
            for i, text in enumerate((page, deck)):
                assert "http://" not in text, f"http reference in output #{i}"
                assert "https://" not in text, f"https reference in output #{i}"
                assert "@import" not in text, f"@import in output #{i}"


def test_embedded_fonts_decode_to_woff():
    # fonts.css may percent-encode base64 characters (a byte-preserving
    # escape); every data URI must still percent-decode + base64-decode to a
    # WOFF payload, so the escape can never silently corrupt the font. Every
    # shipped theme that embeds a font is read; a theme on a system stack
    # (no data URI) simply contributes none.
    checked = 0
    sys.path.insert(0, SCRIPTS)
    from theme import font_css, load_theme
    for name in shipped_theme_names():
        payloads = FONT_DATA_URI.findall(font_css(load_theme(name)))
        for p in payloads:
            raw = base64.b64decode(urllib.parse.unquote(p, errors="strict"))
            assert raw[:4] == b"wOFF", f"embedded font in {name} did not decode to WOFF magic"
            checked += 1
    assert checked, "no embedded font data URIs found in any shipped theme's fonts.css"


def test_shipped_themes_load_contrast_and_differ():
    """E4-R1 and E4-R2: the shipped set loads through the contract (the same
    loader the malformed-theme and containment tests exercise), each theme
    declares a qa.mode of light or dark and no longer carries the retired
    forbid_dark_surfaces flag, its fonts.css resolves inside its folder and
    fetches nothing, a licence file sits beside any embedded font, every
    text/background pair clears the gate's floors on every theme, and no
    two shipped looks are near-identical tokens."""
    sys.path.insert(0, SCRIPTS)
    from theme import css_vars, font_css, footer_label, load_theme

    names = shipped_theme_names()
    assert set(SHIPPED_MODES) <= set(names), names
    loaded = {name: load_theme(name) for name in names}
    for name, theme in loaded.items():
        assert theme["name"] == name, (name, theme["name"])
        assert theme["qa"]["mode"] in ("light", "dark"), (name, theme["qa"])
        assert "forbid_dark_surfaces" not in theme["qa"], name
        css_file = theme["fonts"].get("css")
        assert css_file, f"{name}: no fonts.css declared"
        assert os.path.isfile(os.path.join(theme["_dir"], css_file)), (name, css_file)
        css = font_css(theme)
        assert "@import" not in css, f"{name}: fonts.css imports a stylesheet"
        for value in CSS_URL.findall(css):
            value = value.strip().strip("\"'")
            assert value.startswith("data:"), f"{name}: fonts.css fetches {value!r}"
        if "@font-face{" in css:
            licences = [fn for fn in os.listdir(theme["_dir"])
                        if fn.upper().startswith("LICENSE")]
            assert licences, f"{name}: embedded font with no licence text beside it"
            for fn in licences:
                assert os.path.getsize(os.path.join(theme["_dir"], fn)) > 0, (name, fn)
    for name, mode in SHIPPED_MODES.items():
        assert loaded[name]["qa"]["mode"] == mode, (name, loaded[name]["qa"])

    # the gate's thresholds, pinned: AA (4.5:1) is the floor for small text,
    # links, eyebrows and button text; AAA (7:1) for the reading tokens
    pairs = {(fg, bg) for fg, bg, _ in CONTRAST_FLOORS}
    assert {floor for _, _, floor in CONTRAST_FLOORS} == {4.5, 7}
    for fg in ("ink", "body"):
        assert all(floor == 7 for f, _, floor in CONTRAST_FLOORS if f == fg), fg
    grounds = ("surface", "fill", "accent_tints[0]", "secondary_tints[0]")
    for fg in ("ink", "body", "muted", "accent"):
        assert all((fg, bg) in pairs for bg in grounds), fg
    assert ("accent_ink", "accent_tints[0]") in pairs
    assert ("accent_ink", "accent_tints[1]") in pairs      # deck journey dot
    assert ("secondary_ink", "secondary_tints[0]") in pairs
    assert ("secondary_ink", "secondary_tints[1]") in pairs  # secondary pill
    assert ("surface", "accent") in pairs
    assert ("accent_ink", "surface") in pairs               # KPI delta, deep KPI, angle hooks
    assert ("secondary_ink", "surface") in pairs            # KPI delta down, care icon

    # every pair the report CSS paints clears its floor on every shipped
    # theme, dark and light alike
    for name in names:
        colors = loaded[name]["colors"]
        for fg, bg, floor in CONTRAST_FLOORS:
            ratio = _contrast(_token(colors, fg), _token(colors, bg))
            assert ratio >= floor, (f"{name}: {fg} on {bg} is {ratio:.2f}:1, "
                                    f"below the {floor}:1 floor")

    # the paper look is set in a serif system stack; slate, neutral and ink
    # in the embedded Lato
    assert loaded["paper"]["fonts"]["family"] != loaded["neutral"]["fonts"]["family"]
    assert loaded["paper"]["fonts"]["fallback"].rstrip().endswith(", serif")
    for name in ("slate", "ink"):
        assert loaded[name]["fonts"]["family"] == "Lato", name
        assert "@font-face{" in font_css(loaded[name]), name
    assert "@font-face{" not in font_css(loaded["paper"])
    assert '"Georgia"' in css_vars(loaded["paper"])

    # the dark look: a near-black ground, light ink and a cool accent, far
    # from the #000-on-#fff extreme in either direction
    ink = loaded["ink"]["colors"]
    assert _contrast(ink["ink"], ink["surface"]) < 18
    assert _de76(ink["accent"], ink["surface"]) > 3

    # every pair of shipped looks differs in ground, accent, secondary,
    # type family or footer label — a token swap of near-identical colours fails
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            ca, cb = loaded[a]["colors"], loaded[b]["colors"]
            for token in ("surface", "accent", "secondary"):
                distance = _de76(ca[token], cb[token])
                assert distance >= 3, (a, b, token, round(distance, 2))
            assert (loaded[a]["fonts"]["family"] != loaded[b]["fonts"]["family"]
                    or footer_label(loaded[a], "T", "S") != footer_label(loaded[b], "T", "S")), (a, b)


if __name__ == "__main__":
    test_neutral_theme_helpers()
    test_alt_theme_changes_rendered_output()
    test_malformed_theme_names_bad_key()
    test_theme_assets_stay_in_the_theme_folder()
    test_no_hex_literal_in_render_css()
    test_output_has_no_external_references()
    test_embedded_fonts_decode_to_woff()
    test_shipped_themes_load_contrast_and_differ()
    print("all 8 theme tests ran and passed")
