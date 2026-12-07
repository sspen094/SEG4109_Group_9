import { getJson } from "../http.js"; // Shared helper: fetch a URL and parse its JSON

export class GoogleMapsSource { // Google Places reviews, kept only as collection markers
  name = "google-maps"; // Source name written into each record
  storageMode = "reference-only"; // Review text is never stored for this source

  constructor({ apiKey, request = getJson }) { // API key and request function
    // The key is required
    if (!apiKey) throw new Error("GOOGLE_MAPS_API_KEY is required for Google Maps ingestion");
    this.apiKey = apiKey; // Sent in a request header
    this.request = request; // Replaceable in tests
  } // End of the constructor

  supports(location) { // Can this location be collected?
    return Boolean(location.googlePlaceId); // Only when it has a Google place id
  } // End of supports

  async fetchReviews(location) { // Fetch a place's reviews (Google returns at most 5, TR10)
    const placeId = encodeURIComponent(location.googlePlaceId); // Escaped so it is safe in the URL
    const result = await this.request( // Places API (New) place details
      `https://places.googleapis.com/v1/places/${placeId}`, // The place's URL
      { // Request options
        headers: { // Request headers
          "X-Goog-Api-Key": this.apiKey, // The API key
          "X-Goog-FieldMask": "id,reviews", // Ask only for the id and the reviews
        }, // End of the headers
      }, // End of the options
    ); // End of the request

    return (result.reviews ?? []).map((review) => ({ // Convert each review to the shared shape
      source: this.name, // "google-maps"
      externalId: review.name, // Google's review resource name
      title: "", // Google reviews have no title
      text: review.text?.text ?? "", // Review text, kept in memory only
      rating: review.rating ?? null, // Star rating
      author: review.authorAttribution?.displayName ?? null, // Reviewer name, never stored
      publishedAt: review.publishTime ?? null, // When it was posted
      sourceUrl: review.googleMapsUri ?? null, // Link to the review
      placeId: result.id ?? location.googlePlaceId, // Place id for the marker record
    })); // End of the conversion
  } // End of fetchReviews

  // Replaces the shared record format for this source
  toStoredRecord(review, location, collectedAt) {
    // Google permits storing place IDs, but not copied Places review content.
    // Keep the fetched review transient and persist only a collection marker.
    return { // The marker record
      id: `google-maps:${location.id}:${review.placeId}`, // One marker per location and place
      recordType: "collection-reference", // Not a review; the Python side skips it
      source: this.name, // "google-maps"
      locationId: location.id, // The location searched for
      placeId: review.placeId, // Storing place ids is allowed
      collectedAt, // When it was collected
      // Explains why there is no text
      note: "Review content was not cached; fetch it from Places when needed.",
    }; // End of the marker
  } // End of toStoredRecord
} // End of GoogleMapsSource
