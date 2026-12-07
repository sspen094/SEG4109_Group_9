import test from "node:test"; // Node.js built-in test runner
import assert from "node:assert/strict"; // Strict assertions (=== comparisons)
import { ingestLocations } from "../src/ingest.js"; // The function under test

// Happy path: one review is fetched, tagged and stored
test("normalizes, tags, and stores reviews", async () => {
  const written = []; // Records the fake store receives
  const source = { // A fake source
    name: "reddit", // Pretends to be Reddit
    supports: () => true, // Supports every location
    fetchReviews: async () => [{ // Returns one review
      source: "reddit", // Platform name
      externalId: "abc", // Platform id
      title: "Parliament Station was clean", // Names the location
      text: "Easy trip", // Body text
      rating: null, // No rating
      author: "rider", // An author name that must not be stored
      publishedAt: "2026-01-01T00:00:00.000Z", // Posting time
      sourceUrl: "https://www.reddit.com/r/ottawa/comments/abc", // Link to the post
    }], // End of the review
  }; // End of the fake source
  const store = { // A fake store
    putMany: async (records) => { // Keeps whatever it is given
      written.push(...records); // Remember the records
      return records.length; // Report them all as new
    }, // End of putMany
  }; // End of the fake store

  const summary = await ingestLocations({ // Run the collection
    locations: [{ id: "parliament", name: "Parliament Station" }], // One location
    sources: [source], // The fake source
    store, // The fake store
  }); // End of the call

  assert.equal(summary.fetched, 1); // One review fetched
  assert.equal(summary.stored, 1); // One record stored
  assert.equal(written[0].id, "reddit:abc"); // Id built from the source and the platform id
  assert.equal(written[0].locationSpecific, true); // The title named the location
  assert.equal("author" in written[0], false); // TR9: reviewer names are not stored
}); // End of the test

test("continues when one source fails", async () => { // A failing source is reported, not fatal
  const summary = await ingestLocations({ // Run the collection
    locations: [{ id: "parliament", name: "Parliament Station" }], // One location
    sources: [{ // One fake source
      name: "reddit", // Pretends to be Reddit
      supports: () => true, // Supports every location
      fetchReviews: async () => { throw new Error("rate limited"); }, // Always fails
    }], // End of the sources
    store: { putMany: async () => 0 }, // A store that is never reached
    logger: { error: () => {} }, // Silence the error log
  }); // End of the call

  assert.equal(summary.errors.length, 1); // One error recorded
  assert.equal(summary.errors[0].message, "rate limited"); // With the source's message
}); // End of the test
