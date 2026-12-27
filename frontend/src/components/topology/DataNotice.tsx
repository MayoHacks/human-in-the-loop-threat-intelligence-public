import { DATA_NOTICE } from "../../content/dataNotice";

/**
 * The whole data notice (`docs/data-notices.md`), word for word, on the view itself. A view that
 * shows content from KEV, NVD, or EPSS carries it; it is long (it holds the CVE Program license), so
 * it sits in an expandable section, but its full text is always in the page, never only linked.
 */
export function DataNotice() {
  return (
    <details className="data-notice">
      <summary>Data sources and licenses (required notice)</summary>
      <div className="data-notice__text" data-testid="data-notice-text">
        {DATA_NOTICE}
      </div>
    </details>
  );
}
