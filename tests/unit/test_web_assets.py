from pathlib import Path

WEB_DIR = Path("app/web")
FORBIDDEN = ("innerHTML", "outerHTML", "insertAdjacentHTML", "eval(", "document.write")


def test_javascript_never_renders_data_as_markup():
    scripts = sorted((WEB_DIR / "static").glob("*.js"))
    assert scripts, "no JavaScript assets found"
    offenders = [
        f"{script.name}: {token}"
        for script in scripts
        for token in FORBIDDEN
        if token in script.read_text(encoding="utf-8")
    ]
    assert offenders == []


def test_pages_use_no_inline_handlers_or_external_resources():
    for page in WEB_DIR.glob("*.html"):
        html = page.read_text(encoding="utf-8")
        assert "http://" not in html and "https://" not in html, page.name
        assert " onclick=" not in html and "<script>" not in html, page.name
