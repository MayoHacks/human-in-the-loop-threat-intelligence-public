import { Link } from "react-router";
import { getBaseDocumentTitle, useDocumentTitle } from "../hooks/useDocumentTitle";

export function NotFoundPage() {
  useDocumentTitle(`Not found | ${getBaseDocumentTitle()}`);

  return (
    <section className="not-found-page" aria-labelledby="not-found-heading">
      <h2 id="not-found-heading">Page not found</h2>
      <p>The page you requested does not exist in this dashboard.</p>
      <p>
        <Link to="/">Return to the dashboard home</Link>
      </p>
    </section>
  );
}
