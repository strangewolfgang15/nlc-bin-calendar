# North Lanarkshire bin calendar

An automatically refreshed, unofficial subscription calendar based on the council's property-specific twelve-month collection calendar.

- [Open calendar and subscribe](https://strangewolfgang15.github.io/nlc-bin-calendar/)
- Calendar feed: `https://strangewolfgang15.github.io/nlc-bin-calendar/calendar.ics`

All collections are separate all-day events. The four bin types have emojis and descriptions. The feed includes a suggested previous-evening reminder, subject to the calendar app's subscription alert settings.

The GitHub Actions workflow refreshes daily at 05:23 UTC and can be run manually. It reads the council lookup URL from the encrypted Actions repository secret `NLC_COLLECTION_URL`. It never publishes the URL or property identifiers, and failed runs preserve the previous published calendar.

The generator uses the council's dated notices to adjust holiday dates when their known format is available. It also includes the confirmed 14 December 2026–10 January 2027 brown-bin suspension. Check the council's [official collection information](https://www.northlanarkshire.gov.uk/bin-collection-dates) if service disruptions are announced separately or the feed stops updating.

To test locally: `python -m unittest -v test_generate.py`. To build: configure the property-specific URL in the environment variable described above, then run `python generate.py`. Generated files are written to `public/`.

Only the bin types and collection dates are public.
