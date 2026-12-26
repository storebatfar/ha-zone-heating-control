# Zone Heating Control

A Home Assistant integration that heats a house room by room. Each room (a zone) has
its own target temperature, one or more temperature sensors and one or more relays that
open and close the valves or switch the heater. It was built for water-based floor
heating with thermal valve actuators on Shelly relays, but it also works with
radiators and with electric heaters.

It does not talk to your heat source. It only decides when each zone's valve is open.

## What it does

- **Time-proportional control.** Every zone works in a fixed cycle, for example 30
  minutes. A controller decides what share of the cycle the valve is open, for example
  40 %, and the relay is on for that part of the cycle. This suits slow heating such as
  a concrete floor, where on/off control overshoots.
- **Any number of zones.** Add, edit and remove zones in the UI. Each zone can have
  several sensors (it uses the average) and several relays.
- **Night setback** from a Schedule helper, with pre-heat so the room is back at its
  target when the schedule ends.
- **Vacation mode** for the whole house, with an optional return date and pre-heat
  before it.
- **Heating season switch.** Turn it off in summer and nothing heats.
- **Optional circulation pump** that starts after a loop opens and runs on after the
  last one closes.
- **Safety on Shelly Gen2+ relays.** Pulses end themselves on the device, and a small
  watchdog script keeps the house partly warm if Home Assistant stops responding.
- **Dead valve detection** where a relay has a power sensor.
- **Watch-only mode** that calculates everything but switches nothing. Good for
  checking the behaviour before you hand over a real house.
- English and Danish UI.

## Requirements

- Home Assistant 2026.2 or newer.
- One or more `switch` entities that open and close your valves or switch your heaters.
  Any switch works. Shelly Gen2 or newer relays (Plus, Pro, Gen3, Gen4) get the safety
  extras described below.
- One temperature sensor per zone.
- Optional: a `schedule` helper for night setback, and a switch for a circulation pump.

## Install with HACS

1. In HACS, open the three-dot menu and choose **Custom repositories**.
2. Add `https://github.com/storebatfar/ha-zone-heating-control` with type
   **Integration**.
3. Find **Zone Heating Control** in HACS and download it.
4. Restart Home Assistant.
5. Go to **Settings > Devices & services > Add integration** and pick
   **Zone Heating Control**.

## Setup

Setup has three steps for the system, then you add zones.

### 1. The system

