/* Overview figures: sentiment charts (Chart.js) and the stop hotspot map
   (Leaflet). Every figure also has a server-rendered data table, so the page
   still works when a CDN cannot be reached. */
(() => { // Runs once in its own scope, keeping names out of the global scope
  "use strict"; // Stricter JavaScript rules

  // Chart and map data the server embedded in the page as JSON
  const data = JSON.parse(document.getElementById("overview-data").textContent);
  const token = (name) => // Read a colour or size defined as a CSS variable
    // Its value on the root element, without spaces
    getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const SENTIMENTS = [ // The three sentiment series, in stacking order
    // Data key, legend label and colour variable
    { key: "negative", label: "Negative", color: "--neg" },
    { key: "neutral", label: "Neutral", color: "--neu" }, // Neutral series
    { key: "positive", label: "Positive", color: "--pos" }, // Positive series
  ]; // End of the series list
  // Dates such as "Nov 23" in the browser's language
  const dayFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });
  // Months such as "Nov 2026" in the browser's language
  const monthFormat = new Intl.DateTimeFormat(undefined, { month: "short", year: "numeric" });

  function showNote(box, text) { // Replace a figure with a message
    const note = document.createElement("div"); // The message element
    note.className = "offline"; // Styled as a notice
    note.textContent = text; // textContent never runs HTML
    box.replaceChildren(note); // Swap the figure for the message
    // The data table in the same card, if any
    const details = box.closest(".card") && box.closest(".card").querySelector("details");
    if (details) details.open = true; // Open it so the data is visible instead
  } // End of showNote

  // ---- Charts -----------------------------------------------------------------

  // Only the visible top segment of a stack gets the rounded data end.
  function isTopSegment(ctx) { // True for the topmost visible segment of a stacked bar
    const { chart, dataIndex, datasetIndex } = ctx; // The chart, the bar's position and its series
    for (let d = chart.data.datasets.length - 1; d >= 0; d -= 1) { // From the top series downwards
      // The first visible series with a value in this bar
      if (chart.isDatasetVisible(d) && (chart.data.datasets[d].data[dataIndex] || 0) > 0) {
        return d === datasetIndex; // Is it this segment's series?
      } // End of the check
    } // End of the loop
    return false; // No series has a value here
  } // End of isTopSegment

  function tooltip(unit) { // Tooltip settings shared by every chart
    return { // Chart.js tooltip options
      backgroundColor: token("--surface"), // Card background colour
      titleColor: token("--ink-2"), // Secondary text colour for the title
      bodyColor: token("--ink"), // Main text colour for the values
      borderColor: token("--axis"), // Thin border colour
      borderWidth: 1, // Border width in pixels
      padding: 10, // Space inside the tooltip
      usePointStyle: true, // Use a custom colour marker
      callbacks: { // Functions that build the tooltip text
        label: (ctx) => ` ${ctx.formattedValue} ${unit(ctx)}`, // For example "12 negative"
        labelColor: (ctx) => ({ // Colour of each row's marker
          borderColor: ctx.dataset.backgroundColor, // The series colour
          backgroundColor: ctx.dataset.backgroundColor, // The series colour
          borderWidth: 2, // Marker thickness
        }), // End of labelColor
        // Draw the marker as a short line
        labelPointStyle: () => ({ pointStyle: "line", rotation: 0 }),
      }, // End of the callbacks
    }; // End of the tooltip options
  } // End of tooltip

  // Chart options; horizontal bars are used for rankings
  function options(horizontal, { legend = true, unit = (ctx) => ctx.dataset.label.toLowerCase() } = {}) {
    const valueAxis = { // The axis that shows counts
      stacked: true, // Series stack on top of each other
      beginAtZero: true, // Counts start at 0
      ticks: { precision: 0, color: token("--ink-2") }, // Whole numbers only
      grid: { color: token("--grid") }, // Light grid lines
      border: { color: token("--axis") }, // Axis line colour
    }; // End of the value axis
    const categoryAxis = { // The axis that shows periods, routes or categories
      stacked: true, // Must match the value axis
      // Skip labels that do not fit; never rotate them
      ticks: { color: token("--ink-2"), autoSkip: true, maxRotation: 0 },
      grid: { display: false }, // No grid lines
      border: { color: token("--axis") }, // Axis line colour
    }; // End of the category axis
    return { // The Chart.js options
      responsive: true, // Resize with the container
      maintainAspectRatio: false, // Fill the height the CSS gives the container
      animation: false, // Draw at once, with no motion
      indexAxis: horizontal ? "y" : "x", // Horizontal bars put the categories on the y axis
      // Hovering anywhere in a bar's row or column shows its tooltip
      interaction: { mode: "index", intersect: false, axis: horizontal ? "y" : "x" },
      // Assign the two axes to suit the orientation
      scales: horizontal ? { x: valueAxis, y: categoryAxis } : { x: categoryAxis, y: valueAxis },
      plugins: { // Plugin settings
        legend: { // Legend settings
          display: legend, // Shown unless turned off
          position: "top", // Above the chart
          align: "start", // Left aligned
          labels: { // Legend items
            color: token("--ink-2"), // Secondary text colour
            boxWidth: 12, // Colour box width
            boxHeight: 12, // Colour box height
            useBorderRadius: true, // Round the colour boxes
            borderRadius: 3, // Corner radius in pixels
            generateLabels: (chart) => // Build the legend items
              // Start from Chart.js's own legend items
              Chart.defaults.plugins.legend.labels.generateLabels(chart).map((item) => ({
                // Same items, with the outline drawn in the fill colour and no line width
                ...item, strokeStyle: item.fillStyle, lineWidth: 0,
              })), // End of the legend items
          }, // End of the labels
        }, // End of the legend
        tooltip: tooltip(unit), // Shared tooltip settings
      }, // End of the plugins
    }; // End of the options
  } // End of options

  function sentimentDatasets(valuesFor, horizontal) { // One stacked series per sentiment
    return SENTIMENTS.map((s) => ({ // Build each series
      label: s.label, // Legend label
      data: valuesFor(s.key), // Its values
      backgroundColor: token(s.color), // Its colour
      borderColor: token("--surface"), // Border in the background colour
      borderWidth: horizontal ? { right: 2 } : { top: 2 },  // 2px surface gap
      borderSkipped: "start", // No border at the base of the bar
      borderRadius: (ctx) => (isTopSegment(ctx) ? 4 : 0), // Round only the top segment
      maxBarThickness: 24, // Bars at most 24 px thick
    })); // End of the series
  } // End of sentimentDatasets

  // Value at the tip of each bar, in the secondary text colour.
  const valueAtTip = { // Chart.js plugin that writes each bar's value
    id: "valueAtTip", // Plugin name
    afterDatasetsDraw(chart) { // Runs after the bars are drawn
      const { ctx } = chart; // The canvas drawing context
      ctx.save(); // Keep the current drawing settings
      ctx.fillStyle = token("--ink-2"); // Secondary text colour
      ctx.font = `12px ${getComputedStyle(document.body).fontFamily}`; // The page's font at 12 px
      ctx.textBaseline = "middle"; // Center the text vertically on the bar
      chart.getDatasetMeta(0).data.forEach((bar, i) => { // Each bar of the first series
        const value = chart.data.datasets[0].data[i]; // Its value
        // Write it 6 px past the end of the bar
        if (value > 0) ctx.fillText(String(value), bar.x + 6, bar.y);
      }); // End of the loop
      ctx.restore(); // Put the drawing settings back
    }, // End of afterDatasetsDraw
  }; // End of the plugin

  function drawTrend(canvas) { // Sentiment over time chart
    const t = data.trend; // Periods and counts from the server
    const labels = t.periods.map((p) => { // Axis label for each period
      const d = new Date(`${p}T00:00:00`); // Local midnight, so the date does not shift
      // "Nov 2026" for months, "Nov 23" for weeks
      return t.granularity === "month" ? monthFormat.format(d) : dayFormat.format(d);
    }); // End of the labels
    const opts = options(false); // Vertical bars
    opts.plugins.tooltip.callbacks.title = (items) => // Tooltip title for the hovered period
      // The month, or "Week of" and the start date
      t.granularity === "month" ? labels[items[0].dataIndex] : `Week of ${labels[items[0].dataIndex]}`;
    return new Chart(canvas, { // Draw the chart
      type: "bar", // Bar chart
      // Stacked counts per period
      data: { labels, datasets: sentimentDatasets((key) => t.series[key], false) },
      options: opts, // The options built above
    }); // End of the chart
  } // End of drawTrend

  function drawRoutes(canvas) { // Routes with the most negative feedback
    const rows = data.byRoute; // One row per route
    return new Chart(canvas, { // Draw the chart
      type: "bar", // Bar chart
      data: { // Chart data
        labels: rows.map((r) => r.name), // Route names
        // Stacked counts per route
        datasets: sentimentDatasets((key) => rows.map((r) => r[key]), true),
      }, // End of the data
      options: options(true), // Horizontal bars
    }); // End of the chart
  } // End of drawRoutes

  function drawCategories(canvas) { // Negative items per issue category
    const rows = data.byCategory; // One row per category
    // Horizontal bars, one series, no legend
    const opts = options(true, { legend: false, unit: () => "negative items" });
    opts.layout = { padding: { right: 28 } }; // Room on the right for the value labels
    return new Chart(canvas, { // Draw the chart
      type: "bar", // Bar chart
      data: { // Chart data
        labels: rows.map((r) => r.label), // Category names
        datasets: [{ // A single series
          label: "Negative items", // Its name
          data: rows.map((r) => r.negative), // Negative counts
          backgroundColor: token("--neg"), // The negative colour
          borderSkipped: "start", // No border at the base
          borderRadius: 4, // Rounded ends
          maxBarThickness: 24, // Bars at most 24 px thick
        }], // End of the series
      }, // End of the data
      options: opts, // The options built above
      plugins: [valueAtTip], // Write each value at the tip of its bar
    }); // End of the chart
  } // End of drawCategories

  const figures = [ // Each chart: canvas id, draw function and a check for no data
    // Trend chart
    { id: "trend-chart", draw: drawTrend, empty: () => data.trend.periods.length === 0 },
    { id: "route-chart", draw: drawRoutes, empty: () => data.byRoute.length === 0 }, // Route chart
    // Category chart
    { id: "category-chart", draw: drawCategories, empty: () => data.byCategory.length === 0 },
  ]; // End of the figures
  let charts = []; // Charts currently drawn

  function drawCharts() { // Draw, or redraw, every chart
    charts.forEach((c) => c.destroy()); // Remove the old charts first
    charts = []; // Start a new list
    figures.forEach((f) => { // Each figure
      const canvas = document.getElementById(f.id); // Its canvas element
      if (!canvas) return; // Not on this page
      if (f.empty()) { // No data for the current filters
        // Say so instead of drawing an empty chart
        showNote(canvas.parentElement, "No feedback matches these filters.");
      } else if (!window.Chart) { // Chart.js did not load from the CDN
        showNote(canvas.parentElement, // Explain, and point to the data table
          // The message shown in place of the chart
          "The chart library could not load (no internet connection?). The data table below has the same values.");
      } else { // Data and the library are both available
        charts.push(f.draw(canvas)); // Draw it and keep it
      } // End of the checks
    }); // End of the figures loop
  } // End of drawCharts

  // ---- Map ------------------------------------------------------------------------

  const markers = []; // Map markers, kept so they can be restyled

  function tooltipFor(stop) { // Tooltip content for one station
    const box = document.createElement("div"); // Tooltip container
    const value = document.createElement("strong"); // Bold negative count
    value.textContent = `${stop.negative} negative`; // For example "3 negative"
    // Then "of 5 items"; append() inserts text, never HTML
    box.append(value, ` of ${stop.total} item${stop.total === 1 ? "" : "s"}`,
      document.createElement("br"), stop.stop); // Then a line break and the station name
    return box; // The finished element
  } // End of tooltipFor

  function markerStyle(stop) { // Marker colours for one station
    // Outline in the background colour; red fill when negative, else grey
    return { color: token("--surface"), fillColor: token(stop.negative ? "--neg" : "--neu") };
  } // End of markerStyle

  function drawMap() { // Draw the station hotspot map
    const el = document.getElementById("map"); // The map container
    if (!window.L) { // Leaflet did not load from the CDN
      // Explain, and point to the stops table
      showNote(el, "The map could not load (no internet connection?). The stops table below has the same data.");
      return; // No map
    } // End of the check
    const map = L.map(el, { scrollWheelZoom: false }); // Page scrolling does not zoom the map
    // OpenStreetMap background tiles
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19, // Closest zoom level allowed
      // Credit that OpenStreetMap requires
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map); // Add the tiles to the map
    // Largest negative count (at least 1)
    const max = Math.max(1, ...data.stops.map((s) => s.negative));
    const filters = new URLSearchParams(window.location.search); // The page's current filters
    data.stops.forEach((stop) => { // One marker per station
      // Stations without feedback stay small and faint so hotspots stand out.
      // Area grows with the negative count; quiet stations stay small
      const radius = stop.negative ? 6 + 12 * Math.sqrt(stop.negative / max) : stop.total ? 5 : 4;
      const marker = L.circleMarker([stop.lat, stop.lon], { // A circle at the station
        // Size, outline width, opacity and colours
        radius, weight: 2, fillOpacity: stop.total ? 0.9 : 0.55, ...markerStyle(stop),
      }); // End of the marker options
      // Tooltip above the circle
      marker.bindTooltip(tooltipFor(stop), { direction: "top", offset: [0, -radius] });
      marker.on("click", () => { // Clicking a station
        const query = new URLSearchParams(filters); // Copy the current filters
        query.set("stop", stop.stop); // Add this station as a filter
        window.location.href = `/feedback?${query}`; // Open the feedback table for it
      }); // End of the click handler
      marker.addTo(map); // Show the marker
      markers.push({ marker, stop }); // Keep it for restyling
    }); // End of the station loop
    // Zoom to the stations that have feedback; show the whole network otherwise.
    const withFeedback = data.stops.filter((s) => s.total > 0); // Stations with any feedback
    // Frame those if there are at least two, else every station
    const focus = withFeedback.length >= 2 ? withFeedback : data.stops;
    if (focus.length) { // There are stations to show
      // Zoom to fit them, with a margin
      map.fitBounds(focus.map((s) => [s.lat, s.lon]), { padding: [30, 30] });
    } else { // No stations at all
      map.setView([45.4215, -75.6972], 12); // Center on downtown Ottawa
    } // End of the zoom choice
  } // End of drawMap

  drawCharts(); // Draw the charts
  drawMap(); // Draw the map

  // Dark mode uses its own colour steps, so redraw when the scheme changes.
  const scheme = window.matchMedia("(prefers-color-scheme: dark)"); // Matches while dark mode is on
  if (scheme.addEventListener) { // Older browsers lack this method
    scheme.addEventListener("change", () => { // Light or dark mode was switched
      if (window.Chart) drawCharts(); // Redraw the charts with the new colours
      // Recolour the markers
      markers.forEach(({ marker, stop }) => marker.setStyle(markerStyle(stop)));
    }); // End of the handler
  } // End of the check
})(); // Run the function immediately
