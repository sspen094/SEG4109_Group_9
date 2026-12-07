import { createHash } from "node:crypto"; // SHA-256 for fallback ids
import { tagLocation } from "./location.js"; // Marks reviews that mention the location

function recordId(review) { // Stable id, used to skip records already stored
  // Prefer the platform's own id
  if (review.externalId) return `${review.source}:${review.externalId}`;
  // Otherwise combine the fields that identify the review
  const identity = [review.sourceUrl, review.author, review.publishedAt, review.text].join("|");
  // Hash them into a hex string
  const fallback = createHash("sha256").update(identity).digest("hex");
  return `${review.source}:${fallback}`; // Source name plus the hash
} // End of recordId

function toStoredRecord(review, location, collectedAt) { // Shape of one JSONL line
  return { // The stored record
    id: recordId(review), // Unique id
    recordType: "review", // A review (Google stores markers instead)
    source: review.source, // Platform name
    externalId: review.externalId, // The platform's own id
    locationId: location.id, // The location searched for
    locationName: location.name, // Its name, later used as a tagging hint
    ...tagLocation(review, location), // Adds locationSpecific and locationMatch
    title: review.title, // Review or post title
    text: review.text, // Review or post body
    rating: review.rating, // Star rating, when the platform has one
    // Reviewer names are never stored (TR9); author only feeds the fallback ID hash.
    publishedAt: review.publishedAt, // When it was posted
    sourceUrl: review.sourceUrl, // Link to the original
    collectedAt, // When this run collected it
  }; // End of the record
} // End of toStoredRecord

// Collect every source for every location
export async function ingestLocations({ locations, sources, store, logger = console }) {
  const summary = { fetched: 0, stored: 0, errors: [] }; // Totals reported at the end

  for (const location of locations) { // Each location
    for (const source of sources) { // Each configured source
      if (!source.supports(location)) continue; // Skip a source with no id for this location
      try { // One failing source must not stop the others
        const reviews = await source.fetchReviews(location); // Ask the platform for reviews
        const collectedAt = new Date().toISOString(); // Collection time in UTC
        const records = reviews.map((review) => // Convert each review to a stored record
          source.toStoredRecord // Does this source have its own record format (Google)?
            ? source.toStoredRecord(review, location, collectedAt) // Yes: use that format
            : toStoredRecord(review, location, collectedAt), // No: use the shared format
        ); // End of the map
        summary.fetched += reviews.length; // Count everything fetched
        summary.stored += await store.putMany(records); // Count only the new records stored
      } catch (error) { // The request or the parsing failed
        // What failed, for the summary
        const failure = { locationId: location.id, source: source.name, message: error.message };
        summary.errors.push(failure); // Add it to the summary
        // Also log it to stderr
        logger.error(`[${source.name}] ${location.name}: ${error.message}`);
      } // End of the error handling
    } // End of the source loop
  } // End of the location loop

  return summary; // Totals and errors
} // End of ingestLocations