- **Name.** For example "Floor heating". You can run more than one system.
- **Valve type.** See [Normally closed or normally open](#normally-closed-or-normally-open).
- **I have a circulation pump.** Turn this on to get the pump step.

### 2. The pump (only if you turned it on)

- **Pump switch.** The switch that turns the pump on and off.
- **Start delay.** Default 3 minutes. The pump waits this long after the first loop
  opens, so the valve has time to open and the pump does not run against a closed
  system.
- **Run-on.** Default 5 minutes. The pump keeps running this long after the last loop
  closes.

Electric zones never start the pump. Only water-based zones count.

### 3. Safety

- **Use Shelly watchdog.** On by default. See [The watchdog](#the-watchdog). It only does
  something on Shelly Gen2 or newer.
- **Fallback heating.** Default 30 %. The share of each cycle a zone heats when it is
  running on a fallback (the watchdog, or all of a zone's sensors gone).
- **Heartbeat timeout.** Default 15 minutes. How long a Shelly waits without hearing from
  Home Assistant before the watchdog takes over.
- **Frost protection.** Empty by default (no frost protection). Suggested: 5 °C. If set,
  every zone is heated back up when it drops below this temperature, even outside the
  heating season and even for zones that are switched off.

You can change all of these later from the integration's **Configure** button.

### Adding zones

Open the integration and choose **Add zone**. A zone has:

- **Name.**
- **Heating type.** Fills in the advanced values. See [Heating types](#heating-types).
- **Temperature sensors.** One or more. The zone uses their average and skips sensors
  that are unavailable.
- **Relays.** One or more switches. A relay can belong to only one zone, and it cannot
  be the pump.
- **Lowest and highest target.** Defaults 5 and 30 °C.
- **Night setback schedule** and **setback degrees.** Optional. Default drop 2 °C.
- **Advanced.** Cycle length, shortest pulse, pre-heat time and the two control gains.
  Leave them empty to use the heating type's values.

Power sensors are found on their own. For a Shelly relay it uses the matching
`-power` sensor of that output. For any other relay it uses the single power sensor on
the relay's device, if there is exactly one. There is nothing to configure.

A fresh install starts in [watch-only mode](#watch-only-mode). Nothing is switched until
you turn watch-only off.

## Heating types

The heating type sets starting values. They are a good place to begin, not tuned values
for your house. Watch how the zone behaves for a few days and adjust.

| Type | Cycle | Shortest pulse | Pre-heat | kp | ki | Water-based |
|---|---|---|---|---|---|---|
| Floor heating in concrete | 30 min | 5 min | 150 min | 40 | 4 | yes |
| Floor heating, light build-up (wood or battens) | 20 min | 4 min | 60 min | 50 | 8 | yes |
| Radiators | 15 min | 3 min | 20 min | 60 | 15 | yes |
| Electric heating (relay switches the heater directly) | 15 min | 1 min | 60 min | 50 | 8 | no |

- **Cycle.** One period. The valve is open for part of it and closed for the rest.
- **Shortest pulse.** Shares that would give a shorter pulse become 0 %. Shares that
  would leave a gap shorter than this become 100 %. Thermal actuators need a few minutes
  to move, so very short pulses do nothing useful. It must be less than half the cycle.
- **Pre-heat.** How long before a setback or vacation ends the zone starts heating back
  up. A concrete slab reacts over hours, so it starts early.
- **kp (reaction).** Percent of heating per degree the room is too cold. With kp 40, a
  room 1 °C too cold gets 40 % of the cycle from this part alone.
- **ki (patience).** Percent of heating added per degree and per hour while the room
  stays too cold. This part builds up slowly and finds the steady share the room needs
  to hold its temperature. It is kept between 0 and 100 % and stops growing while the
  share is at its limit.

If a room swings above and below its target, lower kp. If it settles below the target
and stays there, raise ki a little. Concrete floors need low values and patience.

## Normally closed or normally open

Look at the small actuator heads on your manifold.

- **Normally closed (NC).** The valve is closed with no power and opens when the relay is
  on. This is the most common type. If the power fails the valve closes.
- **Normally open (NO).** The valve is open with no power and closes when the relay is
  on. If the power fails the valve opens.

The setting is for the whole system and applies to water-based zones. Electric zones
always mean relay on = heating.

## The watchdog

If Home Assistant is down, a loop could stay closed for as long as the outage lasts. On a
Shelly Gen2 or newer, the integration installs a small script on the Shelly that keeps
the house warm in that case.

How it works:

- Home Assistant sends the script a heartbeat every minute.
- If no heartbeat arrives within the heartbeat timeout (default 15 minutes), the script
  opens its zones' loops partly, at the fallback share (default 30 %) of each zone's
  cycle, until the heartbeat comes back. Then HA takes over again.
- Every open pulse sent to a Shelly ends on the device by itself, even if Home Assistant
  dies in the middle of it. So a loop never stays open because HA vanished. It closes
  within one cycle and, after the timeout, the watchdog reopens it at the fallback share.
  The exception: if the Shelly's RPC call fails, the integration falls back to the plain
  switch service, and then Home Assistant closes the pulse itself. A 100 % pulse sent
  that way has no timer on the device at all.
- The script stands down and opens nothing when the heating season is off, when watch-only
  is on, and for zones that are switched off.
- The script is set to start when the Shelly boots, so it also works after a power cut
  when HA does not come back.
- If a heartbeat is not answered (the script was deleted, crashed or the Shelly was
  reset), the integration installs the script again on the next pass. If the Shelly
  stays silent for longer than the heartbeat timeout, a repair tells you. It clears
  itself once the Shelly answers again.
- If a Shelly gets a new IP address, the integration picks it up from the Shelly
  integration after the first failed call. There is nothing to reconfigure.

Good to know:

- **It stays when the integration is disabled or crashes.** That is on purpose: that is
  exactly what the watchdog is for. After the timeout it keeps the house warm.
- **It is removed when you delete the integration.** The scripts are deleted from every
  Shelly the integration used. They are also removed from a Shelly that no longer drives
  any zone, and when you turn the watchdog setting off. If a script can't be deleted
  right away, the integration keeps sending it heartbeats, so it never takes over, and
  tries to delete it again every minute. If the integration itself is deleted while a
  script could not be removed, a repair names the Shelly so you can delete the
  `zhc_watchdog` script by hand.
- **It never touches your other scripts.** It only manages its own script, named
  `zhc_watchdog`, and its own settings entry.
- **It uses one script slot per Shelly.** If a device has no free slot, a repair tells you
  and that Shelly runs without a watchdog.
- **It covers only the loops on its own Shelly.** It never switches the pump. A pump on
  another device, or any pump that Home Assistant drives, is not started by the
  watchdog. If you need the heating to work while HA is down, the pump has to run
  without HA.
- **Shelly Gen2 or newer only.** One setting covers the whole system. Relays that are
  not Shelly Gen2+ have no watchdog and no self-ending pulses.

## Watch-only mode

Watch-only is **on after a fresh install**. In this mode the integration calculates each
zone's share and the pump state and shows them in the entities, but it sends no commands
to relays or pump and no heartbeats, and the Shelly watchdogs stand down.

- When you turn watch-only **on**, all loops are closed and the pump is turned off once,
  and then nothing more is sent.
- When you turn it **off**, control starts at once. The loops count as closed at that
  moment, so the pump waits its full start delay, and a zone that is near the end of
  its pulse for this cycle stays closed until the next one instead of opening for less
  than its shortest pulse.
- Dead valve detection is paused while watch-only is on, because the integration is not
  the one switching the relays.

Use it to check the numbers against your old controller before you switch over.

## Night setback

Create a **Schedule** helper (Settings > Devices & services > Helpers) that is on during
the hours you want the room cooler, for example 22:00 to 06:00. Pick it in the zone and
set how many degrees to drop (1 to 3 °C works well, especially for floors).

While the schedule is on, the zone is held at its target minus the setback. When the
schedule's next end is closer than the zone's pre-heat time, the zone goes back to its
target so it is warm when the schedule ends. The control is not reset when the target
moves, so the room keeps what it has learned about how much heat it needs.

## Vacation

Turn on the **Vacation** switch to hold every zone at the **Vacation temperature**
(default 12 °C, adjustable from 5 to 25 °C). Zones that are switched off stay off. If
frost protection is set, vacation never goes below it.

- **Vacation ends** is an optional date and time. When it is set, vacation ends by
  itself at that time and the zones are warmed up before it, using each zone's own
  pre-heat time.
- With no return date, vacation runs until you turn it off.
- Turning vacation off clears the return date, so the next vacation starts without one
  until you set a new date.

## Heating season

The **Heating season** switch is the summer switch. When it is off, no zone heats and the
watchdogs stand down, so not even the fallback opens anything. The one exception is
frost protection, if you have set it.

## What a zone does, in order

1. Heating season off, or the zone's thermostat set to off: the zone is off. It is
   closed and has no fallback share. Only frost protection can still heat it.
2. Vacation on, and not yet in its pre-heat window: the vacation temperature.
3. Night setback schedule on and its end is further away than the pre-heat time: target
   minus the setback.
4. Otherwise: the zone's target.

## Entities

Per zone (each zone is a device):

| Entity | What it shows |
|---|---|
| `climate.<zone>` | Heat or off, target temperature, current temperature. Attributes: `effective_target`, `share`, `mode` (off, frost, vacation, setback, preheat or normal), `setback_active`, `preheating`. |
| `sensor.<zone>_share` | The share of the cycle the valve is open, in percent. |
| `binary_sensor.<zone>_problem` | On when something is wrong. Attributes `reasons` and `relays`. |

Reasons for the problem sensor:

- `sensor`. All the zone's temperature sensors have been unavailable for 10 minutes. The
  zone then runs at the fallback share. During the first 10 minutes the last share is
  held. Nothing counts as lost while Home Assistant is still starting up.
- `actuator`. A relay has been on for 2 minutes and its power is below 0.5 W. For
  normally closed valves it means open but not drawing power. For normally open valves
  it means it should be holding closed but is not drawing power. The relay is named.
  This check is skipped in watch-only mode.
- `relay`. A relay is unavailable. The zone's other relays keep working.

Per system:

| Entity | What it does |
|---|---|
| `switch.<system>_heating_season` | Off means nothing heats. |
| `switch.<system>_watch_only` | Calculate but do not switch anything. |
| `switch.<system>_vacation` | Vacation mode. |
| `number.<system>_vacation_temperature` | The vacation temperature. |
| `datetime.<system>_vacation_ends` | Optional return date and time. |

## Repairs

The integration raises these in **Settings > System > Repairs**:

- **Some relays are not Shelly Gen2+ outputs.** Lists the relays that are switched with
  plain switch calls. If Home Assistant stops, an open loop on such a relay stays open,
  because only a Shelly Gen2+ ends its own pulse. Use Shelly Gen2+ relays where you can.
- **The Shelly watchdog is not working.** The script could not be installed, or the
  Shelly has not answered its heartbeat for longer than the heartbeat timeout. Shows the
  error, for example no free script slot or the Shelly being offline. The integration
  keeps trying every minute and clears the repair once the script works again.
- **A Shelly still has the watchdog script.** Raised when you delete the integration and
  a Shelly's `zhc_watchdog` script could not be deleted. It names the Shelly. Delete the
  script in the Shelly's web page under Scripts, then ignore the repair.
- **A Shelly output does not start safely after a power cut.** The output is not set to
  start switched off, or it has its own auto-on or auto-off timer. After a power cut a
  loop could stay open with no timer to close it. The fix asks you to confirm before it
  changes anything. It then sets the power-on state to off and turns off the Shelly's
  auto timers on the affected outputs, and changes nothing else. Nothing on a Shelly is
  ever changed without your confirmation.

## Restarts and power cuts

- **While Home Assistant is down.** Shelly pulses end on the device, so loops close
  within one cycle. After the heartbeat timeout the watchdog takes over. In a short
  restart the loops just stay closed for a few minutes, which a floor does not notice.
- **Settings are kept.** Targets, zone on/off, heating season, watch-only, vacation and
  its return date all survive a restart.
- **The learned share is kept.** The controller's integral part, which holds the steady
  share a room needs, is kept per zone. It is dropped if it is older than 6 hours.
- **Start-up waits.** Control starts only after Home Assistant has finished starting, and
  zones start 20 seconds apart, so 12 zones take about 4 minutes to all be running. A
  zone that has no reading yet waits with its valves closed instead of dropping to the
  fallback share.
- **Coming back from the watchdog.** When the heartbeat returns, the script stops
  starting new pulses and lets the running one end. Each zone runs its first cycle as
  soon as its turn in the start-up order comes, and its commands win.
- **A Shelly that loses power.** It comes back with its outputs in their power-on state.
  Set that to off (the repair above does it). For normally closed valves that means
  closed until HA or the watchdog opens them. For normally open valves it means open,
  which errs on the warm side.
- **The pump.** Its state is set on the first cycle after start. The run-on timer does
  not survive a restart and does not need to.

## Relays the integration lets go of

- **Delete a zone, or take a relay out of a zone,** and the integration closes that relay
  once (off for normally closed valves and electric heaters, on for normally open
  valves) and then leaves it alone.
- **Delete the integration** and every relay it drove is closed the same way. Turn the
  pump off yourself if it is on.
- Relays that stay in a zone are not touched when the integration is reloaded or
  disabled.
- In watch-only mode nothing is closed, because the integration was not switching the
  relays.

## Limitations

- Heating only. No cooling.
- No presence detection.
- No talk to the heat source. It does not send a demand signal and does not control flow
  temperature.
- Setback has two levels, normal and setback. There are no multi-step schedules.
- Zones are controlled independently. Zones in one open space are not linked.
- The watchdog and self-ending pulses need Shelly Gen2 or newer. Other relays work, but
  with no device-side safety.
- The watchdog covers the loops on its own Shelly only, never the pump.
- The control gains are starting points. Expect to tune them for your own house.

## Issues

Report bugs and ask questions at
https://github.com/storebatfar/ha-zone-heating-control/issues.

## License

MIT
