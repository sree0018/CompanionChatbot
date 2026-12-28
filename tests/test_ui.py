"""The front end: accessibility numbers, security-policy-safe markup, vendored assets and page structure.

These guard the things a redesign is most likely to break quietly."""
import html as htmllib
import re
from pathlib import Path

from companion.domain.crisis import HELP_NOW_MESSAGE
from companion.domain.helplines import HELPLINES

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
TEMPLATES = ROOT / "templates"
CSS = (STATIC / "css" / "style.css").read_text()


# ---- colour contrast (WCAG 2.2 AA: 4.5:1 for text, 3:1 for interface elements) -----------------------------
def _luminance(hex_colour: str) -> float:
    h = hex_colour.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def _ratio(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _tokens(block_start: str) -> dict[str, str]:
    """The --name: #hex pairs of the CSS block that begins with block_start."""
    body = CSS[CSS.index(block_start):]
    body = body[:body.index("}")]
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", body))


LIGHT = _tokens(":root {")
DARK = _tokens(':root[data-theme="dark"] {')
TEXT_PAIRS = [("text", "bg"), ("text", "surface"), ("muted", "bg"), ("muted", "surface"), ("muted", "bot-bubble"),
              ("muted", "soft"), ("accent-text", "accent"), ("accent", "bg"), ("accent", "surface"), ("accent", "bot-bubble"),
              ("accent", "soft"), ("text", "bot-bubble"), ("help", "help-bg"), ("help", "surface"), ("error", "surface"),
              ("ok", "surface"), ("text", "soft")]
UI_PAIRS = [("field-border", "surface"), ("field-border", "bg"), ("accent", "bg")]


def test_light_palette_meets_wcag_aa():
    for fg, bg in TEXT_PAIRS:
        assert _ratio(LIGHT[fg], LIGHT[bg]) >= 4.5, f"light: {fg} on {bg} = {_ratio(LIGHT[fg], LIGHT[bg]):.2f}"
    for fg, bg in UI_PAIRS:
        assert _ratio(LIGHT[fg], LIGHT[bg]) >= 3.0, f"light: {fg} against {bg}"
    assert _ratio("#ffffff", LIGHT["user-bubble"]) >= 4.5


def test_dark_palette_meets_wcag_aa():
    for fg, bg in TEXT_PAIRS:
        assert _ratio(DARK[fg], DARK[bg]) >= 4.5, f"dark: {fg} on {bg} = {_ratio(DARK[fg], DARK[bg]):.2f}"
    for fg, bg in UI_PAIRS:
        assert _ratio(DARK[fg], DARK[bg]) >= 3.0, f"dark: {fg} against {bg}"
    assert _ratio("#ffffff", DARK["user-bubble"]) >= 4.5


def test_text_on_the_page_gradient_stays_readable():
    """The page background fades between --bg and two soft glow colours. Automated checkers can't evaluate a gradient, so
    check the worst case directly: the text colours that sit straight on the page against every colour in the gradient."""
    for name, palette in (("light", LIGHT), ("dark", DARK)):
        for glow in ("bg", "glow-1", "glow-2"):
            for fg in ("text", "muted", "accent"):          # accent: links in the footer and landing page
                assert _ratio(palette[fg], palette[glow]) >= 4.5, f"{name}: {fg} on {glow} = {_ratio(palette[fg], palette[glow]):.2f}"


def test_the_system_dark_theme_matches_the_manual_one():
    """The @media block and the data-theme="dark" block must define the same colours."""
    media = CSS[CSS.index("@media (prefers-color-scheme: dark)"):]
    media = media[:media.index(":root[data-theme")]
    assert dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", media)) == DARK


def test_chat_frame_is_pinned_to_the_window():
    """If the frame merely had a height, anything that scrolled the page would push the header out of reach."""
    rule = CSS[CSS.index("\n.app {"):]
    rule = rule[:rule.index("}")]
    assert "position: fixed" in rule and "top: 0" in rule
    assert "overflow: hidden" in CSS[CSS.index("body.chat-page"):CSS.index("body.chat-page") + 60]


def test_the_logo_link_keeps_its_name_on_phones():
    """On narrow screens the word "Companion" is hidden visually; display:none would also hide it from screen readers."""
    phone = CSS[CSS.index("@media (max-width: 760px)"):]
    rule = phone[phone.index(".topbar .brand span"):]
    rule = rule[:rule.index("}")]
    assert "display: none" not in rule and "clip-path" in rule


# ---- content-security-policy safety: only files from our own server -----------------------------------------
def test_templates_use_no_inline_scripts_styles_or_handlers():
    for page in TEMPLATES.glob("*.html"):
        html = page.read_text()
        assert not re.search(r"<script(?![^>]*\bsrc=)", html), f"{page.name} has an inline script"
        assert not re.search(r"\sstyle\s*=", html), f"{page.name} has an inline style attribute"
        assert not re.search(r"\son\w+\s*=", html), f"{page.name} has an inline event handler"
        assert not re.search(r"https?://(?!findahelpline\.com)", html.replace("http://www.w3.org", "")), f"{page.name} loads from another site"


def test_stylesheet_and_scripts_load_nothing_from_other_sites():
    for file in [*STATIC.glob("css/*.css"), *STATIC.glob("js/*.js")]:
        assert not re.search(r"(src|url)\(?\s*[\"']?https?://", file.read_text()), file.name


# ---- vendored libraries: present, licensed, and every icon in use exists -------------------------------------
def test_vendored_assets_and_licences_are_present():
    assert (STATIC / "vendor/fonts/atkinson-hyperlegible-next-latin-wght-normal.woff2").stat().st_size > 10_000
    assert "SIL Open Font License" in (STATIC / "vendor/licenses/ATKINSON-HYPERLEGIBLE-NEXT-OFL-1.1.txt").read_text()
    assert "ISC License" in (STATIC / "vendor/licenses/LUCIDE-ISC.txt").read_text()
    assert (STATIC / "vendor/fonts/young-serif-latin-400-normal.woff2").stat().st_size > 10_000
    assert "SIL Open Font License" in (STATIC / "vendor/licenses/YOUNG-SERIF-OFL-1.1.txt").read_text()


def test_every_icon_used_exists_in_the_sprite():
    sprite = set(re.findall(r'<symbol id="([\w-]+)"', (STATIC / "icons.svg").read_text()))
    used = set()
    for page in TEMPLATES.glob("*.html"):
        used |= set(re.findall(r"icons\.svg#([\w-]+)", page.read_text()))
    js = (STATIC / "js" / "chat.js").read_text() + (STATIC / "js" / "forms.js").read_text()
    used |= set(re.findall(r"icons\.svg#([\w-]+)", js))
    used |= set(re.findall(r'icon\("([\w-]+)"\)', js))
    used |= set(re.findall(r'^\s+\["([\w-]+)", ".+\],$', js, re.M))        # the STARTERS list
    used |= {"eye", "eye-off"}
    assert used and used <= sprite, f"missing icons: {used - sprite}"


# ---- served correctly ------------------------------------------------------------------------------------------
def test_static_caching_rules(browser):
    font = browser.client.get("/static/vendor/fonts/atkinson-hyperlegible-next-latin-wght-normal.woff2")
    assert font.status_code == 200 and "immutable" in font.headers["cache-control"]
    assert browser.client.get("/static/css/style.css").headers["cache-control"] == "no-cache"
    assert "cache-control" not in browser.client.get("/health").headers or "max-age" not in browser.client.get("/health").headers["cache-control"]


# ---- page structure --------------------------------------------------------------------------------------------
def test_chat_page_is_accessible_by_structure(alice):
    html = alice.client.get("/chat").text
    assert 'href="#input"' in html and 'href="#log"' in html                      # skip links
    assert re.search(r'<h1 class="sr-only">', html)                                # a page heading
    assert 'role="log"' in html and 'aria-live="off"' in html                      # the log does not read out typing
    assert 'id="announcer"' in html and 'role="status"' in html                    # one dedicated live region
    assert re.search(r'<label class="sr-only" for="input">', html)                 # the textarea has a label
    header = html[html.index("<header"):html.index("</header>")]
    assert "ai-notice" in header and "get help now" in header.lower()              # notice inside a landmark; help always visible
    assert html.count("<main") == 1


def test_help_dialog_lists_every_helpline_and_matches_the_server_text(alice):
    html = alice.client.get("/chat").text
    dialog = htmllib.unescape(html[html.index('id="help-dialog"'):html.index('id="confirm-dialog"')])
    for helpline in HELPLINES.values():
        assert helpline["country"] in dialog
        for line in helpline["lines"]:
            assert line.split(":")[0] in dialog
    assert "14416" in dialog
    assert HELP_NOW_MESSAGE.splitlines()[0] in dialog


def test_public_pages_have_one_h1_and_a_skip_link(browser):
    for path in ("/", "/login", "/signup", "/safety"):
        html = browser.client.get(path).text
        assert html.count("<h1") == 1, path
        assert 'class="skip-link"' in html, path
        assert 'name="viewport"' in html and "viewport-fit=cover" in html, path


def test_password_fields_have_proper_labels(browser):
    for path in ("/login", "/signup"):
        html = browser.client.get(path).text
        assert 'for="password"' in html and 'id="password"' in html
        assert 'aria-label="Show password"' in html
