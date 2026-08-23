"""Clean UI HTML for the AI Website Health Orchestrator."""


def render_home_page() -> str:
    """Return the MVP landing page."""
    return """
    <!DOCTYPE html>
    <html lang="en">
      <head>
        <meta charset="UTF-8">

        <meta
          name="viewport"
          content="width=device-width, initial-scale=1.0"
        >

        <title>ORCA — Website Health</title>

        <style>
          :root {
            --bg: #f7f8fa;
            --surface: #ffffff;
            --surface-soft: #f9fafb;
            --border: #e5e7eb;

            --text: #111827;
            --muted: #6b7280;
            --muted-dark: #4b5563;

            --primary: #111827;
            --primary-hover: #000000;

            --critical: #dc2626;
            --high: #ea580c;
            --medium: #d97706;
            --low: #2563eb;
            --success: #16a34a;

            --radius: 14px;
          }

          * {
            box-sizing: border-box;
          }

          html {
            scroll-behavior: smooth;
          }

          body {
            margin: 0;
            background: var(--bg);
            color: var(--text);
            font-family:
              Inter,
              -apple-system,
              BlinkMacSystemFont,
              "Segoe UI",
              sans-serif;
          }

          button,
          input {
            font: inherit;
          }

          button {
            -webkit-appearance: none;
          }

          /* =========================================
             APP
          ========================================= */

          .app {
            min-height: 100vh;
          }

          /* =========================================
             HEADER
          ========================================= */

          .header {
            height: 64px;

            background: var(--surface);

            border-bottom:
              1px solid var(--border);

            display: flex;
            align-items: center;
            justify-content: space-between;

            padding: 0 32px;
          }

          .brand {
            display: flex;
            align-items: center;
            gap: 10px;

            font-size: 18px;
            font-weight: 750;
            letter-spacing: -0.3px;
          }

          .brand-mark {
            width: 30px;
            height: 30px;

            border-radius: 8px;

            display: grid;
            place-items: center;

            background: var(--primary);
            color: #ffffff;

            font-size: 13px;
            font-weight: 800;
          }

          .header-label {
            color: var(--muted);
            font-size: 13px;
          }

          /* =========================================
             MAIN
          ========================================= */

          .container {
            width: min(
              1100px,
              calc(100% - 40px)
            );

            margin: 0 auto;

            padding:
              56px 0 80px;
          }

          /* =========================================
             HERO
          ========================================= */

          .hero {
            max-width: 760px;
            margin-bottom: 32px;
          }

          .eyebrow {
            display: inline-flex;
            align-items: center;
            gap: 7px;

            margin-bottom: 12px;

            color: var(--muted);

            font-size: 13px;
            font-weight: 650;
          }

          .eyebrow-dot {
            width: 7px;
            height: 7px;

            border-radius: 50%;

            background:
              var(--success);
          }

          h1 {
            margin: 0;

            font-size:
              clamp(34px, 5vw, 48px);

            line-height: 1.05;

            letter-spacing: -1.8px;
          }

          .hero p {
            max-width: 690px;

            margin:
              16px 0 0;

            color: var(--muted);

            font-size: 17px;
            line-height: 1.6;
          }

          /* =========================================
             SCAN CARD
          ========================================= */

          .scan-card {
            background: var(--surface);

            border:
              1px solid var(--border);

            border-radius:
              var(--radius);

            padding: 24px;

            box-shadow:
              0 8px 30px
              rgba(0, 0, 0, 0.04);
          }

          .field-label {
            display: block;

            margin-bottom: 8px;

            font-size: 13px;
            font-weight: 700;
          }

          .url-row {
            display: flex;
            gap: 10px;
          }

          .url-input {
            flex: 1;

            min-width: 0;

            height: 48px;

            padding:
              0 14px;

            border:
              1px solid var(--border);

            border-radius: 10px;

            background:
              var(--surface);

            color: var(--text);

            outline: none;

            transition:
              border 0.15s,
              box-shadow 0.15s;
          }

          .url-input:focus {
            border-color: #9ca3af;

            box-shadow:
              0 0 0 3px
              rgba(17, 24, 39, 0.07);
          }

          .scan-button {
            height: 48px;

            padding:
              0 22px;

            border: 0;

            border-radius: 10px;

            background:
              var(--primary);

            color: #ffffff;

            font-weight: 700;

            cursor: pointer;

            white-space: nowrap;

            transition:
              background 0.15s,
              transform 0.15s,
              opacity 0.15s;
          }

          .scan-button:hover {
            background:
              var(--primary-hover);
          }

          .scan-button:active {
            transform:
              translateY(1px);
          }

          .scan-button:disabled {
            opacity: 0.55;
            cursor: not-allowed;
          }

          /* =========================================
             ADVANCED SETTINGS
          ========================================= */

          .advanced {
            margin-top: 18px;

            padding-top: 18px;

            border-top:
              1px solid var(--border);
          }

          .advanced summary {
            cursor: pointer;

            color: var(--muted);

            font-size: 13px;
            font-weight: 600;
          }

          .advanced summary:hover {
            color: var(--text);
          }

          .advanced-grid {
            display: grid;

            grid-template-columns:
              1fr 1fr;

            gap: 16px;

            margin-top: 16px;
          }

          .number-input {
            width: 100%;

            height: 42px;

            padding:
              0 12px;

            border:
              1px solid var(--border);

            border-radius: 9px;

            outline: none;

            color: var(--text);

            background:
              var(--surface);
          }

          .number-input:focus {
            border-color:
              #9ca3af;
          }

          /* =========================================
             STATUS
          ========================================= */

          .status-card {
            display: none;

            margin-top: 24px;

            padding: 20px 22px;

            background:
              var(--surface);

            border:
              1px solid var(--border);

            border-radius:
              var(--radius);
          }

          .status-card.visible {
            display: block;
          }

          .status-header {
            display: flex;

            align-items: center;
            justify-content: space-between;

            gap: 16px;
          }

          .status-title {
            font-size: 15px;
            font-weight: 750;
          }

          .status-text {
            margin-top: 5px;

            color: var(--muted);

            font-size: 13px;
            line-height: 1.5;
          }

          .spinner {
            width: 22px;
            height: 22px;

            flex-shrink: 0;

            border:
              2px solid var(--border);

            border-top-color:
              var(--text);

            border-radius: 50%;

            animation:
              spin 0.8s linear infinite;
          }

          .spinner.hidden {
            display: none;
          }

          @keyframes spin {
            to {
              transform:
                rotate(360deg);
            }
          }

          /* =========================================
             RESULTS
          ========================================= */

          #results {
            display: none;

            margin-top: 34px;
          }

          #results.visible {
            display: block;
          }

          .result-heading {
            margin-bottom: 18px;
          }

          .result-heading h2 {
            margin: 0;

            font-size: 23px;

            letter-spacing:
              -0.5px;
          }

          .result-heading p {
            margin:
              5px 0 0;

            color: var(--muted);

            font-size: 13px;
          }

          /* =========================================
             REPORT STATUS
          ========================================= */

          .report-status {
            display: inline-flex;

            align-items: center;

            gap: 7px;

            margin-top: 10px;

            padding:
              5px 9px;

            border-radius: 7px;

            background:
              #f3f4f6;

            color:
              var(--muted-dark);

            font-size: 11px;

            font-weight: 750;

            text-transform:
              uppercase;

            letter-spacing:
              0.4px;
          }

          .report-status.partial {
            background:
              #fffbeb;

            color:
              #92400e;
          }

          .report-status.complete {
            background:
              #f0fdf4;

            color:
              #166534;
          }

          /* =========================================
             SUMMARY
          ========================================= */

          .summary-grid {
            display: grid;

            grid-template-columns:
              1.3fr
              repeat(4, 1fr);

            gap: 12px;

            margin-bottom: 20px;
          }

          .summary-card {
            min-height: 94px;

            padding: 18px;

            background:
              var(--surface);

            border:
              1px solid var(--border);

            border-radius: 12px;
          }

          .score-card {
            display: flex;

            align-items: center;

            gap: 15px;
          }

          .score {
            width: 62px;
            height: 62px;

            flex-shrink: 0;

            display: grid;
            place-items: center;

            border-radius: 50%;

            background:
              #f0fdf4;

            color:
              var(--success);

            font-size: 20px;
            font-weight: 800;
          }

          .score.warning {
            background:
              #fffbeb;

            color:
              var(--medium);
          }

          .score.danger {
            background:
              #fef2f2;

            color:
              var(--critical);
          }

          .summary-number {
            font-size: 25px;
            font-weight: 800;
          }

          .summary-label {
            margin-top: 3px;

            color:
              var(--muted);

            font-size: 12px;
          }

          /* =========================================
             FINDINGS HEADER
          ========================================= */

          .findings-header {
            display: flex;

            align-items: center;
            justify-content: space-between;

            margin:
              26px 0 12px;
          }

          .findings-header h3 {
            margin: 0;

            font-size: 16px;
          }

          .finding-count {
            color:
              var(--muted);

            font-size: 12px;
          }

          /* =========================================
             FINDINGS
          ========================================= */

          .findings {
            display: grid;

            gap: 10px;
          }

          .finding {
            padding: 18px;

            background:
              var(--surface);

            border:
              1px solid var(--border);

            border-radius: 12px;

            transition:
              box-shadow 0.15s,
              border-color 0.15s;
          }

          .finding:hover {
            border-color:
              #d1d5db;

            box-shadow:
              0 4px 18px
              rgba(0, 0, 0, 0.04);
          }

          .finding-top {
            display: flex;

            align-items:
              flex-start;

            gap: 12px;
          }

          .severity {
            flex-shrink: 0;

            padding:
              4px 8px;

            border-radius: 6px;

            font-size: 10px;

            font-weight: 800;

            text-transform:
              uppercase;

            letter-spacing:
              0.4px;
          }

          .severity-critical {
            background:
              #fef2f2;

            color:
              var(--critical);
          }

          .severity-high {
            background:
              #fff7ed;

            color:
              var(--high);
          }

          .severity-medium {
            background:
              #fffbeb;

            color:
              var(--medium);
          }

          .severity-low {
            background:
              #eff6ff;

            color:
              var(--low);
          }

          .finding-content {
            min-width: 0;
          }

          .finding-title {
            font-size: 14px;

            font-weight:
              750;
          }

          .finding-description {
            margin-top: 7px;

            color:
              var(--muted);

            font-size: 13px;

            line-height:
              1.55;
          }

          .finding-meta {
            display: flex;

            flex-wrap: wrap;

            gap: 8px;

            margin-top: 11px;
          }

          .category {
            padding:
              4px 7px;

            border-radius: 5px;

            background:
              #f3f4f6;

            color:
              var(--muted-dark);

            font-size: 10px;

            font-weight: 700;

            text-transform:
              uppercase;

            letter-spacing:
              0.4px;
          }

          /* =========================================
             EMPTY
          ========================================= */

          .empty {
            padding: 36px;

            text-align: center;

            color:
              var(--muted);

            background:
              var(--surface);

            border:
              1px dashed var(--border);

            border-radius: 12px;

            font-size: 13px;
          }

          .empty-title {
            margin-bottom: 5px;

            color:
              var(--text);

            font-size: 15px;

            font-weight: 750;
          }

          .empty.error {
            background:
              #fef2f2;

            border-color:
              #fecaca;

            color:
              var(--critical);

            text-align: left;
          }

          /* =========================================
             LIMITATIONS
          ========================================= */

          .limitations {
            margin-top: 20px;

            padding: 16px;

            background:
              #fffbeb;

            border:
              1px solid #fde68a;

            border-radius: 12px;
          }

          .limitations-title {
            font-size: 13px;

            font-weight:
              750;

            color:
              #78350f;
          }

          .limitations-subtitle {
            margin-top: 3px;

            color:
              #92400e;

            font-size: 12px;
          }

          .limitations ul {
            margin:
              9px 0 0;

            padding-left: 18px;

            color:
              #92400e;

            font-size: 12px;

            line-height:
              1.7;
          }

          /* =========================================
             DOWNLOADS
          ========================================= */

          .report-actions {
            display: flex;

            flex-wrap: wrap;

            gap: 9px;

            margin-top: 20px;
          }

          .report-button {
            display: inline-flex;

            align-items: center;

            justify-content: center;

            height: 40px;

            padding:
              0 14px;

            border:
              1px solid var(--border);

            border-radius: 9px;

            background:
              var(--surface);

            color:
              var(--text);

            font-size: 12px;

            font-weight:
              700;

            text-decoration: none;

            cursor: pointer;
          }

          .report-button:hover {
            background:
              var(--surface-soft);

            border-color:
              #d1d5db;
          }

          /* =========================================
             DEVELOPER DETAILS
          ========================================= */

          .developer-details {
            margin-top: 18px;
          }

          .developer-details summary {
            cursor: pointer;

            color:
              var(--muted);

            font-size: 12px;

            font-weight:
              600;
          }

          .developer-details summary:hover {
            color:
              var(--text);
          }

          .raw-output {
            margin-top: 10px;

            padding: 16px;

            background:
              #111827;

            color:
              #d1d5db;

            border-radius: 10px;

            overflow-x: auto;

            font-size: 11px;

            line-height:
              1.5;
          }

          /* =========================================
             RESPONSIVE
          ========================================= */

          @media (max-width: 850px) {

            .summary-grid {
              grid-template-columns:
                repeat(2, 1fr);
            }

            .score-card {
              grid-column:
                span 2;
            }

          }

          @media (max-width: 700px) {

            .container {
              width:
                min(
                  100% - 28px,
                  1100px
                );

              padding-top:
                36px;
            }

            .header {
              padding:
                0 18px;
            }

            .header-label {
              display: none;
            }

            .url-row {
              flex-direction:
                column;
            }

            .scan-button {
              width: 100%;
            }

            .advanced-grid {
              grid-template-columns:
                1fr;
            }

          }

          @media (max-width: 500px) {

            .summary-grid {
              grid-template-columns:
                1fr 1fr;
            }

            .score-card {
              grid-column:
                span 2;
            }

            h1 {
              font-size:
                34px;
            }

            .hero p {
              font-size:
                15px;
            }

          }
        </style>
      </head>


      <body>

        <div class="app">

          <!-- =====================================
               HEADER
          ====================================== -->

          <header class="header">

            <div class="brand">

              <div class="brand-mark">
                O
              </div>

              <span>
                ORCA
              </span>

            </div>


            <div class="header-label">
              AI Website Health Orchestrator
            </div>

          </header>


          <!-- =====================================
               MAIN
          ====================================== -->

          <main class="container">


            <!-- HERO -->

            <section class="hero">

              <div class="eyebrow">

                <span
                  class="eyebrow-dot"
                ></span>

                Website analysis

              </div>


              <h1>
                Know what's hurting<br>
                your website.
              </h1>


              <p>
                Scan your website for SEO,
                HTML, security and technical
                health issues — and get clear,
                actionable findings.
              </p>

            </section>


            <!-- =================================
                 SCAN FORM
            ================================== -->

            <section class="scan-card">

              <form id="scan-form">


                <label
                  class="field-label"
                  for="target-url"
                >
                  Website URL
                </label>


                <div class="url-row">

                  <input
                    id="target-url"
                    class="url-input"
                    name="target_url"
                    type="url"
                    value=""
                    placeholder="https://example.com"
                    autocomplete="url"
                    required
                  />


                  <button
                    type="submit"
                    id="submit-button"
                    class="scan-button"
                  >
                    Analyze Website
                  </button>

                </div>


                <!-- ADVANCED SETTINGS -->

                <details class="advanced">

                  <summary>
                    Advanced scan settings
                  </summary>


                  <div class="advanced-grid">


                    <div>

                      <label
                        class="field-label"
                        for="max-pages"
                      >
                        Maximum pages
                      </label>


                      <input
                        id="max-pages"
                        class="number-input"
                        name="max_pages"
                        type="number"
                        value="1"
                        min="1"
                        required
                      />

                    </div>


                    <div>

                      <label
                        class="field-label"
                        for="max-depth"
                      >
                        Maximum crawl depth
                      </label>


                      <input
                        id="max-depth"
                        class="number-input"
                        name="max_depth"
                        type="number"
                        value="1"
                        min="0"
                        required
                      />

                    </div>


                  </div>

                </details>


              </form>

            </section>


            <!-- =================================
                 STATUS
            ================================== -->

            <section
              id="status-card"
              class="status-card"
            >

              <div class="status-header">


                <div>

                  <div
                    id="status-title"
                    class="status-title"
                  >
                    Preparing analysis
                  </div>


                  <div
                    id="status-text"
                    class="status-text"
                  >
                    Starting your website scan...
                  </div>

                </div>


                <div
                  id="spinner"
                  class="spinner"
                ></div>


              </div>

            </section>


            <!-- =================================
                 RESULTS
            ================================== -->

            <section
              id="results"
            >


              <div class="result-heading">

                <h2>
                  Website health report
                </h2>


                <p
                  id="result-url"
                ></p>


                <div
                  id="report-status"
                  class="report-status"
                  style="display:none;"
                ></div>

              </div>


              <!-- SUMMARY -->

              <div class="summary-grid">


                <!-- SCORE -->

                <div
                  class="summary-card score-card"
                >

                  <div
                    id="health-score"
                    class="score"
                  >
                    —
                  </div>


                  <div>

                    <div class="summary-number">
                      Health score
                    </div>


                    <div
                      id="score-label"
                      class="summary-label"
                    >
                      Based on detected issues
                    </div>

                  </div>

                </div>


                <!-- CRITICAL -->

                <div class="summary-card">

                  <div
                    id="critical-count"
                    class="summary-number"
                  >
                    0
                  </div>


                  <div class="summary-label">
                    Critical
                  </div>

                </div>


                <!-- HIGH -->

                <div class="summary-card">

                  <div
                    id="high-count"
                    class="summary-number"
                  >
                    0
                  </div>


                  <div class="summary-label">
                    High
                  </div>

                </div>


                <!-- MEDIUM -->

                <div class="summary-card">

                  <div
                    id="medium-count"
                    class="summary-number"
                  >
                    0
                  </div>


                  <div class="summary-label">
                    Medium
                  </div>

                </div>


                <!-- LOW -->

                <div class="summary-card">

                  <div
                    id="low-count"
                    class="summary-number"
                  >
                    0
                  </div>


                  <div class="summary-label">
                    Low
                  </div>

                </div>


              </div>


              <!-- =================================
                   FINDINGS
              ================================== -->

              <div class="findings-header">

                <h3>
                  Findings
                </h3>


                <div
                  id="finding-count"
                  class="finding-count"
                >
                  0 issues
                </div>

              </div>


              <div
                id="findings"
                class="findings"
              ></div>


              <!-- =================================
                   LIMITATIONS
              ================================== -->

              <div
                id="limitations"
                class="limitations"
                style="display:none;"
              >

                <div class="limitations-title">
                  Coverage limitations
                </div>


                <div class="limitations-subtitle">
                  Some checks could not be fully verified.
                </div>


                <ul
                  id="limitations-list"
                ></ul>

              </div>


              <!-- =================================
                   REPORT DOWNLOADS
              ================================== -->

              <div
                id="report-actions"
                class="report-actions"
                style="display:none;"
              >

                <a
                  id="html-report"
                  class="report-button"
                  href="#"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  View HTML report
                </a>


                <a
                  id="markdown-report"
                  class="report-button"
                  href="#"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  View Markdown report
                </a>

              </div>


              <!-- =================================
                   DEVELOPER DETAILS
              ================================== -->

              <details
                class="developer-details"
              >

                <summary>
                  Developer details
                </summary>


                <pre
                  id="raw-output"
                  class="raw-output"
                ></pre>

              </details>


            </section>

          </main>

        </div>


        <!-- =====================================
             JAVASCRIPT
        ====================================== -->

        <script>

          /* =====================================
             DOM REFERENCES
          ====================================== */

          const form =
            document.getElementById(
              "scan-form"
            );


          const output =
            document.getElementById(
              "raw-output"
            );


          const statusCard =
            document.getElementById(
              "status-card"
            );


          const statusTitle =
            document.getElementById(
              "status-title"
            );


          const statusText =
            document.getElementById(
              "status-text"
            );


          const spinner =
            document.getElementById(
              "spinner"
            );


          const submitButton =
            document.getElementById(
              "submit-button"
            );


          const results =
            document.getElementById(
              "results"
            );


          /* =====================================
             GET JSON
          ====================================== */

          async function getJson(
            url,
            options = {}
          ) {

            const response =
              await fetch(
                url,
                options
              );


            let data;


            try {

              data =
                await response.json();

            } catch {

              data = {
                error: {
                  message:
                    "Server returned a non-JSON response."
                }
              };

            }


            if (!response.ok) {

              throw new Error(
                data?.error?.message ||
                data?.detail ||
                `Request failed with status ${response.status}`
              );

            }


            return data;

          }


          /* =====================================
             STATUS
          ====================================== */

          function setStatus(
            title,
            message,
            loading = true
          ) {

            statusCard.classList.add(
              "visible"
            );


            statusTitle.textContent =
              title;


            statusText.textContent =
              message;


            if (loading) {

              spinner.classList.remove(
                "hidden"
              );

            } else {

              spinner.classList.add(
                "hidden"
              );

            }

          }


          /* =====================================
             ESCAPE HTML
          ====================================== */

          function escapeHtml(
            value
          ) {

            return String(value)
              .replace(
                /&/g,
                "&amp;"
              )
              .replace(
                /</g,
                "&lt;"
              )
              .replace(
                />/g,
                "&gt;"
              )
              .replace(
                /"/g,
                "&quot;"
              )
              .replace(
                /'/g,
                "&#039;"
              );

          }


          /* =====================================
             GET FINDINGS
          ====================================== */

          function getAllFindings(
            run
          ) {

            const groups =
              run.findings_by_agent ||
              {};


            const findings = [];


            for (
              const [
                category,
                items
              ]
              of Object.entries(groups)
            ) {

              if (
                !Array.isArray(items)
              ) {

                continue;

              }


              for (
                const item of items
              ) {

                findings.push({
                  ...item,
                  category
                });

              }

            }


            return findings;

          }


          /* =====================================
             CALCULATE SCORE
          ====================================== */

          function calculateScore(
            findings
          ) {

            let deduction = 0;


            for (
              const finding of findings
            ) {

              const severity =
                String(
                  finding.severity || ""
                ).toLowerCase();


              switch (severity) {

                case "critical":
                  deduction += 25;
                  break;

                case "high":
                  deduction += 15;
                  break;

                case "medium":
                  deduction += 7;
                  break;

                case "low":
                  deduction += 2;
                  break;

              }

            }


            return Math.max(
              0,
              Math.min(
                100,
                100 - deduction
              )
            );

          }


          /* =====================================
             SCORE UI
          ====================================== */

          function updateScoreStyle(
            score
          ) {

            const scoreElement =
              document.getElementById(
                "health-score"
              );


            scoreElement.classList.remove(
              "warning",
              "danger"
            );


            if (score < 50) {

              scoreElement.classList.add(
                "danger"
              );

            } else if (
              score < 75
            ) {

              scoreElement.classList.add(
                "warning"
              );

            }

          }


          /* =====================================
             RENDER FINDING
          ====================================== */

          function renderFinding(
            finding
          ) {

            const severity =
              String(
                finding.severity ||
                "low"
              ).toLowerCase();


            const severityClass =
              `severity-${severity}`;


            const article =
              document.createElement(
                "article"
              );


            article.className =
              "finding";


            article.innerHTML = `

              <div class="finding-top">

                <span
                  class="severity ${severityClass}"
                >
                  ${escapeHtml(
                    severity
                  )}
                </span>


                <div
                  class="finding-content"
                >

                  <div
                    class="finding-title"
                  >
                    ${escapeHtml(
                      finding.title ||
                      "Unnamed finding"
                    )}
                  </div>


                  <div
                    class="finding-description"
                  >
                    ${escapeHtml(
                      finding.description ||
                      "No description available."
                    )}
                  </div>


                  <div
                    class="finding-meta"
                  >

                    <span
                      class="category"
                    >
                      ${escapeHtml(
                        finding.category ||
                        "general"
                      )}
                    </span>

                  </div>

                </div>

              </div>

            `;


            return article;

          }


          /* =====================================
             RENDER LIMITATIONS
          ====================================== */

          function renderLimitations(
            run
          ) {

            const limitations =
              Array.isArray(
                run.limitations
              )
                ? run.limitations
                : [];


            const box =
              document.getElementById(
                "limitations"
              );


            const list =
              document.getElementById(
                "limitations-list"
              );


            list.innerHTML = "";


            if (
              limitations.length === 0
            ) {

              box.style.display =
                "none";

              return;

            }


            box.style.display =
              "block";


            limitations.forEach(
              limitation => {

                const li =
                  document.createElement(
                    "li"
                  );


                li.textContent =
                  limitation;


                list.appendChild(
                  li
                );

              }
            );

          }


          /* =====================================
             RENDER REPORT LINKS
          ====================================== */

          function renderReportLinks(
            run
          ) {

            const actions =
              document.getElementById(
                "report-actions"
              );


            const htmlReport =
              document.getElementById(
                "html-report"
              );


            const markdownReport =
              document.getElementById(
                "markdown-report"
              );


            const links =
              run.links || {};


            const htmlUrl =
              links.html_download;


            const markdownUrl =
              links.markdown_download;


            if (
              !htmlUrl &&
              !markdownUrl
            ) {

              actions.style.display =
                "none";

              return;

            }


            actions.style.display =
              "flex";


            if (htmlUrl) {

              htmlReport.href =
                htmlUrl;

              htmlReport.style.display =
                "inline-flex";

            } else {

              htmlReport.style.display =
                "none";

            }


            if (markdownUrl) {

              markdownReport.href =
                markdownUrl;

              markdownReport.style.display =
                "inline-flex";

            } else {

              markdownReport.style.display =
                "none";

            }

          }


          /* =====================================
             RENDER RESULTS
          ====================================== */

          function renderResults(
            run
          ) {

            results.classList.add(
              "visible"
            );


            /* URL */

            document.getElementById(
              "result-url"
            ).textContent =
              run.target_url ||
              form.target_url.value ||
              "";


            /* State */

            const state =
              String(
                run.state || ""
              ).toLowerCase();


            const reportStatus =
              document.getElementById(
                "report-status"
              );


            reportStatus.style.display =
              "inline-flex";


            reportStatus.classList.remove(
              "partial",
              "complete"
            );


            if (
              state === "partial"
            ) {

              reportStatus.textContent =
                "Partial analysis";

              reportStatus.classList.add(
                "partial"
              );

            } else {

              reportStatus.textContent =
                "Analysis complete";

              reportStatus.classList.add(
                "complete"
              );

            }


            /* Findings */

            const findings =
              getAllFindings(
                run
              );


            const counts = {
              critical: 0,
              high: 0,
              medium: 0,
              low: 0
            };


            findings.forEach(
              finding => {

                const severity =
                  String(
                    finding.severity ||
                    ""
                  ).toLowerCase();


                if (
                  counts[
                    severity
                  ] !== undefined
                ) {

                  counts[
                    severity
                  ]++;

                }

              }
            );


            /* Counts */

            document.getElementById(
              "critical-count"
            ).textContent =
              counts.critical;


            document.getElementById(
              "high-count"
            ).textContent =
              counts.high;


            document.getElementById(
              "medium-count"
            ).textContent =
              counts.medium;


            document.getElementById(
              "low-count"
            ).textContent =
              counts.low;


            /* Finding count */

            document.getElementById(
              "finding-count"
            ).textContent =
              `${findings.length} ${
                findings.length === 1
                  ? "issue"
                  : "issues"
              }`;


            /* Score */

            const score =
              calculateScore(
                findings
              );


            document.getElementById(
              "health-score"
            ).textContent =
              score;


            updateScoreStyle(
              score
            );


            let scoreLabel =
              "Excellent";


            if (
              score < 90
            ) {

              scoreLabel =
                "Good";

            }


            if (
              score < 75
            ) {

              scoreLabel =
                "Needs attention";

            }


            if (
              score < 50
            ) {

              scoreLabel =
                "Poor";

            }


            document.getElementById(
              "score-label"
            ).textContent =
              scoreLabel;


            /* Findings container */

            const container =
              document.getElementById(
                "findings"
              );


            container.innerHTML =
              "";


            if (
              findings.length === 0
            ) {

              container.innerHTML = `

                <div class="empty">

                  <div
                    class="empty-title"
                  >
                    No issues detected
                  </div>

                  Your website passed
                  the checks that were run.

                </div>

              `;

            } else {

              const severityOrder = {
                critical: 0,
                high: 1,
                medium: 2,
                low: 3
              };


              findings.sort(
                (a, b) => {

                  const aSeverity =
                    String(
                      a.severity ||
                      ""
                    ).toLowerCase();


                  const bSeverity =
                    String(
                      b.severity ||
                      ""
                    ).toLowerCase();


                  return (
                    (
                      severityOrder[
                        aSeverity
                      ] ?? 99
                    )
                    -
                    (
                      severityOrder[
                        bSeverity
                      ] ?? 99
                    )
                  );

                }
              );


              findings.forEach(
                finding => {

                  container.appendChild(
                    renderFinding(
                      finding
                    )
                  );

                }
              );

            }


            /* Limitations */

            renderLimitations(
              run
            );


            /* Reports */

            renderReportLinks(
              run
            );


            /* Developer JSON */

            output.textContent =
              JSON.stringify(
                run,
                null,
                2
              );


            /* Scroll to results */

            setTimeout(
              () => {

                results.scrollIntoView({
                  behavior: "smooth",
                  block: "start"
                });

              },
              100
            );

          }


          /* =====================================
             WAIT FOR RUN
          ====================================== */

          async function waitForRun(
            runId
          ) {

            const maxAttempts =
              120;


            for (
              let attempt = 0;
              attempt < maxAttempts;
              attempt++
            ) {

              const run =
                await getJson(
                  `/api/v1/analysis-runs/${encodeURIComponent(
                    runId
                  )}`
                );


              console.log(
                "Run status:",
                run
              );


              output.textContent =
                JSON.stringify(
                  run,
                  null,
                  2
                );


              const state =
                String(
                  run.state || ""
                ).toLowerCase();


              /*
               * IMPORTANT:
               *
               * Your backend returns PARTIAL
               * when the analysis has completed
               * with limitations.
               *
               * Therefore PARTIAL is a
               * completed state, not a failure.
               */

              if (
                run.report_ready === true ||
                state === "completed" ||
                state === "complete" ||
                state === "partial"
              ) {

                return run;

              }


              if (
                state === "failed" ||
                state === "error"
              ) {

                throw new Error(
                  `Analysis failed. Current state: ${run.state}`
                );

              }


              setStatus(
                "Analyzing website",
                `Checking your website... ${
                  attempt + 1
                }/${maxAttempts}`,
                true
              );


              await new Promise(
                resolve =>
                  setTimeout(
                    resolve,
                    2000
                  )
              );

            }


            throw new Error(
              "Timed out waiting for analysis to finish."
            );

          }


          /* =====================================
             FORM SUBMIT
          ====================================== */

          form.addEventListener(
            "submit",
            async event => {

              event.preventDefault();


              /*
               * Reset UI
               */

              submitButton.disabled =
                true;


              results.classList.remove(
                "visible"
              );


              spinner.classList.remove(
                "hidden"
              );


              setStatus(
                "Creating analysis run",
                "Starting your website scan...",
                true
              );


              try {

                /*
                 * Build request
                 */

                const body = {

                  target_url:
                    form.target_url.value,

                  scan_preferences: {

                    max_pages:
                      Number(
                        form.max_pages.value
                      ),

                    max_depth:
                      Number(
                        form.max_depth.value
                      )

                  }

                };


                console.log(
                  "Creating analysis run:",
                  body
                );


                /*
                 * Create run
                 */

                const created =
                  await getJson(
                    "/api/v1/analysis-runs",
                    {

                      method: "POST",

                      headers: {

                        "Content-Type":
                          "application/json"

                      },

                      body:
                        JSON.stringify(
                          body
                        )

                    }
                  );


                console.log(
                  "Run created:",
                  created
                );


                /*
                 * Make sure backend
                 * actually returned run_id.
                 */

                if (
                  !created.run_id
                ) {

                  throw new Error(
                    "Server did not return a run_id."
                  );

                }


                /*
                 * Start polling
                 */

                setStatus(
                  "Analysis started",
                  `Run ${created.run_id} is being processed.`,
                  true
                );


                const completed =
                  await waitForRun(
                    created.run_id
                  );


                console.log(
                  "Analysis finished:",
                  completed
                );


                /*
                 * Render actual backend
                 * response.
                 */

                renderResults(
                  completed
                );


                /*
                 * Stop spinner
                 */

                setStatus(
                  completed.state === "PARTIAL" ||
                  String(
                    completed.state || ""
                  ).toLowerCase() === "partial"
                    ? "Analysis completed with limitations"
                    : "Analysis complete",
                  completed.narrative ||
                    "Your website health report is ready.",
                  false
                );


              } catch (
                error
              ) {

                console.error(
                  "Website analysis error:",
                  error
                );


                /*
                 * Stop spinner
                 */

                setStatus(
                  "Analysis failed",
                  error.message ||
                    "Something went wrong while analyzing the website.",
                  false
                );


                /*
                 * Show error
                 */

                results.classList.add(
                  "visible"
                );


                const findingsContainer =
                  document.getElementById(
                    "findings"
                  );


                findingsContainer.innerHTML = `

                  <div
                    class="empty error"
                  >

                    <div
                      class="empty-title"
                    >
                      Unable to complete analysis
                    </div>

                    ${escapeHtml(
                      error.message ||
                      "Unknown error"
                    )}

                  </div>

                `;


                document.getElementById(
                  "finding-count"
                ).textContent =
                  "Analysis failed";


              } finally {

                submitButton.disabled =
                  false;

              }

            }
          );

        </script>

      </body>
    </html>
    """