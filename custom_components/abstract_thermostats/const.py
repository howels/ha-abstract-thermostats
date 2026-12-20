"""Constants for Abstract Thermostats."""

from __future__ import annotations

from typing import Final

from homeassistant.const import Platform

DOMAIN: Final = "abstract_thermostats"
PLATFORMS: Final = [
    Platform.TEXT,
    Platform.CLIMATE,
    Platform.SENSOR,
    Platform.NUMBER,
]

CONF_AUTOMATION_ENTITY_ID: Final = "automation_entity_id"
CONF_THERMOSTAT_DEVICE_ID: Final = "thermostat_device_id"
CONF_EXTRA_DIAL_DEVICE_IDS: Final = "extra_dial_device_ids"
CONF_ROOMS: Final = "rooms"
CONF_CENTRAL_CLIMATE: Final = "central_climate"
CONF_EXCLUDE_LABEL: Final = "exclude_label"
CONF_LIMIT_TRVS_TO_CENTRAL: Final = "limit_trvs_to_central"
CONF_RAISE_CENTRAL: Final = "raise_central"
CONF_RAISE_CENTRAL_MAX: Final = "raise_central_max"
CONF_AC_POLICY: Final = "ac_policy"
CONF_AC_ASSIST: Final = "ac_assist"
CONF_AC_ASSIST_GAP: Final = "ac_assist_gap"
CONF_RUNAWAY_GUARD: Final = "runaway_guard"
CONF_RUNAWAY_GUARD_TOLERANCE: Final = "runaway_guard_tolerance"
CONF_WEATHER_ENTITY: Final = "weather_entity"
CONF_OUTDOOR_TEMPERATURE: Final = "outdoor_temperature"
CONF_OUTDOOR_HUMIDITY: Final = "outdoor_humidity"
CONF_FEELS_LIKE: Final = "feels_like"
CONF_ELECTRICITY_RATE: Final = "electricity_rate"
CONF_GAS_RATE: Final = "gas_rate"
CONF_RATED_COP: Final = "rated_cop"
CONF_RATED_INDOOR_TEMPERATURE: Final = "rated_indoor_temperature"
CONF_RATED_OUTDOOR_TEMPERATURE: Final = "rated_outdoor_temperature"
CONF_COP_CAP: Final = "cop_cap"
CONF_FROST_FACTOR: Final = "frost_factor"
CONF_FROST_LOWER: Final = "frost_lower"
CONF_FROST_UPPER: Final = "frost_upper"
CONF_BOILER_EFFICIENCY: Final = "boiler_efficiency"
CONF_SWITCH_MARGIN: Final = "switch_margin"
SERVICE_POPULATE_ROOM_SELECTORS: Final = "populate_room_selectors"
SERVICE_SET_ROOM_SCHEDULES: Final = "set_room_schedules"
SERVICE_UPSERT_SCHEDULE: Final = "upsert_schedule"
SERVICE_REMOVE_SCHEDULE: Final = "remove_schedule"
SERVICE_SET_ACTIVE_SCHEDULE: Final = "set_active_schedule"

# Schedule HVAC modes stored in `.storage` (match climate entity modes).
SCHEDULE_MODE_OFF: Final = "off"
SCHEDULE_MODE_HEAT: Final = "heat"
SCHEDULE_MODE_COOL: Final = "cool"
SCHEDULE_MODE_HEAT_COOL: Final = "heat_cool"
SCHEDULE_MODES: Final = frozenset(
    {
        SCHEDULE_MODE_OFF,
        SCHEDULE_MODE_HEAT,
        SCHEDULE_MODE_COOL,
        SCHEDULE_MODE_HEAT_COOL,
    }
)

BLUEPRINT_PATH_SUFFIX: Final = "thermostat_rooms.yaml"
AUTOMATION_DOMAIN: Final = "automation"
EVENT_THERMOSTAT_ROOM_SET: Final = "esphome.thermostat_room_set"
EVENT_THERMOSTAT_ROOMS_REQUEST: Final = "esphome.thermostat_rooms_request"
EVENT_THERMOSTAT_ROOM_MODE: Final = "esphome.thermostat_room_mode"
EVENT_THERMOSTAT_ROOM_SCHEDULE: Final = "esphome.thermostat_room_schedule"

