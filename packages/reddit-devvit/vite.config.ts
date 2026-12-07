import { devvit } from "@devvit/start/vite"; // Vite plugin that builds a Devvit app
import { defineConfig } from "vite"; // Typed helper for the Vite config

export default defineConfig({ // The build configuration
  plugins: [devvit()], // Build with the Devvit plugin
}); // End of the config
