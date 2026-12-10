# Date-time semantics

digiKam stores capture dates as text without a reliable timezone. The library
therefore separates three ideas:

1. The **stored wall time** exactly as digiKam recorded it.
2. The **source column** that produced the value.
3. An optional **UTC instant**, which requires a stored offset or an explicit
   assumption.

The implementation lives in `src/piclab/digikam/metadata/dates.py` with parsing
helpers in `src/piclab/digikam/mapping.py`.

## Fallback chain

`DateTimeService.get_datetime_infos()` reads all candidate dates in one query
using a left outer join between `Images` and `ImageInformation`. It uses the
first non-null value in this order:

```mermaid
flowchart LR
    C[ImageInformation.creationDate] -->|present| Use[Use value]
    C -->|missing| D[ImageInformation.digitizationDate]
    D -->|present| Use
    D -->|missing| M[Images.modificationDate]
    M --> Use
```

The selected column is reported as `DateSource.CREATION`,
`DateSource.DIGITIZATION`, or `DateSource.MODIFICATION`.

Items without an `ImageInformation` row still fall back to the modification
date. Missing item ids produce `None`.

## DateTimeInfo

`DateTimeInfo` holds:

| Field | Meaning |
| --- | --- |
| `wall_time` | Parsed stored value, preserving an offset if one was stored. |
| `source` | Which date column supplied the value. |
| `category` | `ItemCategory` from the `Images` row. |
| `tzinfo` | `wall_time.tzinfo`, or `None`. |
| `is_aware` | True only when the value has a real UTC offset. |

The database is read as text and then parsed, rather than relying on SQLite’s
date conversion, so an offset such as `+05:30` is not silently dropped.

## Modes

`get_datetime()` and `get_datetimes()` accept a `TimeZoneMode` or its string
value:

| Mode | Behaviour |
| --- | --- |
| `ORIGINAL` | Return the stored wall time unchanged. |
| `UTC` | Convert to an aware UTC datetime. |

`ORIGINAL` is the default. It is the right choice for filtering by local date
or displaying the time digiKam shows.

## UTC resolution

```mermaid
flowchart TD
    A[get_datetime item] --> B{Item exists?}
    B -->|no| None1[Return None]
    B -->|yes| C[DateTimeInfo]
    C --> D{Mode}
    D -->|ORIGINAL| E{assume_tz given?}
    E -->|yes| Err1[ValueError]
    E -->|no| F[Return wall_time]
    D -->|UTC| G{Stored offset?}
    G -->|yes| H[Convert to UTC]
    G -->|no| I{assume_tz given?}
    I -->|no| J{strict?}
    J -->|yes| Err2[TimezoneUnavailableError]
    J -->|no| None2[Return None for that item]
    I -->|yes| K{Known zone?}
    K -->|no| Err3[TimezoneUnavailableError]
    K -->|yes| L[Attach zone then convert to UTC]
```

### Stored offset

If the stored value already has an offset, UTC conversion uses it directly.
In the observed digiKam database most values are naive, and
`ImageInformation.timeZone` is not a usable offset source.

### Assumed zone

`assume_tz` accepts an IANA zone name such as `Asia/Kolkata`, or any
`datetime.tzinfo` instance. The wall time is interpreted in that zone and then
converted to UTC.

- Unknown zone names raise `TimezoneUnavailableError`, even when `strict=False`.
- `assume_tz` with `ORIGINAL` mode raises `ValueError`.
- Passing an explicit `tzinfo` avoids global timezone lookups.

### Bulk behaviour

`get_datetimes()` processes unique ids and returns a dict keyed by id.

- `strict=True` (default): if any existing item is naive and no assumption is
  given, the call raises `TimezoneUnavailableError` and names the affected ids.
- `strict=False`: unresolved items map to `None`; resolved items and missing
  items are still returned.
- Missing items always map to `None`.

## Examples

```python
from piclab.digikam.metadata import TimeZoneMode

# Stored wall time, the default.
wall = db.metadata.get_datetime(42)

# Requires a stored offset or assume_tz.
utc = db.metadata.get_datetime(42, timezone=TimeZoneMode.UTC)
utc = db.metadata.get_datetime(
    42,
    timezone="utc",
    assume_tz="Asia/Kolkata",
)

# Bulk, tolerating naive items without an assumption.
values = db.metadata.get_datetimes([1, 2, 3], timezone="utc", strict=False)
```

## Related documents

- [Design](../design.md)
- [Tag semantics](tags.md)
- [Usage guide](../usage.md)
- [Test plan](../test-plan.md)
