import { getJson } from "../http.js"; // Shared helper: fetch a URL and parse its JSON

export class DevvitRedditSource { // Reddit search through the team's Devvit app
  name = "reddit"; // Source name written into each record

  // Endpoint URL, app token and request function
  constructor({ endpoint, token, request = getJson }) {
    // The endpoint is required
    if (!endpoint) throw new Error("REDDIT_DEVVIT_ENDPOINT is required for Reddit ingestion");
    // The token is required
    if (!token) throw new Error("REDDIT_DEVVIT_TOKEN is required for Reddit ingestion");
    this.endpoint = endpoint; // URL of /external/reviews/search
    this.token = token; // Sent as a bearer token
    this.request = request; // Replaceable in tests
  } // End of the constructor

  supports(location) { // Can this location be collected?
    return Boolean(location.reddit?.query); // Only when it has a Reddit search query
  } // End of supports

  async fetchReviews(location) { // Search Reddit for posts about the location
    const result = await this.request(this.endpoint, { // POST the search to the Devvit app
      method: "POST", // The endpoint expects POST
      headers: { // Request headers
        Authorization: `Bearer ${this.token}`, // Proves the caller is allowed
        "Content-Type": "application/json", // The body is JSON
      }, // End of the headers
      body: JSON.stringify({ // Search parameters as JSON
        query: location.reddit.query, // Words to search for
        subreddit: location.reddit.subreddit ?? "all", // One subreddit, or all of Reddit
        // At most 25 posts unless the location sets another limit
        limit: location.reddit.limit ?? 25,
      }), // End of the body
    }); // End of the request

    return (result.posts ?? []).map((post) => ({ // Convert each post to the shared review shape
      source: this.name, // "reddit"
      externalId: post.id, // Reddit's post id
      title: post.title ?? "", // Post title
      text: post.body ?? "", // Post body
      rating: null, // Reddit posts have no rating
      author: post.author ?? null, // Only feeds the fallback id hash; never stored (TR9)
      publishedAt: post.createdAt ?? null, // When it was posted
      sourceUrl: post.permalink // Link to the post, when there is a permalink
        // Make it a full reddit.com URL
        ? new URL(post.permalink, "https://www.reddit.com").toString()
        : null, // No link otherwise
    })); // End of the conversion
  } // End of fetchReviews
} // End of DevvitRedditSource
