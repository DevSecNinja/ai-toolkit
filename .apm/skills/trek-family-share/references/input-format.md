# Input format (`trek-family-share/input-v1`)

The agent writes this file from what Trek returns. The helper reads **only** the
fields below and ignores everything else, so extra fields copied from Trek
(confirmation codes, prices, notes, addresses) never reach the output. Still,
leave them out: the less private data is in the session folder, the better.

```json
{
  "schema": "trek-family-share/input-v1",
  "trip": {
    "title": "Spring in Portugal",
    "start_date": "2027-04-10",
    "end_date": "2027-04-14"
  },
  "days": [
    {
      "date": "2027-04-10",
      "title": "Arrival in Lisbon",
      "stay": { "city": "Lisbon", "country": "Portugal", "lat": 38.72, "lng": -9.14, "name": "Hotel name" },
      "transports": [
        {
          "type": "flight",
          "from": { "city": "Amsterdam", "code": "AMS", "lat": 52.31, "lng": 4.77 },
          "to": { "city": "Lisbon", "code": "LIS", "lat": 38.77, "lng": -9.13 },
          "depart_time": "07:05",
          "arrive_time": "09:20",
          "arrive_date": null,
          "depart_utc": "2027-04-10T05:05:00Z",
          "arrive_utc": "2027-04-10T08:20:00Z",
          "carrier": "Airline name",
          "number": "XX 1234"
        }
      ],
      "places": [
        { "name": "Praça do Comércio", "category": "Sight", "lat": 38.71, "lng": -9.14 }
      ]
    }
  ]
}
```

## Fields

### `trip` (required)

| Field                    | Use                                                                            |
| ------------------------ | ------------------------------------------------------------------------------ |
| `title`                  | Shown as the page title unless `--title` replaces it. Use the Trek trip title. |
| `start_date`, `end_date` | `YYYY-MM-DD`. Every day must fall inside this range.                           |

The trip description is not read: it often holds notes the owner wrote for
themselves. Pass a family-friendly line with `--subtitle` instead.

### `days[]` (required)

Each day needs a `date`, and no date may appear twice. Days without anything
planned can be left out. The page lists days in date order.

| Field          | Use                                                                      |
| -------------- | ------------------------------------------------------------------------ |
| `title`        | The Trek day title, or `null`.                                           |
| `stay`         | Where the owner sleeps **that night**. Leave it out on the last day.     |
| `transports[]` | Flights, trains, ferries, rental pick-ups and so on that start this day. |
| `places[]`     | The day's planned places, in plan order.                                 |

### `stay`

| Field             | Use                                                                                            |
| ----------------- | ---------------------------------------------------------------------------------------------- |
| `city`, `country` | Shown as "Staying in Lisbon, Portugal".                                                        |
| `lat`, `lng`      | Rounded to one decimal (about 10 km) for the map.                                              |
| `name`            | **Not shown.** Used only to drop a place with the same name (the hotel) from the day's places. |

Take the city from the stay's address or `reverse_geocode`. Never use the street
address itself.

### `transports[]`

| Field                        | Use                                                                                                                       |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| `type`                       | `flight`, `train`, `transit`, `bus`, `car`, `taxi`, `bicycle`, `cruise`, `ferry`, `cable_car` or `transport_other`.       |
| `from`, `to`                 | `city`, plus an optional three-letter `code` (IATA, uppercase), and `lat`/`lng` for the map.                              |
| `depart_time`, `arrive_time` | Local `HH:MM` at each end.                                                                                                |
| `arrive_date`                | `YYYY-MM-DD` when the arrival is on a later day, otherwise `null`.                                                        |
| `depart_utc`, `arrive_utc`   | ISO 8601 with a time zone (for example `Z`). Only used for the calendar file; a transport without both is left out of it. |
| `carrier`                    | Airline or operator name. Dropped with `--no-carrier`.                                                                    |
| `number`                     | Flight number. Used only for flights and only with `--include-flight-numbers`.                                            |

### `places[]`

| Field        | Use                                                                                                                  |
| ------------ | -------------------------------------------------------------------------------------------------------------------- |
| `name`       | Shown in the day's list. Places named like the stay, `home` or `thuis`, or given with `--exclude-place` are dropped. |
| `category`   | Shown next to the name. Places whose category looks like lodging (hotel, apartment, Airbnb, …) are dropped.          |
| `lat`, `lng` | Rounded to one decimal for the map.                                                                                  |

Addresses, notes, phone numbers, websites, prices, ratings and times of places
are never read.

## Mapping from Trek

| Input                            | Trek source                                                                                                                                            |
| -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `trip`                           | `get_trip_summary` (title, dates)                                                                                                                      |
| `days[].date`, `title`, `places` | `get_trip_summary` days and their assignments (place name, category, position)                                                                         |
| `days[].stay`                    | `list_accommodations`: the place's position, with the city taken from its address. Set it on every night between check-in and check-out.               |
| `days[].transports`              | `list_reservations` with `kinds: ["transport"]`: type, endpoints, departure and arrival times. Look up airport positions with `get_airport` if needed. |

Field names in Trek responses can change between versions. Map by meaning, and
check the result against this page rather than copying whole objects.