# Attribute keys rendered as entity links in Home Assistant more-info.
ATTR_AREA_ID: Final = "area_id"
ATTR_TEMPERATURE_SENSOR_ENTITY_IDS: Final = "temperature_sensor_entity_ids"
ATTR_RADIATOR_VALVE_ENTITY_IDS: Final = "radiator_valve_entity_ids"
ATTR_AIR_CONDITIONING_ENTITY_IDS: Final = "air_conditioning_entity_ids"
ATTR_CENTRAL_HEATING_ENTITY_ID: Final = "central_heating_entity_id"
ATTR_ROOM_TEMPERATURE_SOURCE: Final = "room_temperature_source"
ATTR_CONTROL_PATH: Final = "control_path"
ATTR_SETPOINT_ACTIONS: Final = "setpoint_actions"
ATTR_HEAT_MAX_OFFSET: Final = "heat_max_offset"
ATTR_COOL_MAX_OFFSET: Final = "cool_max_offset"
ATTR_AUTOMATION_ENTITY_ID: Final = "automation_entity_id"
ATTR_ENTITY_IDS: Final = "entity_ids"
ATTR_READINGS: Final = "readings"
ATTR_SETPOINTS: Final = "setpoints"
ATTR_HVAC_MODES_BY_ENTITY: Final = "hvac_modes"
ATTR_HVAC_ACTIONS_BY_ENTITY: Final = "hvac_actions"
ATTR_ROOM_ICON: Final = "room_icon"
ATTR_SCHEDULES: Final = "schedules"
ATTR_ACTIVE_SCHEDULE_ID: Final = "active_schedule_id"
ATTR_ACTIVE_SCHEDULE_NAME: Final = "active_schedule_name"
ATTR_SCHEDULE_HOLD_UNTIL: Final = "schedule_hold_until"
ATTR_SCHEDULE_STATUS: Final = "schedule_status"
ATTR_SCHEDULE_ISSUES: Final = "schedule_issues"

SCHEDULE_STATUS_OK: Final = "ok"
SCHEDULE_STATUS_EMPTY: Final = "empty"
SCHEDULE_STATUS_DEGRADED: Final = "degraded"
SCHEDULE_ISSUE_MAX_ATTR: Final = 5

# Material icons for blueprint room icon keys (match ESPHome thermostat glyphs).
ROOM_ICON_MDI: Final = {
    "": "mdi:alphabetical-variant",
    "bed": "mdi:bed",
    "sofa": "mdi:sofa",
    "stove": "mdi:stove",
    "silverware": "mdi:silverware-fork-knife",
    "desk": "mdi:desk",
    "shower": "mdi:shower",
    "table_chair": "mdi:table-chair",
    "home": "mdi:home",
    "stairs": "mdi:stairs",
    "washing": "mdi:washing-machine",
    "garage": "mdi:garage",
    "baby": "mdi:baby-carriage",
    "radiator": "mdi:radiator",
    "thermometer": "mdi:thermometer",
}

DEFAULT_HEAT_MAX_OFFSET: Final = 3.0
DEFAULT_COOL_MAX_OFFSET: Final = 3.0
DEFAULT_RAISE_CENTRAL_MAX: Final = 22.0
DEFAULT_AC_ASSIST_GAP: Final = 0.5
DEFAULT_RUNAWAY_TOLERANCE: Final = 0.5
DEFAULT_AC_POLICY: Final = "adjust_running"
DEFAULT_CENTRAL_CLIMATE: Final = "climate.central_heating"
DEFAULT_TARGET_TEMP: Final = 20.0
# Generic heat-pump anchor. A particular outdoor unit is entered on the device.
DEFAULT_RATED_COP: Final = 4.0
DEFAULT_RATED_INDOOR_C: Final = 20.0
DEFAULT_RATED_OUTDOOR_C: Final = 7.0
DEFAULT_COP_CAP: Final = 5.5
DEFAULT_FROST_FACTOR: Final = 0.85
DEFAULT_FROST_LOWER_C: Final = -7.0
DEFAULT_FROST_UPPER_C: Final = 7.0
DEFAULT_BOILER_EFFICIENCY: Final = 0.90
DEFAULT_SWITCH_MARGIN: Final = 10.0

