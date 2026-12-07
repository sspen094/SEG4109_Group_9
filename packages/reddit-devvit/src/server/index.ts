import { serve } from "@hono/node-server"; // Runs a Hono app on Node's HTTP server
// Devvit's server hooks and its Reddit API client
import { createServer, getServerPort, reddit } from "@devvit/web/server";
import { Hono } from "hono"; // Small web framework for the route

type SearchRequest = { // Shape of the JSON body the ingestion package sends
  query?: string; // Words to search for (required at run time)
  subreddit?: string; // Subreddit name, or "all"
  limit?: number; // Maximum number of posts
}; // End of the type

const app = new Hono(); // The web app

// The endpoint the ingestion package calls
app.post("/external/reviews/search", async (context) => {
  const input = await context.req.json<SearchRequest>(); // Parse the JSON body
  const query = input.query?.trim(); // Search words without surrounding spaces
  const subreddit = input.subreddit?.trim() || "all"; // Default: search all of Reddit
  // A whole number from 1 to 100, default 25
  const limit = Math.min(Math.max(Math.trunc(input.limit ?? 25), 1), 100);

  if (!query) { // No search words
    return context.json({ error: "query is required" }, 400); // Reject with 400 Bad Request
  } // End of the check

  // Reddit's official search API, within its rate limits (TR10)
  const listing = reddit.searchPosts({
    query, // The search words
    // undefined searches every subreddit
    subredditName: subreddit === "all" ? undefined : subreddit,
    sort: "new", // Newest posts first
    timeframe: "all", // Any posting date
    limit, // Page size
  }); // End of the search options

  const posts = []; // Posts to return
  for await (const post of listing) { // Read the results page by page
    posts.push({ // Keep only the fields the ingestion package uses
      id: post.id, // Reddit post id
      title: post.title, // Post title
      body: post.body ?? "", // Post text, "" for link posts
      author: post.authorName, // Author name (the ingestion package never stores it)
      createdAt: post.createdAt.toISOString(), // Posting time in ISO 8601
      permalink: post.permalink, // Relative link to the post
    }); // End of the post
    if (posts.length >= limit) break; // Stop once enough posts were read
  } // End of the loop

  return context.json({ posts }); // Reply with the posts as JSON
}); // End of the route

serve({ // Start the HTTP server
  fetch: app.fetch, // Hand every request to the Hono app
  createServer, // Use Devvit's server factory
  port: getServerPort(), // Port assigned by Devvit
}); // End of the server options
