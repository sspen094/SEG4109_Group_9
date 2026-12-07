function searchable(text) { // Normalize text for matching
  return String(text ?? "") // Treat null or undefined as ""
    .normalize("NFKD") // Split accented letters into letter and accent
    .replace(/[^a-zA-Z0-9]+/g, " ") // Replace accents and punctuation with spaces
    .trim() // Drop spaces at both ends
    .toLowerCase(); // Compare without case
} // End of searchable

export function tagLocation(review, location) { // Is this review about the location searched for?
  // A Yelp or Google place ID already points at one specific station or stop.
  // Reviews of a Yelp or Google place
  if (review.source === "yelp" || review.source === "google-maps") {
    // They are always about that place
    return { locationSpecific: true, locationMatch: "provider-place-id" };
  } // End of the place case

  // Title and text to search in
  const haystack = searchable(`${review.title ?? ""} ${review.text ?? ""}`);
  const aliases = [location.name, ...(location.aliases ?? [])] // The location name and every alias
    .map(searchable) // Normalized the same way as the text
    .filter(Boolean); // Without empty ones
  // The first alias found in the text
  const matchedAlias = aliases.find((alias) => haystack.includes(alias));

  return matchedAlias // When an alias was found
    // Found: the review is about the location
    ? { locationSpecific: true, locationMatch: matchedAlias }
    : { locationSpecific: false, locationMatch: null }; // Not found: it is not
} // End of tagLocation
