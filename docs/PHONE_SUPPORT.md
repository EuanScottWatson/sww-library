# iPhone and Safari

The same app and accounts work on phones and desktop. Open the existing private
app address on port **3002** in Safari. Away from home, connect the phone to the
same Tailscale network and use the server's Tailscale IP or MagicDNS name.

## Home-screen shortcut

In Safari, open the library, choose **Share → Add to Home Screen**, enable
**Open as Web App** if offered, then choose **Add**. The app supplies its name,
book icon and standalone display metadata. The signed-in session may need to be
established again in the home-screen app. See
[Apple's instructions](https://support.apple.com/en-lamr/guide/iphone/iphea86e5236/ios).

The current host has no Tailscale Serve configuration. Direct HTTP access still
works for the app. A trusted HTTPS address is required for secure-context browser
features such as service workers; this release adds no service worker, offline
updates or cached private pages. No VPN exposure or HTTPS configuration was
changed. Existing HTTPS setup instructions remain in the README.

## Phone behaviour

- Below 900px, Menu expands to navigation including Add book and Sign out.
  Colour mode remains beside the brand. The native menu works without JavaScript.
- Below 650px, inputs use 16px text to avoid Safari's automatic focus zoom,
  controls have taller touch areas, panels/forms align to the available width,
  and safe-area padding protects content around the notch/home indicator.
- Reading updates retain the existing saved values, status defaults and finish
  action. Ratings remain five stars with half-star choices.
- Tap a cumulative-chart month to keep its comparison table below the chart.
  Tapping outside the chart closes it. Keyboard focus works as before.
- Tap or focus a timeline bar to show its dates and inclusive days below the
  timeline. Scroll inside the timeline and history table to reach their columns.
- Portrait covers use two columns; metadata comparisons have their own scroll
  area. Pinch zoom stays enabled. Reduced-motion preferences are respected.

## Implementation

`static/mobile.css` owns the phone overrides and loads after page styles through
`base.html`. Statistics now puts its stylesheet into the base `styles` block.
Home-screen assets live in `static/app.webmanifest` and `static/icons/`.
`charts.js` handles tap month comparisons; `reading-timeline.js` handles accessible
bar details. Theme switching updates Safari's theme-colour metadata.

Django system and JavaScript syntax checks were run for this change. No screenshots
were taken. Actual iOS Safari appearance and standalone login behaviour still
need the user's device feedback; desktop browser emulation cannot confirm them.
