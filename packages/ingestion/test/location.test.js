import test from "node:test"; // Node.js built-in test runner
import assert from "node:assert/strict"; // Strict assertions
import { tagLocation } from "../src/location.js"; // The function under test

const location = { // A test location
  name: "Parliament Station", // Its name
  aliases: ["Parliament O-Train", "Parlement Station"], // Other names for it
}; // End of the location

test("tags a Reddit post that names a location alias", () => { // An alias in the title is found
  const tag = tagLocation( // Tag a post
    // A post that uses an alias in its title
    { source: "reddit", title: "Delay at Parliament O-Train", text: "" },
    location, // The test location
  ); // End of the call
  // Matched, with the alias in its normalized form
  assert.deepEqual(tag, { locationSpecific: true, locationMatch: "parliament o train" });
}); // End of the test

test("does not tag a generic Reddit post", () => { // A post that names no location
  const tag = tagLocation( // Tag a post
    // A post about the whole network
    { source: "reddit", title: "Thoughts on the whole network?", text: "" },
    location, // The test location
  ); // End of the call
  assert.deepEqual(tag, { locationSpecific: false, locationMatch: null }); // Not location-specific
}); // End of the test

test("provider place IDs are location-specific", () => { // Reviews of a place always count
  assert.deepEqual( // Compare the result with the expected tag
    tagLocation({ source: "yelp", text: "Nice stop" }, location), // Tag a Yelp review
    // Expected: location-specific through the place id
    { locationSpecific: true, locationMatch: "provider-place-id" },
  ); // End of the assertion
}); // End of the test
