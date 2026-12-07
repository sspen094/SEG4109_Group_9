import { appendFile, mkdir, readFile } from "node:fs/promises"; // File helpers
import { dirname } from "node:path"; // Folder part of a path

export class JsonlStore { // Append-only store: one JSON record per line
  constructor(filePath) { // Remember the file; the ids are loaded later
    this.filePath = filePath; // Path of the JSONL file
    this.ids = null; // Ids already in the file, loaded on first use
  } // End of the constructor

  async loadIds() { // Read every stored id once
    if (this.ids) return; // Already loaded
    this.ids = new Set(); // Empty set to fill
    try { // The file may not exist yet
      const content = await readFile(this.filePath, "utf8"); // The whole file as text
      for (const line of content.split("\n")) { // Each line
        // Remember the id of every non-empty line
        if (line.trim()) this.ids.add(JSON.parse(line).id);
      } // End of the loop
    } catch (error) { // Reading failed
      if (error.code !== "ENOENT") throw error; // No file yet is fine; other errors are not
    } // End of the error handling
  } // End of loadIds

  async putMany(records) { // Append the records not stored yet; returns how many
    await this.loadIds(); // Make sure the known ids are loaded
    const batchIds = new Set(); // Ids seen in this batch
    const fresh = records.filter((record) => { // Keep only new records
      // Already stored, or repeated in this batch
      if (this.ids.has(record.id) || batchIds.has(record.id)) return false;
      batchIds.add(record.id); // Remember it for this batch
      return true; // Keep it
    }); // End of the filter
    if (!fresh.length) return 0; // Nothing new to write

    await mkdir(dirname(this.filePath), { recursive: true }); // Create the folder if needed
    await appendFile( // Add the lines at the end of the file
      this.filePath, // The JSONL file
      // One JSON line per record, ending with a newline
      `${fresh.map((record) => JSON.stringify(record)).join("\n")}\n`,
      "utf8", // Text encoding
    ); // End of the append
    fresh.forEach((record) => this.ids.add(record.id)); // Remember the new ids
    return fresh.length; // Number of records written
  } // End of putMany
} // End of JsonlStore
