import { useEffect } from "react";

let baseDocumentTitle: string | undefined;

/** Returns the document title that was present before any page title was set. */
export function getBaseDocumentTitle(): string {
  if (baseDocumentTitle === undefined) {
    baseDocumentTitle = document.title;
  }
  return baseDocumentTitle;
}

/** Sets the browser tab title while the calling page is mounted. */
export function useDocumentTitle(title: string): void {
  useEffect(() => {
    const previousTitle = document.title;
    document.title = title;

    return () => {
      document.title = previousTitle;
    };
  }, [title]);
}
