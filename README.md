# Zone Heating Control

A Home Assistant integration that heats a house room by room. Each room (a zone) has
its own target temperature, one or more temperature sensors and one or more relays that
open and close the valves or switch the heater. It was built for water-based floor
heating with thermal valve heads on Shelly relays, but it also works with radiators and
with electric heaters.

It does not talk to your heat source. It only decides when each zone's valve is open.

You don't need to know how heating control works to use it. Pick what heats your home,
add your rooms, and the integration fills in sensible values. Every setting is
explained below in plain words, including what happens if you raise or lower it.

## What it does

- **Two ways to control a room.** **Simple (on/off)** works like a classic thermostat.
  **Advanced (PWM)** opens the valve for a share of a fixed cycle and learns how much
  heat the room needs, which keeps slow floors steady. You choose a default for the
  house and can change it per room. See [Which mode should I choose?](#which-mode-should-i-choose).
- **Any number of zones.** Add, edit and remove zones in the UI. Each zone can have
  several sensors (it uses the average) and several relays.
- **Built-in schedule per zone.** Up to 3 intervals with their own temperature, times
  and days, for example warmer in the bedroom in the evening. With pre-heat, so the room
  is warm on time. See [Schedules and intervals](#schedules-and-intervals).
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
- **The values in use are visible.** Each zone shows its control mode, heating type,
  cycle length, shortest pulse, pre-heat time and Simple-mode values as sensors, plus what
  the schedule is doing now and when it changes next. Reaction (kp) and patience (ki) are
  shown filled in under **Edit zone**.
- English and Danish UI.

## Requirements

- Home Assistant 2026.2 or newer.
- One or more `switch` entities that open and close your valves or switch your heaters.
  Any switch works. Shelly Gen2 or newer relays (Plus, Pro, Gen3, Gen4) get the safety
  extras described below.
- One temperature sensor per zone.
- Optional: a switch for a circulation pump.

## Install with HACS

1. In HACS, open the three-dot menu and choose **Custom repositories**.
2. Add `https://github.com/storebatfar/ha-zone-heating-control` with type
   **Integration**.
3. Find **Zone Heating Control** in HACS and download it.
4. Restart Home Assistant.
5. Go to **Settings > Devices & services > Add integration** and pick
   **Zone Heating Control**.

## Setup

First you set up the system (the whole house, or one manifold), then you add zones.

### 1. What heats your home?

- **Name.** For example "Floor heating". You can run more than one system.
- **What heats your home?** Floor heating in concrete, floor heating with a light or
  wooden floor, radiators, electric heating (the relay switches the heater), or "A mix –
  I'll choose per room". New zones start with this heating type, and the advice on the
  next screens is worded for it. With "A mix", new zones start as concrete floor heating
  and you pick the right type in each zone.

### 2. Valve heads

Skipped for electric heating, except under **Configure** when a zone uses water-based
heating. Then the screen shows the value in use, so a zone's valves are never switched
the wrong way round. See
[Normally closed or normally open](#normally-closed-or-normally-open).

### 3. Default control mode

Simple (on/off) or Advanced (PWM). Advanced is pre-selected. Every zone uses this
unless you choose something else for it. The screen explains both and gives advice for
the heating type you chose. See [Which mode should I choose?](#which-mode-should-i-choose).

### 4. Circulation pump

Skipped for electric heating, in the same way as the valve heads (a stored pump is kept).
Turn on **I have a circulation pump to control** if Home
Assistant should switch a pump on whenever a loop is open. Leave it off if the pump runs
by itself or the heat pump controls it. If you turn it on, the next screen asks for:

- **Pump switch.** The switch that turns the pump on and off. It can't be a zone relay.
- **Start delay.** Default 3 minutes. The pump waits this long after the first loop
  opens, so the valve has time to open and the pump does not run against a closed
  system.
- **Run-on.** Default 5 minutes. The pump keeps running this long after the last loop
  closes.

Electric zones never start the pump. Only water-based zones count.

### 5. Safety

- **Use Shelly watchdog.** On by default. See [The watchdog](#the-watchdog). It only does
  something on Shelly Gen2 or newer.
- **Fallback heating.** Default 30 %. The share of each cycle a zone heats when it is
  running on a fallback (the watchdog, or all of a zone's sensors gone). Higher keeps
  the house warmer during a fault but can overheat; lower saves energy but the house
  can cool.
- **Heartbeat timeout.** Default 15 minutes. How long a Shelly waits without hearing from
  Home Assistant before the watchdog takes over. Shorter takes over sooner; longer
  avoids taking over during a normal restart.
- **Frost protection.** Empty by default (no frost protection). Suggested: 5 °C. If set,
  every zone is heated back up when it drops below this temperature, even outside the
  heating season and even for zones that are switched off.

You can change all of these later from the integration's **Configure** button. It shows
the same screens. Changing the heating type there only changes the starting values for
new zones. Existing zones keep their own heating type.

### Adding zones

Open the integration and choose **Add zone**. The first screen asks for:

- **Name.**
- **Temperature sensors.** One or more. The zone uses their average and skips sensors
  that are unavailable.
- **Relays.** One or more switches. A relay can belong to only one zone, and it cannot
  be the pump.
- **Heating type.** Pre-filled with the system's type. Sets the starting values. The
  screen shows a table with the values for each type.
- **Control mode.** "Use the system default", Simple (on/off) or Advanced (PWM).
- **Lowest and highest target.** Defaults 5 and 30 °C.
- **Fine-tuning.** A collapsed section at the bottom with the tuning values. You don't
  have to open it. Leave a field empty to use the heating type's value. Each field says
  which control mode uses it. See [Settings explained](#settings-explained).

The second screen is the [schedule](#schedules-and-intervals). It is optional: press
**Submit** to skip it.

If a value in Fine-tuning or in an interval is wrong, the error appears on that section
(Fine-tuning, or Interval 1, 2 or 3). Open the section to fix it.

Power sensors are found on their own. For a Shelly relay it uses the matching
`-power` sensor of that output. For any other relay it uses the single power sensor on
the relay's device, if there is exactly one. There is nothing to configure.

### Editing a zone

Open the zone's menu (the three dots) and choose **Edit zone** to change it. The
Fine-tuning fields show the values the zone uses now, not empty fields. A value you leave
equal to the heating type's default keeps following the heating type, so if you later
change the heating type, it moves with it. A value you change is kept as your own. The
next screen holds the zone's schedule.

### Watch-only is on after install

A fresh install starts in [watch-only mode](#watch-only-mode). Nothing is switched until
you turn the **Watch only** switch off. This lets you check that everything looks right
first.

## Which mode should I choose?

**Simple (on/off)** heats when the room is a little below the target and stops when it
reaches it.

- Pros: easy to understand (on below X, off at Y) and no learning period. Good for
  radiators, electric heaters, garages and rooms where a degree of swing is fine.
- Cons: on concrete floors the room swings, often 1–2 °C, because the floor keeps heating
  after the loop closes.

**Advanced (PWM)** opens the loop for a share of each cycle and adjusts that share as it
learns the room.

- Pros: a steadier temperature, typically within a few tenths of a degree, and steady,
  gentle demand on the heat pump. Best for concrete floors.
- Cons: less transparent (you see a share like 27 %, not a simple on/off point), and it
  needs 1–3 days to learn each room.

Rule of thumb:

| Heating type | Suggested mode |
|---|---|
| Floor heating in concrete | Advanced |
| Floor heating, light or wooden floor | Advanced (Simple also works, the floor reacts faster) |
| Radiators | Either. Simple stays close to the target; Advanced is a little steadier |
| Electric heating | Either. Simple works like a classic thermostat |

If you are unsure, keep Advanced. You can change the mode per zone at any time.

### How Simple works

- The loop opens when the temperature drops below the target minus the
  [hysteresis](#hysteresis), and closes when it reaches the target. In between it keeps
  doing what it was doing.
- It checks again on every temperature change and every target change.
- A [minimum on and off time](#minimum-on-time-and-minimum-off-time) stops it switching
  every few minutes.
- The share sensor shows 100 % while the loop is open and 0 % while it is closed.
- Safety is the same as in Advanced. On a Shelly, an open loop is held open with pulses
  that end on the device after the cycle length plus one minute, renewed every cycle. So
  if Home Assistant stops, the loop closes within one cycle. On other relays the loop
  stays on until Home Assistant closes it.
- Sensor loss, start-up, the watchdog, vacation, frost protection, the heating season and
  watch-only work as in Advanced. If all sensors are lost, the zone heats at the fallback
  share in pulses over its cycle.

### How Advanced works

Every zone works in a fixed cycle, for example 30 minutes. A controller decides what
share of the cycle the valve is open, for example 40 %, and the relay is on for that part
of the cycle. The controller has two parts:

- **Reaction (kp)** adds heat in proportion to how cold the room is right now.
- **Patience (ki)** slowly builds up the steady share the room needs to hold its
  temperature. This is the part that "learns" the room over 1–3 days.

This suits slow heating such as a concrete floor, where on/off control overshoots.

## Settings explained

The heating type sets starting values. They are a good place to begin, not tuned values
for your house. Watch how a zone behaves for a few days before you change anything, and
change one value at a time.

### Defaults per heating type

| Heating type | Cycle length | Shortest pulse | Pre-heat time | Reaction (kp) | Patience (ki) | Hysteresis | Minimum on / off time | Water-based |
|---|---|---|---|---|---|---|---|---|
| Floor heating in concrete | 30 min | 5 min | 150 min | 40 | 4 | 0.3 °C | 5 min | yes |
| Floor heating, light build-up (wood or battens) | 20 min | 4 min | 60 min | 50 | 8 | 0.3 °C | 4 min | yes |
| Radiators | 15 min | 3 min | 20 min | 60 | 15 | 0.5 °C | 3 min | yes |
| Electric heating (relay switches the heater directly) | 15 min | 1 min | 60 min | 50 | 8 | 0.3 °C | 1 min | no |

- Cycle length, shortest pulse, reaction and patience are used in **Advanced** mode.
- Hysteresis and minimum on/off time are used in **Simple** mode.
- Pre-heat time is used in both.
- Minimum on and off time follow the shortest pulse unless you set them yourself.
- The cycle length also matters in Simple mode on a Shelly: it sets how long each
  self-ending pulse lasts.

### Heating type

What heats this zone. It sets all the starting values in the table above and whether the
zone is water-based (only water-based zones start the pump and care about the valve
type). Changing it moves every value you haven't set yourself.

### Control mode

"Use the system default", Simple (on/off) or Advanced (PWM). See
[Which mode should I choose?](#which-mode-should-i-choose).

### Lowest and highest target

Default 5 and 30 °C. The thermostat card and interval temperatures can't go outside this
range. Use it to stop anyone setting a bathroom floor to 30 °C.

### Cycle length

Advanced mode: the length of one heating period. The loop is open for part of it, for
example 9 of 30 minutes, and closed for the rest.

- **Higher:** fewer valve movements and less wear, but the zone reacts more slowly.
- **Lower:** reacts faster, but the valves move more often.

In both modes a Shelly ends each pulse by itself after about this time, so if Home
Assistant stops, a loop can't stay open for longer.

### Shortest pulse

Advanced mode: the shortest time the loop is opened or closed. A share that would give a
shorter opening becomes 0 %. A share that would leave a shorter gap becomes 100 %. Valve
heads need a few minutes to move, so very short openings do nothing useful. It must be
less than half the cycle length.

- **Higher:** protects the valves, but control is coarser.
- **Lower:** finer control, but valve heads may not have time to open.

### Pre-heat time

Both modes: how long before a warmer period starts the zone begins heating, so the room
is warm on time. A warmer period is an interval with a higher temperature, the end of an
interval that returns to a higher normal temperature, or the end of vacation. Pre-heat is
only used when the temperature goes up, so the room never cools early.

- **Higher:** the room is surely warm on time, but heats for longer than needed.
- **Lower:** saves energy, but a slow floor may not be warm on time.

A concrete slab reacts over hours, so it starts early.

### Reaction (kp)

Advanced mode: percent of heating per degree the room is too cold. With kp 40, a room
1 °C too cold gets 40 % of the cycle from this part alone.

- **Higher:** reacts harder and faster, but can overshoot the target.
- **Lower:** calmer, but slower to catch up.

If a room swings above and below its target, lower kp.

### Patience (ki)

Advanced mode: percent of heating added per degree and per hour while the room stays too
cold. This part builds up slowly and finds the steady share the room needs to hold its
temperature. It is kept between 0 and 100 % and stops growing while the share is at its
limit.

- **Higher:** closes a lasting gap faster, but the temperature can go up and down.
- **Lower:** calmer, but takes longer to settle.

If a room settles below the target and stays there, raise ki a little. Concrete floors
need low values and patience.

### Hysteresis

Simple mode: how far the room may drop below the target before the heat comes on.
Example: target 21 °C and hysteresis 0.3 °C means the loop opens when the room drops
below 20.7 °C and closes again when it reaches 21 °C.

- **Higher:** fewer starts, but a bigger swing in temperature.
- **Lower:** the room stays closer to the target, but the heat starts more often.

### Minimum on time and minimum off time

Simple mode. Once the loop has opened, it stays open at least the minimum on time, even
if the room reaches the target sooner. Once it has closed, it stays closed at least the
minimum off time. This stops it switching every few minutes, which wears the valves and
the heat pump. Both follow the shortest pulse unless you set them, and both must be
shorter than the cycle length.

- **Higher:** fewer starts, but a little more overshoot (on time) or a little more
  cooling (off time).
- **Lower:** follows the target more closely, but switches more often.

These timers are not remembered across a Home Assistant restart or a reload of the
integration. Right after one, the zone may switch once without waiting for them.

## Schedules and intervals

Each zone has a **normal temperature**, which is what you set on the thermostat card. On
top of that, a zone can have up to **3 intervals**. An interval is a period with its own
temperature.

**Example:** a bedroom at 21 °C normally and 22 °C from 16:00 to 05:00 every day. Set the
normal temperature to 21 °C on the card, and add Interval 1: start 16:00, end 05:00,
temperature 22 °C, all days ticked.

Each interval has:

- **Use this interval.** Turn it on to use it. While it is off, it is ignored.
- **Start time** and **end time.** Local time, in Home Assistant's time zone.
- **Temperature.** It must be within the zone's lowest and highest target.
- **Days.** The days the interval starts on. All days are ticked to begin with.

Rules:

- **Crossing midnight.** An end time before the start time means the interval runs past
  midnight. It belongs to the day it starts on: "Friday 22:00–06:00" runs from Friday
  evening until Saturday morning. If you only tick Friday, it does not run on Saturday
  evening.
- **No overlaps.** Two intervals can't overlap on a day they share. The form tells you
  which day.
- The start and end time can't be the same, and each interval needs at least one day.

You set intervals when you add a zone, or later with **Edit zone** in the zone's menu.
Outside the intervals the zone uses its normal temperature. A zone without intervals
works like a plain thermostat.

### Changing the temperature on the card

The card shows the interval's temperature during an interval, the temperature it is
heating towards during pre-heat, and a temporary change while it lasts. At all other
times it shows the normal temperature, also during vacation, frost protection and while
the zone is off. The temperature actually used then is in the `effective_target`
attribute and the active interval sensor.

- **Outside an interval,** a change on the card changes the normal temperature. It stays
  until you change it again.
- **During an interval,** a change on the card is **temporary**. It lasts until that
  interval ends, then the schedule takes over again. The same goes for a change during
  pre-heat for an interval: it lasts until that interval ends. During any other
  pre-heat (back to a higher normal temperature, or before vacation ends) a change sets
  the normal temperature. To change an interval's temperature for good, edit the zone.
- **During vacation,** a change on the card changes the normal temperature. Vacation keeps
  overriding it until vacation ends.

A temporary change is remembered across restarts. It ends when its interval ends, when
you turn the zone off and on again, when vacation starts, or when you change or remove
its interval with **Edit zone**.

### Pre-heat

Before the temperature goes up (an interval with a higher temperature starts, or an
interval ends and the normal temperature is higher), the zone starts heating early by its
[pre-heat time](#pre-heat-time), so the room is warm on time. In the bedroom example with
radiators (20 minutes pre-heat), the room starts heating to 22 °C at 15:40. Pre-heat is
only for increases. When the temperature goes down, the zone waits until the time, so the
room never cools early.

### Daylight saving time

Interval times are wall-clock times. On the night the clocks go forward, a time that does
not exist (for example 02:30) happens at the moment the clocks jump (03:00). On the night
the clocks go back, a time that happens twice uses the first one.

## Normally closed or normally open

Look at the small valve heads (actuators) on your manifold.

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
  cycle, until the heartbeat comes back. Then HA takes over again. This is the same in
  both control modes.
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

## Vacation

Turn on the **Vacation** switch to hold every zone at the **Vacation temperature**
(default 12 °C, adjustable from 5 to 25 °C). Zones that are switched off stay off. If
frost protection is set, vacation never goes below it. Intervals and temporary changes
are paused, and starting vacation ends any temporary change.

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

## What a zone aims for, in order

1. Heating season off, or the zone's thermostat set to off: the zone is off. It is
   closed and has no fallback share. Only frost protection can still heat it.
2. Vacation on, and not yet in its pre-heat window: the vacation temperature.
3. A temporary change from the card: that temperature, until its interval ends.
4. An interval is active: the interval's temperature.
5. A higher temperature starts within the pre-heat time: that temperature, already now.
6. Otherwise: the normal temperature.

## Where to see what it's doing

Each zone is a device. Its entities:

| Entity | What it shows |
|---|---|
| `climate.<zone>` | Heat or off, the temperature it is aiming for now, and the current temperature. |
| `sensor.<zone>_share` | How much of the cycle the valve is open, in percent. In Simple mode 100 % (open) or 0 % (closed). |
| `sensor.<zone>_active_interval` | What decides the temperature now: Normal, Interval 1–3, Temporary, Pre-heat, Vacation, Off or Frost protection. |
| `sensor.<zone>_next_change` | When the temperature changes next. Its `temperature` attribute is the temperature it changes to. During a temporary change it shows when that ends. During vacation it shows when vacation ends, or is empty without a return date. Otherwise empty without intervals. |
| `binary_sensor.<zone>_problem` | On when something is wrong. Attributes `reasons` and `relays`. |

The climate entity's attributes:

- `normal_target`: the normal temperature.
- `effective_target`: the temperature the zone aims for now (empty when it is off).
- `mode`: `off`, `frost`, `vacation`, `hold` (a temporary change), `interval`, `preheat`
  or `normal`.
- `active_interval`: 1, 2, 3 or empty.
- `hold_until`: when a temporary change ends, or empty.
- `share`, `control_mode` and `preheating`.

The values in use, as diagnostic sensors (under **Diagnostic** on the zone's device page).
They have the same names as the fields in the zone form, so you can match them:

| Entity | What it shows |
|---|---|
| `sensor.<zone>_control_mode` | Simple (on/off) or Advanced (PWM). |
| `sensor.<zone>_heating_type` | The zone's heating type. |
| `sensor.<zone>_cycle_length` | Cycle length in minutes. |
| `sensor.<zone>_shortest_pulse` | Shortest pulse in minutes. |
| `sensor.<zone>_pre_heat_time` | Pre-heat time in minutes. |
| `sensor.<zone>_hysteresis` | Hysteresis in °C. Unavailable in Advanced mode. |
| `sensor.<zone>_minimum_on_time` | Minimum on time in minutes. Unavailable in Advanced mode. |
| `sensor.<zone>_minimum_off_time` | Minimum off time in minutes. Unavailable in Advanced mode. |

The entity IDs above are the English ones. Yours can differ, for example if Home
Assistant runs in another language or you renamed something. All of them are on the
zone's device page.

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
- **Night setback was replaced by intervals.** Shown once after upgrading from 2026.12.1
  if a zone used a Schedule helper. See [Upgrading from 2026.12.1](#upgrading-from-2026121).

## Restarts and power cuts

- **While Home Assistant is down.** Shelly pulses end on the device, so loops close
  within one cycle. After the heartbeat timeout the watchdog takes over. In a short
  restart the loops just stay closed for a few minutes, which a floor does not notice.
- **Settings are kept.** Normal temperatures, temporary changes, zone on/off, heating
  season, watch-only, vacation and its return date all survive a restart.
- **The learned share is kept.** The Advanced controller's patience part, which holds the
  steady share a room needs, is kept per zone. It is dropped if it is older than 6 hours.
- **The minimum on and off timers are not kept.** After a restart or reload a Simple zone
  may switch once without waiting for them.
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
- **Delete the integration** and every relay it drove is closed the same way, and then
  the circulation pump is turned off.
- Relays that stay in a zone are not touched when the integration is reloaded or
  disabled.
- In watch-only mode nothing is closed and the pump is not touched, because the
  integration was not switching them.

## Upgrading from 2026.12.1

Night setback with a **Schedule helper** is gone. It is replaced by the built-in
[intervals](#schedules-and-intervals), which can do the same and more.

- When you upgrade, each zone's setback schedule and setback degrees are removed. Nothing
  is converted automatically, because a helper's weekly blocks don't map cleanly onto 3
  intervals.
- If any zone used a Schedule helper, a repair notice tells you. Until you add intervals,
  those zones use their normal temperature all day.
- To get your setback back, choose **Edit zone** in the zone's menu and add it as an
  interval on the Schedule screen. Example: a setback of 2 °C from 22:00 to 06:00 with a
  normal temperature of 21 °C becomes an interval 22:00–06:00 at 19 °C, all days ticked.
  Then ignore the repair.
- Existing zones keep their heating type and get Advanced mode, which is what they ran
  before. The Schedule helpers themselves are not deleted. Remove them yourself if
  nothing else uses them.
- The climate attribute `setback_active` is gone and the `mode` value `setback` is
  replaced by `interval`, `hold` and `normal`. Update any automations or dashboards that
  used them.
- Going back to 2026.12.1 needs a backup restore, because 2026.12.1 can't load the
  upgraded system. Take a backup before you upgrade.

## Limitations

- Heating only. No cooling.
- No presence detection.
- No talk to the heat source. It does not send a demand signal and does not control flow
  temperature.
- Up to 3 intervals per zone, and no exceptions for single dates (use vacation mode for
  time away).
- Zones are controlled independently. Zones in one open space are not linked.
- The watchdog and self-ending pulses need Shelly Gen2 or newer. Other relays work, but
  with no device-side safety.
- The watchdog covers the loops on its own Shelly only, never the pump.
- The starting values are starting points. Expect to tune them for your own house.

## Issues

Report bugs and ask questions at
https://github.com/storebatfar/ha-zone-heating-control/issues.

## License

MIT
