# Staging Note Universal Importer Configuration

- `staging_notetype_name`: Name of the Anki Note Type used as your staging queue (e.g. `"Staging Queue"`).
- `payload_field_name`: Name of the field on the staging note where you paste Anki text-import payloads (e.g. `"Payload"`).
- `log_field_name`: Name of the field on the staging note where the add-on writes timestamped import logs (e.g. `"StatusLog"`).
- `auto_run_after_sync`: If `true`, automatically processes staging notes whenever Anki Desktop finishes syncing.
- `show_popup_on_sync`: If `true`, shows a summary popup dialog when cards are imported or errors occur during auto-sync.
- `default_html`: Default value for `#html` if not specified in the payload headers (`true` or `false`).
