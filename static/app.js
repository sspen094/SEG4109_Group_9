(() => { // Runs once in its own scope, keeping names out of the global scope
  "use strict"; // Stricter JavaScript rules

  const toggle = document.querySelector(".nav-toggle"); // The menu button
  const nav = document.getElementById("primary-nav"); // The navigation links
  if (!toggle || !nav) return; // Pages without a menu (the login page) stop here

  const mobile = window.matchMedia("(max-width: 760px)"); // Matches narrow screens (760 px or less)
  function syncNavigation() { // Show or hide the menu to suit the screen width
    toggle.hidden = !mobile.matches; // The button only appears on narrow screens
    if (!mobile.matches) { // Wide screen
      toggle.setAttribute("aria-expanded", "false"); // Reset the button state
      nav.hidden = false; // Always show the links
    } else { // Narrow screen
      // Show the links only while the menu is open
      nav.hidden = toggle.getAttribute("aria-expanded") !== "true";
    } // End of the width check
  } // End of syncNavigation

  toggle.addEventListener("click", () => { // Menu button clicked
    const expanded = toggle.getAttribute("aria-expanded") === "true"; // Was the menu open?
    // Flip the state, which screen readers announce
    toggle.setAttribute("aria-expanded", String(!expanded));
    nav.hidden = expanded; // Hide the links if it was open, show them if not
  }); // End of the click handler
  mobile.addEventListener("change", syncNavigation); // Update when the width crosses 760 px
  syncNavigation(); // Set the right state when the page loads
})(); // Run the function immediately
