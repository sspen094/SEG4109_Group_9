import test from "node:test"; // Node.js built-in test runner
import assert from "node:assert/strict"; // Strict assertions
import { AppStoreSource } from "../src/sources/app-store.js"; // Source under test
import { DevvitRedditSource } from "../src/sources/devvit-reddit.js"; // Source under test
import { YelpSource } from "../src/sources/yelp.js"; // Source under test

// App Store: paging, parsing and no reviewer names
test("collects App Store reviews from the public RSS feed without reviewer names", async () => {
  const urls = []; // URLs the source requested
  const source = new AppStoreSource({ // Source with a fake request function
    request: async (url) => { // Called instead of the network
      urls.push(url); // Remember the URL
      if (url.includes("/page=2/")) return { feed: {} }; // Page 2 is empty
      return { // Page 1 has two entries
        feed: { // The feed object
          entry: [ // The entry list
            { "im:name": { label: "App metadata entry" } }, // App metadata, which has no rating
            { // A real review
              id: { label: "14704526375" }, // Review id
              author: { name: { label: "SomeRider" } }, // Nickname that must not be collected
              title: { label: "Travel planner" }, // Title
              content: { label: "No delay alerts in the app" }, // Text
              "im:rating": { label: "1" }, // One star
              updated: { label: "2026-10-24T01:23:36-07:00" }, // Time with a Pacific time offset
            }, // End of the review
          ], // End of the entries
        }, // End of the feed
      }; // End of the page
    }, // End of the fake request
  }); // End of the source

  // Asks for 3 pages of a numeric app id
  const location = { appStore: { appId: "1436639405", country: "ca", pages: 3 } };
  assert.equal(source.supports(location), true); // A numeric app id is supported
  // A placeholder id is not
  assert.equal(source.supports({ appStore: { appId: "replace-me" } }), false);

  const reviews = await source.fetchReviews(location); // Collect
  assert.equal(urls.length, 2); // stops at the first empty page
  // The page 1 URL has no page number
  assert.match(urls[0], /itunes\.apple\.com\/ca\/rss\/customerreviews\/id=1436639405\//);
  assert.match(urls[1], /\/customerreviews\/page=2\/id=1436639405\//); // The page 2 URL has one
  assert.equal(reviews.length, 1); // The metadata entry was skipped
  assert.equal(reviews[0].externalId, "14704526375"); // Review id kept
  assert.equal(reviews[0].rating, 1); // Rating as a number
  assert.equal(reviews[0].author, null); // No nickname (TR9)
  assert.equal(reviews[0].publishedAt, "2026-10-24T08:23:36.000Z"); // Converted to UTC
}); // End of the test

// Reddit: request format and response handling
test("collects Reddit posts through the Devvit bridge", async () => {
  let receivedOptions; // Options the source sent
  const source = new DevvitRedditSource({ // Source with a fake request function
    endpoint: "https://collector.example/external/reviews/search", // Made-up endpoint
    token: "devvit_at_test", // Made-up token
    request: async (_url, options) => { // Called instead of the network
      receivedOptions = options; // Remember the options
      return { // One post
        posts: [{ // The post list
          id: "t3_abc", // Post id
          title: "Parliament Station", // Title
          body: "Clean platform", // Body
          author: "rider", // Author
          createdAt: "2026-11-01T12:00:00.000Z", // Posting time
          permalink: "/r/ottawa/comments/abc/review/", // Relative link
        }], // End of the post
      }; // End of the response
    }, // End of the fake request
  }); // End of the source

  const [review] = await source.fetchReviews({ // Search, keeping the first result
    // Query, subreddit and limit
    reddit: { query: "Parliament Station", subreddit: "ottawa", limit: 10 },
  }); // End of the call

  // Token sent as a bearer header
  assert.equal(receivedOptions.headers.Authorization, "Bearer devvit_at_test");
  assert.deepEqual(JSON.parse(receivedOptions.body), { // The JSON body that was sent
    query: "Parliament Station", // The query
    subreddit: "ottawa", // The subreddit
    limit: 10, // The limit
  }); // End of the expected body
  assert.equal(review.externalId, "t3_abc"); // Post id kept
  // Full URL built from the permalink
  assert.equal(review.sourceUrl, "https://www.reddit.com/r/ottawa/comments/abc/review/");
}); // End of the test

// Yelp: the id comes from the URL when it is missing
test("uses Yelp's hrid URL parameter when the response omits an id", async () => {
  const source = new YelpSource({ // Source with a fake request function
    apiKey: "test-key", // Made-up key
    request: async () => ({ // Called instead of the network
      reviews: [{ // One review
        url: "https://www.yelp.com/biz/a-station?hrid=review-123", // Its id is only in the URL
        text: "Useful station", // Text
        rating: 4, // Rating
        user: { name: "Rider" }, // Reviewer
      }], // End of the review
    }), // End of the response
  }); // End of the source

  const [review] = await source.fetchReviews({ yelpBusinessId: "station" }); // Fetch the reviews
  assert.equal(review.externalId, "review-123"); // Id read from the hrid parameter
}); // End of the test
