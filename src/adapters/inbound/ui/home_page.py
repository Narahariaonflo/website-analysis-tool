"""MVP operator UI: website health inspection sheet."""

from __future__ import annotations


def render_home_page(poll_timeout_seconds: int = 930) -> str:
    """Return the scan-intake and report-preview page."""
    timeout = max(int(poll_timeout_seconds), 1)
    return f"""<!DOCTYPE html>
<html lang="en">
  <head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>ORCA — Website health report</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link
      href="https://fonts.googleapis.com/css2?family=Besley:ital,wght@0,500;0,700;1,500&family=Public+Sans:ital,wght@0,400;0,500;0,600;1,400&display=swap"
      rel="stylesheet"
    >
    <link rel="stylesheet" href="/ui/home.css">
  </head>
  <body data-poll-timeout-seconds="{timeout}">
    <a class="skip" href="#intake">Skip to intake</a>

    <header class="masthead">
      <p class="wordmark">ORCA</p>
      <p class="form-id">Form 01 · Read-only inspection</p>
    </header>

    <main class="sheet">
      <h1>Website health report</h1>
      <p class="lede">
        Submit a public URL. ORCA inspects SEO, performance, security,
        accessibility, links, HTML, latency, and console health — then
        ranks what to fix. Nothing on the target is changed.
      </p>

      <form id="intake" class="intake">
        <div class="field field-url">
          <label for="target_url">Subject URL</label>
          <input
            id="target_url"
            name="target_url"
            type="url"
            inputmode="url"
            autocomplete="url"
            placeholder="https://example.com"
            required
          >
        </div>

        <button type="submit" id="submit-button" class="inspect">
          Inspect site
        </button>

        <details class="limits">
          <summary>Scan limits</summary>
          <div class="limit-grid">
            <div class="field">
              <label for="max_pages">Maximum pages</label>
              <input
                id="max_pages"
                name="max_pages"
                type="number"
                min="1"
                placeholder="Auto from site (up to ceiling)"
              >
            </div>
            <div class="field">
              <label for="max_depth">Maximum crawl depth</label>
              <input
                id="max_depth"
                name="max_depth"
                type="number"
                value="1"
                min="0"
                required
              >
            </div>
          </div>
        </details>
      </form>

      <p id="status" class="status" role="status" aria-live="polite">
        Waiting for a subject URL.
      </p>

      <section id="report" class="report" hidden>
        <div class="report-head">
          <h2 id="report-title">Inspection</h2>
          <p id="report-meta" class="report-meta"></p>
          <p id="downloads" class="downloads"></p>
        </div>
        <p id="narrative" class="narrative"></p>
        <section id="coverage" class="coverage" hidden></section>
        <dl id="census" class="census"></dl>
        <div id="limitations" class="limitations"></div>
        <ol id="findings" class="findings"></ol>
      </section>
    </main>

    <script src="/ui/home.js" defer></script>
  </body>
</html>
"""
