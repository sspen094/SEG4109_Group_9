import { getJson } from "../http.js"; // Shared helper: fetch a URL and parse its JSON

// Apple's public customer-reviews RSS feed (JSON format). It needs no API key
// and returns up to 50 of the most recent reviews per page, 10 pages at most.
// The reviewer's nickname is not collected (TR9).
export class AppStoreSource { // Collects reviews of an iOS app
  name = "app-store"; // Source name written into each record

  constructor({ request = getJson } = {}) { // The request function can be replaced in tests
    this.request = request; // Keep it for fetchReviews
  } // End of the constructor

  supports(location) { // Can this location be collected?
    // Only when it has a numeric App Store app id
    return /^\d+$/.test(String(location.appStore?.appId ?? ""));
  } // End of supports

  async fetchReviews(location) { // Download the newest reviews
    // App id, store country (Canada by default) and number of pages
    const { appId, country = "ca", pages = 1 } = location.appStore;
    const pageCount = Math.min(Math.max(Math.trunc(pages), 1), 10); // A whole number from 1 to 10
    const reviews = []; // Collected reviews

    for (let page = 1; page <= pageCount; page += 1) { // Each page in turn
      // Apple's JSON feed has returned no entries for "/page=1/" URLs while the
      // same URL without a page number works, so page 1 omits it.
      const pagePart = page === 1 ? "" : `/page=${page}`; // No page number in the URL for page 1
      const result = await this.request( // Download one page
        // Store country and the customer reviews feed
        `https://itunes.apple.com/${encodeURIComponent(country)}/rss/customerreviews`
          // Page, app id, newest first, JSON format
          + `${pagePart}/id=${encodeURIComponent(appId)}/sortby=mostrecent/json`,
      ); // End of the request
      // A feed with one entry returns an object instead of an array, and older
      // feeds put the app's own metadata first, without a rating.
      // Always an array, even when there is one entry
      const entries = [].concat(result.feed?.entry ?? [])
        // Keep real reviews: they have a rating and text
        .filter((entry) => entry["im:rating"] && entry.content?.label);
      if (!entries.length) break; // No more reviews, so stop paging

      reviews.push(...entries.map((entry) => ({ // Convert each entry to the shared review shape
        source: this.name, // "app-store"
        externalId: entry.id?.label ?? null, // Apple's review id
        title: entry.title?.label ?? "", // Review title
        text: entry.content.label, // Review text
        rating: Number(entry["im:rating"].label), // Star rating as a number
        author: null, // The nickname is not collected (TR9)
        publishedAt: entry.updated?.label // When the review was posted, if Apple gives it
          ? new Date(entry.updated.label).toISOString() // Convert it to ISO 8601 in UTC
          : null, // Unknown when Apple gives no date
        sourceUrl: `https://apps.apple.com/${country}/app/id${appId}`, // The app's store page
      }))); // End of the entry conversion
    } // End of the page loop

    return reviews; // Every review collected
  } // End of fetchReviews
} // End of AppStoreSource
