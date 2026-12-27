import { useEffect, useState } from "react";

import { listAssessmentReviews } from "../api/assessments";
import { getReviewQueueState, type ReviewQueueState } from "../utils/queueView";

const MAX_ASSESSMENTS = 50;
const MAX_CONCURRENT_REQUESTS = 6;

/** Fetch authoritative review histories for a bounded set of visible rows. */
export function useReviewStates(assessmentIds: readonly string[]): Readonly<Record<string, ReviewQueueState>> {
  const idsKey = JSON.stringify(assessmentIds);
  const idsForRender = [...new Set(assessmentIds)];
  const initialForRender = makeInitialStates(idsForRender);
  const [snapshot, setSnapshot] = useState<{
    key: string;
    states: Record<string, ReviewQueueState>;
  }>({ key: "", states: {} });

  useEffect(() => {
    const ids = [...new Set(JSON.parse(idsKey) as string[])];
    const requestedIds = ids.slice(0, MAX_ASSESSMENTS);
    const initial = makeInitialStates(ids);

    const controller = new AbortController();
    let nextIndex = 0;

    async function fetchNext(): Promise<void> {
      while (!controller.signal.aborted) {
        const index = nextIndex;
        nextIndex += 1;
        const id = requestedIds[index];
        if (id === undefined) return;

        try {
          const reviews = await listAssessmentReviews(id, controller.signal);
          if (controller.signal.aborted) return;
          const latest = reviews[reviews.length - 1] ?? null;
          setSnapshot((current) => {
            const states = current.key === idsKey ? current.states : initial;
            return {
              key: idsKey,
              states: { ...states, [id]: getReviewQueueState(latest?.decision ?? null) },
            };
          });
        } catch {
          if (controller.signal.aborted) return;
          setSnapshot((current) => {
            const states = current.key === idsKey ? current.states : initial;
            return { key: idsKey, states: { ...states, [id]: "unavailable" } };
          });
        }
      }
    }

    const workerCount = Math.min(MAX_CONCURRENT_REQUESTS, requestedIds.length);
    void Promise.all(Array.from({ length: workerCount }, () => fetchNext()));

    return () => controller.abort();
  }, [idsKey]);

  return snapshot.key === idsKey ? snapshot.states : initialForRender;
}

function makeInitialStates(ids: readonly string[]): Record<string, ReviewQueueState> {
  const states: Record<string, ReviewQueueState> = {};
  for (const id of ids.slice(0, MAX_ASSESSMENTS)) states[id] = "loading";
  for (const id of ids.slice(MAX_ASSESSMENTS)) states[id] = "unavailable";
  return states;
}
