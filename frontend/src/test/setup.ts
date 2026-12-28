import "@testing-library/jest-dom/vitest";

import { cleanup, configure } from "@testing-library/react";
import { toHaveNoViolations } from "jest-axe";
import { afterEach, expect } from "vitest";

// `@testing-library/jest-dom/vitest` (not the bare `@testing-library/
// jest-dom` package) is required here: the bare import only augments
// Jest's matcher-interface types, not Vitest's `Assertion` interface, and
// would fail `npm run typecheck` under `strict: true`.

// `findBy*` and `waitFor` give up after 1 s by default, which a slow machine
// can exceed. A wait still returns as soon as its condition holds.
configure({ asyncUtilTimeout: 5_000 });

expect.extend(toHaveNoViolations);

// `jest-axe`'s own shipped type declarations (via `@types/jest-axe`, since
// `jest-axe` itself ships no `.d.ts` at all) augment only Jest's global
// `jest.Matchers`/`@jest/expect` interfaces, not Vitest's `Assertion`
// interface -- there is no `jest-axe`-provided Vitest integration package
// (this project deliberately chose `jest-axe` over `vitest-axe`; see
// `docs/adr/0018-...` decision record and this task's own dependency
// research). Vitest's `expect.extend` still works identically at runtime
// (`jest-axe`'s only real dependency on "Jest" is `expect.extend()`
// itself), so this small, local ambient module augmentation is the
// narrowest fix: it teaches `tsc` about `toHaveNoViolations()` on Vitest's
// own `Assertion` interface without adding another dependency.
declare module "vitest" {
  // This generic parameter's default must match `@vitest/expect`'s own
  // `Assertion<T = any>` exactly, or TypeScript rejects the merge ("All
  // declarations of 'Assertion' must have identical type parameters") --
  // `T` itself is otherwise unused in this augmentation's body.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any, @typescript-eslint/no-unused-vars
  interface Assertion<T = any> {
    toHaveNoViolations(): void;
  }
  interface AsymmetricMatchersContaining {
    toHaveNoViolations(): void;
  }
}

afterEach(() => {
  cleanup();
});
