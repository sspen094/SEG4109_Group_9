import test from "node:test"; // Node.js built-in test runner
import assert from "node:assert/strict"; // Strict assertions
import { mkdtemp, readFile, rm } from "node:fs/promises"; // Temporary folder and file helpers
import { join } from "node:path"; // Joins path parts
import { tmpdir } from "node:os"; // The system's temporary folder
import { JsonlStore } from "../src/store.js"; // The class under test

// Duplicates are never written
test("deduplicates records within and across runs", async (context) => {
  const directory = await mkdtemp(join(tmpdir(), "otrs-ingestion-")); // A new temporary folder
  context.after(() => rm(directory, { recursive: true, force: true })); // Delete it after the test
  const file = join(directory, "reviews.jsonl"); // The JSONL file inside it
  const store = new JsonlStore(file); // Store under test

  // Repeated in one batch: written once
  assert.equal(await store.putMany([{ id: "one" }, { id: "one" }]), 1);
  // Already stored: only "two" is written
  assert.equal(await store.putMany([{ id: "one" }, { id: "two" }]), 1);

  const lines = (await readFile(file, "utf8")).trim().split("\n"); // Lines in the file
  // Each id once, in order
  assert.deepEqual(lines.map((line) => JSON.parse(line).id), ["one", "two"]);
}); // End of the test
