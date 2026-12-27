import { globSync, readFileSync } from "node:fs";
import { expect, it } from "vitest";

const files = globSync("src/app/**/route.ts").filter((path) => !path.includes("api/health"));

it("finds the route handlers", () => expect(files.length).toBeGreaterThanOrEqual(2));

it.each(files)("%s asks the guard first", (path) => {
  expect(readFileSync(path, "utf8")).toMatch(/refuse\(request, settings\)/);
});
