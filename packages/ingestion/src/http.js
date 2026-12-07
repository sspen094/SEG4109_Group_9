export async function getJson(url, options = {}) { // Fetch a URL and parse its JSON body
  const response = await fetch(url, options); // Built-in fetch (Node.js 18 or newer)
  if (!response.ok) { // Status outside 200 to 299
    const body = await response.text(); // Read the error body
    // Include the status, the URL and the first 300 characters of the body
    throw new Error(`${response.status} ${response.statusText} from ${url}: ${body.slice(0, 300)}`);
  } // End of the error case
  return response.json(); // The parsed JSON
} // End of getJson