HEAT_ROUTE_HELP: Final = {
    "route": (
        "Which source is heating the house. Electric means the heat pumps are "
        "on and the boiler is off. Gas means the boiler is on. Idle means every "
        "room is already close to its target."
    ),
    "gas_heat_price": (
        "What you pay for one kilowatt-hour of warmth from the boiler. The gas "
        "price is divided by the boiler efficiency, because not all of the gas "
        "becomes heat in the rooms."
    ),
    "electric_heat_price": (
        "What you pay for one kilowatt-hour of warmth from the heat pump. The "
        "electricity price is divided by the coefficient. The lower of the two "
        "prices is the cheaper warmth."
    ),
    "coefficient_of_performance": (
        "How much warmth the heat pump gives for one unit of electricity. "
        "4 means four kilowatt-hours of heat from one kilowatt-hour of "
        "electricity. The number uses the target of the room that is hardest "
        "to heat cheaply, not the temperature that room has already reached."
    ),
    "break_even_coefficient": (
        "The coefficient the heat pump must pass before its warmth is cheaper "
        "than the boiler. The switch margin can still keep the house on the "
        "source it is already using."
    ),
    "heat_source": (
        "Electric means this room's heat pump is heating it and its radiator "
        "valve is off. Gas means the radiator is following the boiler. Idle "
        "means the room is within 0.5°C of its target, so neither source is "
        "heating it."
    ),
    "rated_cop": (
        "The coefficient printed for your outdoor unit at one pair of "
        "temperatures. Copy it from the outdoor unit's heating data. The "
        "indoor units do not have this number. Leave 4.0 only until you "
        "enter yours."
    ),
    "rated_indoor_temperature": (
        "The indoor temperature written next to that coefficient. It is often 20°C."
    ),
    "rated_outdoor_temperature": (
        "The outdoor temperature written next to that coefficient. It is often "
        "7°C, and it must be lower than the rated indoor temperature."
    ),
    "cop_cap": (
        "The highest coefficient the calculation may use. On a mild day the "
        "sums can claim more efficiency than the fans and the compressor can "
        "deliver. Set it at or above the rated coefficient."
    ),
    "frost_factor": (
        "How much the coefficient falls where the outdoor coil ices most. "
        "0.85 keeps 85% of the frost-free figure. 1.00 turns the frost "
        "adjustment off."
    ),
    "frost_lower": (
        "The colder edge of the outdoor temperatures where icing is taken into "
        "account. Below this the air is usually dry, so the coefficient is "
        "not reduced."
    ),
    "frost_upper": (
        "The warmer edge of that band. Above this the coil does not ice. The "
        "reduction is strongest halfway between the two edges. Keep this at or "
        "below the rated outdoor temperature, so the rated coefficient stays "
        "the number you entered."
    ),
    "boiler_efficiency": (
        "The share of the gas you buy that becomes heat in the rooms. 0.90 "
        "means 90%. A lower number makes boiler warmth more expensive."
    ),
    "switch_margin": (
        "How much cheaper the other source must become before the house "
        "changes over. A small gap leaves the current source running, so the "
        "boiler and the heat pumps do not swap every few minutes."
    ),
}

MIN_TEMP: Final = 4.0
MAX_TEMP: Final = 35.0
TEMP_STEP: Final = 0.5

TRV_DEFAULT_MIN: Final = 4.0
TRV_DEFAULT_MAX: Final = 35.0
AC_DEFAULT_MIN: Final = 16.0
AC_DEFAULT_MAX: Final = 30.0
SENSOR_EXCLUDE_RE: Final = (
    r"device|outdoor|battery|cpu|mcu|raspberry|extruder|aggregate"
)

UPDATE_INTERVAL_SECONDS: Final = 60

# Temperature source identifiers (machine values).
SOURCE_ROOM_SENSORS: Final = "room_sensors"
SOURCE_AIR_CONDITIONING: Final = "air_conditioning"
SOURCE_RADIATOR_VALVES: Final = "radiator_valves"
SOURCE_NONE: Final = "none"

SOURCE_LABELS: Final = {
    SOURCE_ROOM_SENSORS: "Room temperature sensors",
    SOURCE_AIR_CONDITIONING: "Air conditioning sensors",
    SOURCE_RADIATOR_VALVES: "Radiator valve sensors",
    SOURCE_NONE: "No temperature source",
}

# Control path identifiers (machine values).
PATH_OFF: Final = "off"
PATH_HEAT: Final = "heat"
PATH_COOL: Final = "cool"
PATH_IDLE: Final = "idle"

PATH_LABELS: Final = {
    PATH_OFF: "Off",
    PATH_HEAT: "Heat",
    PATH_COOL: "Cool",
    PATH_IDLE: "Idle at target",
}

# Actuator roles in setpoint traces.
ROLE_RADIATOR_VALVE: Final = "radiator_valve"
ROLE_AIR_CONDITIONING: Final = "air_conditioning"
ROLE_CENTRAL_HEATING: Final = "central_heating"
ROLE_ROOM: Final = "room"

ACTION_SET_HVAC_MODE: Final = "set_hvac_mode"
ACTION_SET_TEMPERATURE: Final = "set_temperature"
ACTION_IDLE: Final = "idle"

AC_POLICY_ADJUST_RUNNING: Final = "adjust_running"
AC_POLICY_IGNORE: Final = "ignore"
