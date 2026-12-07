import { readFile } from "node:fs/promises"; // Reads the locations file
import { resolve } from "node:path"; // Turns relative paths into absolute ones
import { loadEnvFile } from "node:process"; // Built-in .env loader (Node.js 20.12 or newer)
import { fileURLToPath } from "node:url"; // Converts this module's URL into a file path
import { ingestLocations } from "./ingest.js"; // The collection loop
import { JsonlStore } from "./store.js"; // Appends records to the JSONL file
import { AppStoreSource } from "./sources/app-store.js"; // Apple's public reviews feed
import { DevvitRedditSource } from "./sources/devvit-reddit.js"; // Reddit, through the Devvit app
import { GoogleMapsSource } from "./sources/google-maps.js"; // Google Places
import { YelpSource } from "./sources/yelp.js"; // Yelp Places

// Folder of this package (one level above src)
const packageDirectory = resolve(fileURLToPath(new URL("..", import.meta.url)));
// npm runs workspace scripts with the package as cwd. INIT_CWD retains the
// directory where the user actually invoked npm (normally the repository root).
// Where npm was started, else the current folder
const invocationDirectory = process.env.INIT_CWD ?? process.cwd();
// Locations file: first argument, default locations.json
const configPath = resolve(invocationDirectory, process.argv[2] ?? "locations.json");
// Output file: second argument, default data/reviews.jsonl
const outputPath = resolve(invocationDirectory, process.argv[3] ?? "data/reviews.jsonl");

// Load the repository's .env without an extra dependency. Values already set
// in the shell take precedence over values from the file.
try { // The .env file may not exist
  // Read .env from the folder where npm was started
  loadEnvFile(resolve(invocationDirectory, ".env"));
} catch (error) { // Reading it failed
  if (error.code !== "ENOENT") throw error; // A missing file is fine; any other error stops the run
} // End of the .env step

// The places to collect feedback for
const locations = JSON.parse(await readFile(configPath, "utf8"));

// Apple's public reviews feed needs no credential, so it runs for every
// location that names an App Store app.
const sources = [new AppStoreSource()]; // Always collect App Store reviews
if (process.env.REDDIT_DEVVIT_ENDPOINT || process.env.REDDIT_DEVVIT_TOKEN) { // Reddit is configured
  sources.push(new DevvitRedditSource({ // Add the Reddit source
    endpoint: process.env.REDDIT_DEVVIT_ENDPOINT, // URL of the Devvit endpoint
    token: process.env.REDDIT_DEVVIT_TOKEN, // The Devvit app token
  })); // End of the Reddit source
} // End of the Reddit check
if (process.env.YELP_API_KEY) { // A Yelp key is set
  sources.push(new YelpSource({ apiKey: process.env.YELP_API_KEY })); // Add the Yelp source
} // End of the Yelp check
if (process.env.GOOGLE_MAPS_API_KEY) { // A Google key is set
  // Add the Google Maps source
  sources.push(new GoogleMapsSource({ apiKey: process.env.GOOGLE_MAPS_API_KEY }));
} // End of the Google check

// No location can be collected by any configured source
if (!locations.some((location) => sources.some((source) => source.supports(location)))) {
  throw new Error( // Stop with a helpful message
    // Names the locations file
    `No location in ${configPath} can be collected with the configured credentials.`
      + ` See ${resolve(packageDirectory, "README.md")}`, // Points to the package README
  ); // End of the error
} // End of the check

const summary = await ingestLocations({ // Collect from every source for every location
  locations, // Places to search for
  sources, // The configured sources
  store: new JsonlStore(outputPath), // Where new records are appended
}); // End of the call
// Print the summary as JSON; the Python scheduler reads it
console.log(JSON.stringify(summary, null, 2));
if (summary.errors.length) process.exitCode = 1; // Exit with code 1 when any source failed
