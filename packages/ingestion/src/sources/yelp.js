import { getJson } from "../http.js"; // Shared helper: fetch a URL and parse its JSON

export class YelpSource { // Yelp reviews (collected, but not loaded by the dashboard)
  name = "yelp"; // Source name written into each record

  constructor({ apiKey, request = getJson }) { // API key and request function
    // The key is required
    if (!apiKey) throw new Error("YELP_API_KEY is required for Yelp ingestion");
    this.apiKey = apiKey; // Sent as a bearer token
    this.request = request; // Replaceable in tests
  } // End of the constructor

  supports(location) { // Can this location be collected?
    return Boolean(location.yelpBusinessId); // Only when it has a Yelp business id
  } // End of supports

  async fetchReviews(location) { // Fetch the business's reviews
    const id = encodeURIComponent(location.yelpBusinessId); // Escaped so it is safe in the URL
    const result = await this.request( // Yelp Fusion reviews endpoint
      `https://api.yelp.com/v3/businesses/${id}/reviews`, // The business's reviews URL
      { headers: { Authorization: `Bearer ${this.apiKey}` } }, // Authenticate with the API key
    ); // End of the request

    return (result.reviews ?? []).map((review) => ({ // Convert each review to the shared shape
      source: this.name, // "yelp"
      // Yelp's review id, else one read from the review URL
      externalId: review.id ?? reviewIdFromUrl(review.url),
      title: "", // Yelp reviews have no title
      text: review.text ?? "", // Review text
      rating: review.rating ?? null, // Star rating
      author: review.user?.name ?? null, // Reviewer name, never stored
      publishedAt: review.time_created // When it was posted, if Yelp gives it
        ? new Date(review.time_created).toISOString() // Convert it to ISO 8601 in UTC
        : null, // Unknown when Yelp gives no date
      sourceUrl: review.url ?? null, // Link to the review
    })); // End of the conversion
  } // End of fetchReviews
} // End of YelpSource

function reviewIdFromUrl(url) { // Review id taken from the hrid query parameter
  if (!url) return null; // No URL, so no id
  try { // The URL may be malformed
    return new URL(url).searchParams.get("hrid"); // Read the hrid parameter
  } catch { // Not a valid URL
    return null; // No id
  } // End of the error handling
} // End of reviewIdFromUrl
