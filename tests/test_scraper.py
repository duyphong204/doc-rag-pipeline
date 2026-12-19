"""Unit tests for HTML-to-Markdown cleaning in src/scraper.py."""

from src.scraper import clean_html_to_markdown


def test_clean_html_to_markdown_preserves_structure_and_strips_noise() -> None:
    html = """
    <html>
      <body>
        <nav><a href="/home">Home</a></nav>
        <style>.x { color: red; }</style>
        <script>console.log("tracking");</script>
        <div class="ad-banner">Buy now!</div>
        <h1>Getting Started</h1>
        <p>Follow <a href="/hc/en-us/articles/123">this guide</a>.</p>
        <pre><code>echo "hello optisigns"</code></pre>
      </body>
    </html>
    """
    result = clean_html_to_markdown(html)

    assert "# Getting Started" in result
    assert "[this guide](/hc/en-us/articles/123)" in result
    assert 'echo "hello optisigns"' in result
    assert "Home" not in result
    assert "tracking" not in result
    assert "color: red" not in result
    assert "Buy now!" not in result
