# Heat route

The Heat route device compares the cost of warmth from the boiler with the cost of warmth from the heat pump, then records which source the house used. One device is created for each thermostat config entry. It sits beside the hub. It has no area, because it decides for the whole heating circuit.

The integration creates the device, a Heat source sensor on each room, and the chart card. The rated coefficient on a new device is 4.0. That is a placeholder. Enter the heating coefficient printed for your outdoor unit at 20°C indoors and 7°C outdoors. An indoor unit does not have this number.

The boiler card is unchanged. It still plots boiler demand. The heat-route chart is a different card.

## How the choice is made

A room within 0.5°C of its target needs nothing. A room that needs heat and has no indoor unit can only use the boiler. If any room that needs heat has no indoor unit, the boiler runs for every room that needs heat, because one boiler heats the whole circuit. The heat pumps stay off while it does.

Each heating decision reads the options stored on the entry. AC assist, the assist gap, the air-conditioning policy, and the Heat route numbers are the values in force for that decision. Reloading the integration is enough for a saved change to be used. A stopped indoor unit is started only when AC assist is on. A unit the occupant has switched off stays off, and that room is heated by the boiler. A unit already heating may stay on the electric route while assist is off.

Otherwise the house compares two prices, both for one kilowatt-hour of warmth:

- Boiler warmth costs the gas rate divided by the boiler efficiency.
- Heat-pump warmth costs the electricity rate divided by the coefficient of performance.

The coefficient is worked out at each room's target temperature, which is the temperature the indoor unit runs up to. It starts from the rated coefficient you enter, scales that figure for the outdoor temperature and the target, reduces it inside the frost band, and never exceeds the cap. The house uses the room that comes out dearest. That room's price is the electric heat price on the device.

The house changes source only when the other source is cheaper by at least the switch margin. A missing electricity rate, gas rate, or outdoor temperature keeps the house on the boiler.

## Sensors

These are the entities on the device page. The state column is a worked example at an outdoor temperature of 7.5°C, with rooms that need heat targeted at 20.5°C, electricity at 28.09 p/kWh, and gas at 8.58 p/kWh. A room with no indoor unit is not asking for heat in this example, so the route is electric.

| Entity | State | What it tells you |
|---|---|---|
| Route | electric | Which source is heating the house. Electric means the heat pumps are on and the boiler is off. Gas means the boiler is on. Idle means every room is already close to its target. |
| Gas heat price | 0.0954 GBP/kWh | What you pay for one kilowatt-hour of warmth from the boiler. The gas price is divided by the boiler efficiency, because not all of the gas becomes heat in the rooms. |
| Electric heat price | 0.0701 GBP/kWh | What you pay for one kilowatt-hour of warmth from the heat pump. The electricity price is divided by the coefficient below. Compare it with the gas heat price. The lower number is the cheaper warmth. |
| Coefficient of performance | 4.0 | How much warmth the heat pump gives for one unit of electricity. 4 means four kilowatt-hours of heat from one kilowatt-hour of electricity. The number is for the room that is hardest to heat cheaply, at that room's target, not at the temperature it has already reached. |
| Break-even coefficient | 2.95 | The coefficient the heat pump must pass before its warmth is cheaper than the boiler. Above this number, electricity wins on price. The switch margin can still keep the house on the source it is already using. |

Opening Route shows why the state was chosen:

| Attribute | What it tells you |
|---|---|
| Reason | Price means the cheaper source was chosen. Held means the other source was only a little cheaper, so the house stayed put. Missing input means a price or the outdoor temperature could not be read, so the house used the boiler. No indoor unit means a room that needed heat has no heat pump, so the house used the boiler. Idle means no room needed heat. |
| Held | Yes when the switch margin kept the current source. |
| Cheaper | The source that won on price, before the margin was applied. |
| Forced by | The room that put the whole house on the boiler, usually because that room has a radiator and no indoor unit. Blank when the house is on electric or idle. |

## Configuration

These numbers are on the same device, in the configuration section. They are the figures that change from one outdoor unit or one boiler to another. The defaults are a stand-in, not a measurement of a particular indoor unit.

