# NSE trading calendar files

One file per year: `nse_<YYYY>.yaml`. **Copy dates only from NSE's official circular** "Trading holidays for the
calendar year <YYYY>" (nseindia.com → Resources → Exchange Communication → Circulars, or the
"Market Timings & Holidays" page). Never from blogs or broker sites.

- Weekends are closed automatically; list only weekday holidays (weekend-holiday rows may be listed too, they are harmless).
- Muhurat / special sessions go under `special_sessions` with the timings from NSE's separate circular.
- `source_url` must be the circular you copied from; `verified_on` the date you checked it.
- After editing: `docker compose restart worker api marketdata` (this folder is mounted read-only into the containers;
  the worker syncs the files into the `trading_calendar` table at start-up).

Until the current year's file exists, the Data Health screen shows the calendar as DOWN and market-hour jobs stay blocked.

See `nse_TEMPLATE.yaml.example` for the format.
