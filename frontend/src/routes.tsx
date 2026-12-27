import { Route, Routes } from "react-router";

import { AppShell } from "./components/AppShell";
import { AssessmentDetailPage } from "./pages/AssessmentDetailPage";
import { HomePage } from "./pages/HomePage";
import { NetworkImportPage } from "./pages/NetworkImportPage";
import { NetworkPage } from "./pages/NetworkPage";
import { NotFoundPage } from "./pages/NotFoundPage";

/**
 * React Router v7, declarative/library mode only (`<Routes>`/`<Route>`),
 * not the data-router (`createBrowserRouter`) API -- no loader/action need.
 * `AppShell` (safety banner + header chrome) wraps every route via a layout
 * route, so the banner is present on `/`, `/assessments/:id`, and the `*`
 * 404 fallback alike.
 *
 * `/assessments/:id` (Task 10C) is a sibling `<Route>` of `/`, exactly as
 * Task 10B's own docstring anticipated -- not a redesign. This route
 * matches any path segment; a syntactically malformed or nonexistent
 * `assessment_id` is not a router 404 -- `AssessmentDetailPage` itself
 * catches the resulting `ApiError` (`record_not_found`/`validation_error`)
 * and renders its own bounded, assessment-specific message, never
 * delegating to `NotFoundPage`. Only a genuinely unmatched path (e.g.
 * `/nonsense`) falls through to the `*` route below.
 */
export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/assessments/:id" element={<AssessmentDetailPage />} />
        <Route path="/network" element={<NetworkPage />} />
        <Route path="/network/:importId" element={<NetworkImportPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