| Number | Default | What you set |
|---|---|---|
| Rated coefficient of performance | 4.0 | The coefficient printed for your outdoor unit at one pair of temperatures. Copy it from the outdoor unit's heating data. The indoor units do not have this number. Leave 4.0 only until you enter yours. Range 1.5 to 6.0, step 0.1. |
| Rated indoor temperature | 20°C | The indoor temperature written next to that coefficient. It is often 20°C. Range 15 to 30, step 0.5. |
| Rated outdoor temperature | 7°C | The outdoor temperature written next to that coefficient. It is often 7°C. It must be lower than the rated indoor temperature. Range −15 to 15, step 0.5. |
| Coefficient of performance cap | 5.5 | The highest coefficient the calculation may use. On a mild day the sums can claim more efficiency than the fans and the compressor can deliver. This stops that. Set it at or above the rated coefficient. Range 2.0 to 8.0, step 0.1. |
| Frost factor | 0.85 | How much the coefficient falls in the middle of the frost band, where the outdoor coil ices most. 0.85 keeps 85% of the frost-free figure. 1.00 turns the frost adjustment off. Range 0.70 to 1.00, step 0.01. |
| Frost band lower | −7°C | The colder edge of the outdoor temperatures where icing is taken into account. Below this the air is usually dry, so the coefficient is not reduced. Range −20 to 0, step 0.5. |
| Frost band upper | 7°C | The warmer edge of that band. Above this the coil does not ice, so the coefficient is not reduced. The reduction is strongest halfway between the two edges. Keep this edge at or below the rated outdoor temperature, so the rated coefficient stays the number you entered. Range 0 to 15, step 0.5. |
| Boiler efficiency | 0.90 | The share of the gas you buy that becomes heat in the rooms. 0.90 means 90%. Set a lower number for a boiler that runs hot or is in poor condition. A lower number makes boiler warmth more expensive. Range 0.70 to 0.98, step 0.01. |
| Switch margin | 10% | How much cheaper the other source must become before the house changes over. At 10%, a small gap leaves the current source running, so the boiler and the heat pumps do not swap every few minutes. Range 0 to 25, step 1. |

Three choices stay on the integration options, next to the outdoor temperature selector that is already there. They pick sensors, so they are not numbers on the device.

| Option | What you select |
|---|---|
| Electricity rate | The sensor for the electricity price you are paying now, in pounds per kilowatt-hour. Choose the supplier's current rate. Do not choose a standing charge or a running total of money spent. |
| Gas rate | The sensor for the gas price you are paying now, in pounds per kilowatt-hour. Do not choose a cubic-metre reading. |
| Outdoor temperature | A sensor in the outside air. The heat pump figure uses this reading and each room's target. |

## Heat source on each room

Each room device gains one sensor, Heat source. It is recorded, so the chart can show it later.

| State | What it tells you |
|---|---|
| Electric | This room's heat pump is heating it, and its radiator valve is off. |
| Gas | This room's radiator is following the boiler. |
| Idle | This room is within 0.5°C of its target, so neither source is heating it. |

A room with no indoor unit is never electric. When that room needs heat, it shows gas, and Route on the Heat route device shows gas as well.

## Chart card

The card is a separate Lovelace card, Abstract Thermostats Heat Route Card. Add it by picking the Route sensor. The card then follows that device and the Heat source sensor on each room. The range buttons are 24 hours, 7 days, and 31 days. Seven days is the default.

```yaml
type: custom:abstract-thermostats-heat-route-card
entity:  # Route sensor on the Heat route device
```

| Chart | What it shows |
|---|---|
| Source chosen for each room | One row for the house and one row for each room. Gas or electric is the source the route chose while the room needed heat. Idle means the room was within 0.5°C of its target. The bar is that decision. It does not show whether the boiler or the split was running. |
| Delivered heat price | The cost of one kilowatt-hour of warmth from the boiler and from the heat pump over the range you picked, in pence. The lower line is the cheaper warmth. |
| Coefficient of performance | The coefficient used for the dearest room, and the break-even coefficient it had to pass. |

The card does not plot standing charges, meter spending totals, or the shaded boiler time from the boiler card.

## Worked prices

Gas warmth in the example is 9.54 p/kWh, because 8.58 pence divided by 0.90 is 9.54. The break-even coefficient is 2.95. The rows use the default rated point, cap, and frost band. The second temperature is the room target. "Cheaper" is the price comparison before the switch margin.

| Outdoor °C | Target °C | Coefficient | Electric warmth p/kWh | Cheaper |
|---|---|---|---|---|
| 12 | 20 | 5.5 | 5.1 | Electric |
| 7 | 20 | 4.0 | 7.0 | Electric |
| 7 | 17 | 5.1 | 5.5 | Electric |
| 3.4 | 20 | 2.9 | 9.7 | Gas |
| 3.4 | 17 | 3.5 | 8.0 | Electric |
| 0 | 20 | 2.2 | 12.7 | Gas |

At 3.4°C and a 20°C target the two prices differ by about 2%. That is inside a 10% switch margin, so a house already on either source stays there. The same outdoor temperature with a 17°C target is 8.0 p/kWh, and that gap does clear the margin, and only when 17°C is the target the room is set to.
