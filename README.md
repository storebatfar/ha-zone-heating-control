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
- **Test mode** that calculates everything but switches no relays. Good for checking the
  behaviour before you hand over a real house. See [Test mode](#test-mode).
- **The values in use are visible.** Each zone shows the settings that apply to its
  control mode as sensors, plus what the schedule is doing now and a short text for when
  it changes next. Reaction (kp) and patience (ki) are
  shown in the **Expert** box under **Edit zone**.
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

A new system starts in [test mode](#test-mode): it calculates everything but does not
switch the relays. Turn off **Test mode** on the system device when you are ready to let
it control the heating.

You can change all of these later from the integration's **Configure** button. It shows
the same screens. Changing the heating type there only changes the starting values for
new zones. Existing zones keep their own heating type.

### Adding zones

Open the integration and choose **Add zone**. Adding a zone takes three screens.

**1. The room.**

- **Name.**
- **Temperature sensors.** One or more. The zone uses their average and skips sensors
  that are unavailable.
- **Relays.** One or more switches. A relay can belong to only one zone, and it cannot
  be the pump.
- **Heating type.** Pre-filled with the system's type. It sets the starting values on the
  next screen.
- **Control mode.** "Use the system default", Simple (on/off) or Advanced (PWM). The
  screen explains both. The next screen depends on this choice.

**2. Simple settings or Advanced settings.** Only the settings for the room's control
mode are shown.

- **Simple (on/off):** lowest and highest target and hysteresis. A collapsed
  **Fine-tuning** box holds the pre-heat time and the shortest time on/off.
- **Advanced (PWM):** lowest and highest target, cycle length, shortest pulse and pre-heat
  time. A collapsed **Expert** box holds reaction (kp) and patience (ki).

Every field is filled in with the value the room will use, so you can just press
**Submit**. You don't have to open the collapsed boxes. Each setting is explained in
[Settings explained](#settings-explained).

**3. Schedule.** See [Schedules and intervals](#schedules-and-intervals). It is optional:
press **Submit** to skip it.

If a value inside Fine-tuning or an interval is wrong, the error appears on that box
(Fine-tuning, or Interval 1, 2 or 3). Open the box to fix it.

Power sensors are found on their own. For a Shelly relay it uses the matching
`-power` sensor of that output. For any other relay it uses the single power sensor on
the relay's device, if there is exactly one. There is nothing to configure.

### Editing a zone

Open the zone's menu (the three dots) and choose **Edit zone** to change it. You go
through the same three screens. The fields show the values the zone uses now.

- A value you leave equal to the heating type's default keeps following the heating
  type. If you later change the heating type, it moves with it.
- A value you change is kept as your own, and stays when you change the heating type.
- If you switch the control mode, the second screen shows the settings for the new mode.
  The settings for the old mode are kept, unused, in case you switch back.

### Test mode is on after install

A fresh install starts in [test mode](#test-mode). No relay is switched until you turn
the **Test mode (relays not switched)** switch off. This lets you check that everything
looks right first.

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
- A [shortest time on/off](#fine-tuning-shortest-time-onoff) stops it switching every few
  minutes.
- The share sensor shows 100 % while the loop is open and 0 % while it is closed.
- Safety is the same as in Advanced. On a Shelly, an open loop is held open with pulses
  that end on the device after the cycle length plus one minute, renewed every cycle. So
  if Home Assistant stops, the loop closes within one cycle. On other relays the loop
  stays on until Home Assistant closes it.
- Sensor loss, start-up, the watchdog, vacation, frost protection, the heating season and
  test mode work as in Advanced. If all sensors are lost, the zone heats at the fallback
  share in pulses over its cycle.

### How Advanced works

Every zone works in a fixed cycle, for example 30 minutes. A controller decides what
share of the cycle the valve is open, for example 40 %, and the relay is on for that part
of the cycle. The controller has two parts:

- **Reaction (kp)** adds heat in proportion to how cold the room is right now.
- **Patience (ki)** slowly builds up the steady share the room needs to hold its
  temperature. This is the part that "learns" the room over 1–3 days.

**Raising the target starts a new cycle at once.** When the target goes up (you raise it
on the card, an interval or pre-heat starts, or vacation ends) or you switch the zone on,
and the loop is closed, the zone does not wait for the current cycle to end. It starts a
new cycle right away and works out the share again, so the new share applies from now.
This happens at most once per [shortest pulse](#shortest-pulse), so small nudges do not
make it switch back and forth. It needs a current temperature reading, so there is no
early restart while the sensors are lost. If the loop is already open, the pulse is
extended or shortened within the current cycle as before, and lowering the target also
works as before: the pulse is shortened, or closed now. A share below the shortest pulse
still rounds down to closed. Simple mode already reacts immediately.

This suits slow heating such as a concrete floor, where on/off control overshoots. See
[How kp and ki settle a room](#how-kp-and-ki-settle-a-room) for an example.

## Settings explained

The heating type sets starting values. They are a good place to begin, not tuned values
for your house. Watch how a zone behaves for a few days before you change anything, and
change one value at a time.

The settings below are in the order you meet them when you add or edit a zone.

### Defaults per heating type

| Heating type | Cycle length | Shortest pulse | Pre-heat time | Reaction (kp) | Patience (ki) | Hysteresis | Shortest time on/off | Water-based |
|---|---|---|---|---|---|---|---|---|
| Floor heating in concrete | 30 min | 5 min | 150 min | 40 | 4 | 0.5 °C | 5 min | yes |
| Floor heating, light build-up (wood or battens) | 20 min | 4 min | 60 min | 50 | 8 | 0.5 °C | 4 min | yes |
| Radiators | 15 min | 3 min | 20 min | 60 | 15 | 0.5 °C | 3 min | yes |
| Electric heating (relay switches the heater directly) | 15 min | 1 min | 60 min | 50 | 8 | 0.5 °C | 1 min | no |

- Cycle length, shortest pulse, reaction and patience are **Advanced** settings.
- Hysteresis and shortest time on/off are **Simple** settings.
- Pre-heat time is used in both, so it is on both screens.
- The shortest time on/off follows the shortest pulse unless you set it yourself.
- A Simple zone still has a cycle length, from its heating type. It isn't on the Simple
  screen, but on a Shelly it sets how long each self-ending pulse lasts, and the shortest
  time on/off must be shorter than it.

### Screen 1: the room

#### Heating type

What heats this zone. It sets all the starting values in the table above and whether the
zone is water-based (only water-based zones start the pump and care about the valve
type). Changing it moves every value you haven't set yourself.

#### Control mode

"Use the system default", Simple (on/off) or Advanced (PWM). See
[Which mode should I choose?](#which-mode-should-i-choose). It decides which settings the
next screen shows.

### Screen 2: Simple settings

#### Lowest and highest target

Default 5 and 30 °C. The thermostat card and interval temperatures can't go outside this
range. Use it to stop anyone setting a bathroom floor to 30 °C. The lowest target must be
below the highest.

#### Hysteresis

Default 0.5 °C for every heating type. Allowed 0.1–3.0 °C.

The room heats until it reaches the target, then waits until it has cooled by this much
before heating again. Example: at a 21 °C target with 0.5 °C hysteresis, the loop opens
when the room drops below 20.5 °C and closes again at 21 °C.

- **Higher:** fewer switches, but bigger swings in temperature.
- **Lower:** a steadier temperature, but more switching.

#### Fine-tuning: pre-heat time

Collapsed by default. See [Pre-heat time](#pre-heat-time) below. It works the same in
both modes.

#### Fine-tuning: shortest time on/off

Collapsed by default. Default: the heating type's shortest pulse (5, 4, 3 or 1 minutes).

The least time a loop stays open, or stays closed, before it can switch again. Once the
loop has opened, it stays open at least this long, even if the room reaches the target
sooner. Once it has closed, it stays closed at least this long. This stops the valve
flipping back and forth when the temperature hovers at the edge, which wears the valves
and the heat pump.

It is one field, saved as both the shortest time on and the shortest time off. The two
show as separate sensors. It must be shorter than the zone's cycle length; if it isn't,
the error shows on the Fine-tuning box and names the cycle length.

- **Higher:** fewer switches, but bigger swings: a little more overshoot after the loop
  opens, a little more cooling after it closes.
- **Lower:** follows the target more closely, but switches more often.

These timers are not remembered across a Home Assistant restart or a reload of the
integration. Right after one, the zone may switch once without waiting for them.

### Screen 2: Advanced settings

The lowest and highest target are the same as in
[Simple](#lowest-and-highest-target).

#### Cycle length

How often the room re-decides how much heat it needs. Each cycle the loop is open for a
share of the time and closed for the rest. Example: a 30-minute cycle with a 20 % share
means open 6 minutes and closed 24 minutes, every half hour.

- **Higher:** fewer switches and less valve wear, but less even heat and slower reaction.
- **Lower:** smoother heat, but more switching. Valve heads need 3–5 minutes to open, so
  very short cycles waste time.

On a Shelly each pulse ends on the device by itself after about this time, so if Home
Assistant stops, a loop can't stay open for longer.

#### Shortest pulse

A share shorter than this rounds down to "closed", and one that would leave less than this
closed rounds up to "open the whole cycle". This is because valve heads can't do very
short openings. Example: with a 30-minute cycle and a 5-minute shortest pulse, a 10 %
share (3 minutes) stays closed, and a 90 % share (27 minutes) opens for the whole cycle.
It must be less than half the cycle length.

- **Higher:** protects the valve heads and avoids pointless short openings, but control
  is coarser.
- **Lower:** finer control, but valve heads may not have time to open.

#### Pre-heat time

Used in both modes. In Simple it sits in the Fine-tuning box.

How early the room starts heating before a scheduled rise, so it's warm when the rise is
due. Example: an interval at 22 °C from 16:00 with a pre-heat time of 150 minutes starts
heating at 13:30.

- Only for rises. When the temperature goes down, the change happens on time, so the room
  never cools early.
- A rise is an interval with a higher temperature, the end of an interval that returns to
  a higher normal temperature, or the end of vacation. So it is also used to warm the
  house before you come home from vacation, if you set a return date.
- Longer for slow concrete floors, shorter for radiators.

- **Higher:** the room is surely warm on time, but it warms early and uses more energy.
- **Lower:** saves energy, but the room may still be cold when the rise is due.

#### Expert: reaction (kp)

Collapsed by default. How hard the room reacts to being too cold right now: share added,
in percent, per °C below the target. With kp 40, a room 0.5 °C too cold gets 20 % from
this part, and 1 °C too cold gets 40 %. When the room is at the target, this part is 0.
When the room is too warm, it takes share away.

- **Higher:** reacts faster, but overshoots more on slow floors.
- **Lower:** calmer, but slower to recover.

#### Expert: patience (ki)

Collapsed by default. How fast the room learns the share it needs to hold the target:
percent added per hour for each °C it's still too cold (and taken away while it is too
warm). This learned share is what holds 21 °C on a normal day. It is kept between 0 and
100 % and stops growing while the total share is at its limit.

- **Higher:** learns faster, but the temperature can swing slowly up and down.
- **Lower:** settles more slowly after the weather changes.

#### When to change kp and ki

Almost nobody needs to. The defaults suit the heating type, and a room needs 1–3 days to
settle before you can judge it. Only change kp or ki if a room keeps overshooting or keeps
lagging, and change one at a time.

- The room swings above and below the target: lower kp.
- The room settles below the target and stays there for days: raise ki a little.

#### How kp and ki settle a room

A room with a concrete floor (kp 40, ki 4). The target is 21 °C, and the room starts at
20 °C.

1. **At the start** the room is 1 °C too cold. Reaction gives 40 %. Patience has learned
   nothing yet, so it adds 0 %. The loop is open 40 % of each cycle.
2. **Over the first hours** the slab warms slowly and the room creeps up. Reaction gives
   less as the gap shrinks, while patience keeps adding a little every hour the room is
   still too cold. After about five hours the room is perhaps 0.5 °C too cold: reaction
   gives 20 %, patience has built up to around 15 %, so the loop is open 35 %.
3. **When the room reaches 21 °C** the reaction part is 0. Patience has built up to about
   25 %, and that learned 25 % is what keeps the room at 21 °C. The loop is now open
   about a quarter of each cycle, all day.
4. **After that** there are only small corrections. If the room goes 0.2 °C over, reaction
   takes 8 % off at once and patience shrinks a little each hour. When the weather turns
   colder, the room drops a little, and patience slowly learns a higher share.

With ki 4, a gap of 0.1 °C changes the learned share by only 0.4 % per hour. That is why a
concrete floor needs patience.

The learned share is kept across restarts, so a restart does not send the room back to the
start of this story. It is dropped if it is older than 6 hours.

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
- The script stands down and opens nothing when the heating season is off, when test mode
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

## Test mode

Test mode is **on after a fresh install**. The switch is called **Test mode (relays not
switched)** and sits on the system device. In this mode the integration calculates each
zone's share and the pump state and shows them in the entities. While test mode is on it
sends no commands to relays or pump and no heartbeats, and the Shelly watchdogs stand
down. The one exception is the moment you switch it **on**: then it closes all loops and
turns the pump off once, and after that it leaves everything alone.

What you see while test mode is on:

- The room card shows **idle** (or off, if the zone is off), never heating, because
  nothing is actually heating. The climate entity has the attribute `test_mode: true`.
- The share is still calculated and shown on the Share sensor and in the climate's
  `share` attribute. It shows what the zone would do.
- The [Loop open](#how-to-see-what-a-room-is-doing) sensor is always off. It does not
  report the relays, because something else may have switched them.

What test mode does not do: it does not test any relay, and while it is on it does not
send anything to the Shellies. If a relay is on for another reason, test mode leaves it
alone.

- When you turn test mode **on**, all loops are closed and the pump is turned off once,
  and then nothing more is sent.
- When you turn it **off**, control starts at once. The loops count as closed at that
  moment, so the pump waits its full start delay, and a zone that is near the end of
  its pulse for this cycle stays closed until the next one instead of opening for less
  than its shortest pulse.
- Dead valve detection is paused while test mode is on, because the integration is not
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

## How to see what a room is doing

Look at these, in this order:

1. **The thermostat card** (`climate.<zone>`) shows the temperature the room is aiming for
   now and the current temperature. Its action says **heating** while the loop is open and
   **idle** otherwise (**off** if the zone is off). In [test mode](#test-mode) it never
   says heating and has `test_mode: true`.
2. **Share** (Andel in Danish) tells you how much of the cycle the valve is open. 27 %
   in a 30-minute cycle means open about 8 minutes. This is the number the controller has
   decided, also in test mode.
3. **Loop open** (Kreds åben) tells you if the valve is open right now. It reads the
   relays themselves, so it is the real answer. While it is on, its attribute `open_until`
   says when the pulse ends. In Advanced mode `next_opening` says when the next cycle
   starts.
4. **Next change** (Næste skift) says in plain words when the temperature changes next
   and what it changes to, for example `22:00 → 19 °C` or `Nothing scheduled`. See
   [The Next change text](#the-next-change-text). **Next change (time)** (Næste skift
   (tidspunkt)) holds the same moment as a timestamp, for dashboards and automations. It
   is a diagnostic sensor.
5. **Status** says in a sentence what is wrong, or `No problems` (`Ingen problemer`).
   See [What the problem sensor says](#what-the-problem-sensor-says).

If the room is cold and nothing opens, check that [test mode](#test-mode) is off, then
look at **Status**. It says what is wrong in a sentence.

## Where to see what it's doing

Each zone is a device with these entities. The entity IDs below are the ones a new
English install gets. An install that already had the sensors keeps the IDs it had, and a
Danish install gets IDs from the Danish names (see
[Upgrading from 2026.12.5](#upgrading-from-2026125)).

| Entity | What it shows |
|---|---|
| `climate.<zone>` | Heat or off, the temperature it is aiming for now, and the current temperature. |
| `sensor.<zone>_share` | How much of the cycle the valve is open, in percent. In Simple mode 100 % (open) or 0 % (closed). |
| `sensor.<zone>_active_interval` | What decides the temperature now: Normal, Interval 1–3, Temporary, Pre-heat, Vacation, Off or Frost protection. |
| `sensor.<zone>_next_change` | The next change as a short text, such as `22:00 → 19 °C` or `Nothing scheduled`. See [The Next change text](#the-next-change-text). |
| `sensor.<zone>_next_change_time` | Diagnostic. When the temperature changes next, as a timestamp, for automations. Its `temperature` attribute is the temperature it changes to, and its `status` attribute says whether anything is scheduled. During a temporary change it shows when that ends. During vacation it shows when vacation ends, or is empty without a return date. Otherwise empty without intervals. |
| `binary_sensor.<zone>_loop_open` | On while the zone's relays are open, off when they are closed. See below. |
| `sensor.<zone>_status` | What is wrong, in a sentence, or `No problems`. See [What the problem sensor says](#what-the-problem-sensor-says). |
| `binary_sensor.<zone>_problem` | On when something is wrong. Attributes `reasons`, `relays` and `message`. See [What the problem sensor says](#what-the-problem-sensor-says). |

The climate entity's attributes:

- `normal_target`: the normal temperature.
- `effective_target`: the temperature the zone aims for now (empty when it is off).
- `mode`: `off`, `frost`, `vacation`, `hold` (a temporary change), `interval`, `preheat`
  or `normal`.
- `active_interval`: 1, 2, 3 or empty.
- `hold_until`: when a temporary change ends, or empty.
- `share`, `control_mode` and `preheating`.
- `test_mode`: true while [test mode](#test-mode) is on.

The `hvac_action` of the climate entity is `heating` while the loop is open and `idle`
when it is closed. It is `off` when the zone is off, and never `heating` in test mode.

The Loop open sensor:

- It is **on** when at least one of the zone's relays is open in reality, and **off** when
  they are all closed. It is always off in test mode, and unknown when none of the relays
  can be read. Relays that are unavailable are ignored.
- Attributes: `open_until` (when the current pulse ends, or empty), `next_opening` (when
  the next cycle starts in Advanced mode, or empty), `relays` (each relay as `open`,
  `closed` or `unavailable`) and `test_mode`.
- It updates when a relay changes state and when the zone changes.

### The Next change text

**Next change** (Næste skift) is a short text in the language of your Home Assistant.
It uses the same moment as **Next change (time)**, local time, 24-hour clock:

| When the next change is | English | Danish |
|---|---|---|
| Later today | `22:00 → 19 °C` | `kl. 22:00 → 19 °C` |
| Tomorrow | `tomorrow 05:00 → 21 °C` | `i morgen kl. 05:00 → 21 °C` |
| 2 to 6 days away | `Mon 05:00 → 21 °C` | `man. kl. 05:00 → 21 °C` |
| 7 days or more away | `Jan 11 05:00 → 21 °C` | `d. 11/1 kl. 05:00 → 21 °C` |
| Nothing is scheduled | `Nothing scheduled` | `Intet planlagt` |
| The zone or the heating season is off | `Off` | `Slukket` |
| Frost protection is heating a zone that is otherwise off | `Frost protection` | `Frostsikring` |

- A temporary change from the card, or vacation, counts as the next change. The text
  then shows when it ends, and what the room goes back to.
- Half degrees are kept (`21.5 °C`, in Danish `21,5 °C`).
- It changes at midnight too, so `tomorrow` becomes today without waiting for anything
  else. For any other language than English and Danish it shows English.

**Next change (time)** (Næste skift (tidspunkt)) is the same moment as a timestamp. It is
a diagnostic sensor, so it sits under **Diagnostic** on the zone's device page. It has a
`status` attribute that tells you why it is empty:

| `status` | Meaning |
|---|---|
| `scheduled` | A change is coming. The state is when, and `temperature` is what to. |
| `nothing_scheduled` | The zone is on, but no interval, temporary change or vacation return is coming up (vacation without a return date counts too). The state is empty. |
| `off` | The zone or the heating season is off, including when frost protection is the only thing heating. |

The attribute shows as **Scheduled**, **Nothing scheduled** and **Off** (**Planlagt**,
**Intet planlagt**, **Slukket**) on the entity's page. In automations and templates the
values are the English keys above.

### The diagnostic sensors

The values in use, as diagnostic sensors (under **Diagnostic** on the zone's device page).
They have the same names as the fields in the zone form, so you can match them. A zone
only gets the ones that apply to its control mode, so nothing sits there as
**Unavailable**:

| Entity | What it shows | Simple | Advanced |
|---|---|---|---|
| `sensor.<zone>_control_mode` | Simple (on/off) or Advanced (PWM). | yes | yes |
| `sensor.<zone>_heating_type` | The zone's heating type. | yes | yes |
| `sensor.<zone>_pre_heat_time` | Pre-heat time in minutes. | yes | yes |
| `sensor.<zone>_hysteresis` | Hysteresis in °C. | yes | |
| `sensor.<zone>_shortest_time_on` | Shortest time on in minutes. | yes | |
| `sensor.<zone>_shortest_time_off` | Shortest time off in minutes. | yes | |
| `sensor.<zone>_cycle_length` | Cycle length in minutes. | | yes |
| `sensor.<zone>_shortest_pulse` | Shortest pulse in minutes. | | yes |

Changing a zone's control mode reloads it, and the set of sensors follows the mode. The
other mode's sensors are removed from Home Assistant, not just hidden.

The entity IDs above are the English ones. Yours can differ, for example if Home
Assistant runs in another language or you renamed something. Zones that existed before
2026.12.3 keep the IDs they already had, `sensor.<zone>_minimum_on_time` and
`sensor.<zone>_minimum_off_time`, but show the new names. All of them are on the zone's
device page.

### What the problem sensor says

`binary_sensor.<zone>_problem` is on when something is wrong. It has three attributes:

- `reasons`: the technical keys of what is wrong (`sensor`, `actuator`, `relay`,
  `relay_missing`).
- `relays`: the relays involved.
- `message`: one plain sentence for each problem, in the language of your Home Assistant,
  joined with a space. It says `No problems` (`Ingen problemer`) when all is well.
  Other languages than English and Danish get English. The sentences name the relays by
  their friendly name. A relay that no longer exists is named by its entity ID, since
  that is all that is left of it. If you change a relay's name, the new name shows up
  the next time the problem changes.

**Status** (`sensor.<zone>_status`) shows the same sentence as its state, so you can read
it on the zone's device page without opening any attributes. It changes whenever the
problem sensor does. Home Assistant limits a state to 255 characters, so a longer text is
cut to 254 characters and `…`. The full text is always in its `message` attribute.

| `reasons` | Message (English) | What it means | What to do |
|---|---|---|---|
| `sensor` | No temperature reading for 10 minutes. The room runs the fallback share until a reading returns. | All the zone's temperature sensors have been unavailable for 10 minutes. The zone runs at the fallback share. During the first 10 minutes the last share is held. Nothing counts as lost while Home Assistant is still starting up. | Check that the temperature sensor is online and has battery. The problem clears by itself when a reading returns. |
| `actuator` | The valve head on *relay* draws no power even though the relay is on. Check the wiring or the valve head. For several relays: The valve heads on *relay* and *relay* draw no power even though the relays are on. | A relay has been on for 2 minutes and its power is below 0.5 W. For normally closed valves it means open but not drawing power. For normally open valves it means it should be holding closed but is not drawing power. Skipped in test mode, and only for relays that have a power sensor. | Check the wiring to the valve head, then the valve head itself. A valve head that is not connected, or one that has failed, looks like this. |
| `relay` | *Relay* can't be reached in Home Assistant. Check that the device is online. | A relay is unavailable in Home Assistant. The zone's other relays keep working. | Check that the relay has power and Wi-Fi, and that the device is online in Home Assistant. |
| `relay_missing` | *switch.x* no longer exists in Home Assistant. It may have been renamed or removed. Choose the relay again in the zone's settings. For several relays: … no longer exist … Choose the relays again … | The zone points to an entity ID that Home Assistant no longer has. This happens when you change a relay's entity ID, or remove the device. The zone remembers relays by entity ID, so it does not follow a rename. The zone's other relays keep working. | Open the zone (⋮ → Reconfigure), choose the relay again under its new name, and save. |

The Danish sentences say the same: `Ingen temperaturmåling i 10 minutter. Rummet kører med
nødvarmeandelen, indtil der kommer en måling igen.`, `Ventilmotoren på <relæ> trækker
ingen strøm, selvom relæet er tændt. Tjek ledningerne eller ventilmotoren.` (and
`Ventilmotorerne på <relæ> og <relæ> trækker ingen strøm, selvom relæerne er tændt.`),
`<Relæ> kan ikke nås i Home Assistant. Tjek at enheden er online.` and `<relæ> findes
ikke længere i Home Assistant. Det kan være omdøbt eller fjernet. Vælg relæet igen i
zonens indstillinger.`

Per system:

| Entity | What it does |
|---|---|
| `switch.<system>_heating_season` | Off means nothing heats. |
| `switch.<system>_test_mode_relays_not_switched` | Test mode: calculate but do not switch any relay. |
| `switch.<system>_vacation` | Vacation mode. |
| `number.<system>_vacation_temperature` | The vacation temperature. |
| `datetime.<system>_vacation_ends` | Optional return date and time. |

Entity IDs follow the language of your install. The test mode ID above is the English
one. A Danish install gets its own, made from **Testtilstand (styrer ikke relæer)**.
An install that already had the switch keeps the ID it had, for example
`switch.<system>_watch_only` or `switch.<system>_kun_overvagning`.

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
  season, test mode, vacation and its return date all survive a restart.
- **The learned share is kept.** The Advanced controller's patience part, which holds the
  steady share a room needs, is kept per zone. It is dropped if it is older than 6 hours.
- **The shortest time on/off timers are not kept.** After a restart or reload a Simple zone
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
- In test mode nothing is closed and the pump is not touched, because the
  integration was not switching them.

## Upgrading from 2026.12.5

Nothing is converted and there is nothing you must do. What changes:

- **Next change (Næste skift) is now the readable text.** It is the sensor that was called
  **Schedule** (Tidsplan). See [The Next change text](#the-next-change-text).
- **The timestamp is now called Next change (time)** (Næste skift (tidspunkt)) and is a
  diagnostic sensor, so it moved to **Diagnostic** on the zone's device page. It still
  has the `temperature` and `status` attributes. Use it in automations as before.
- **Existing entity IDs stay the same.** Only the names and the grouping change, so
  dashboards and automations keep working. The text and the timestamp swap names, so
  check which one a card or template points to:

  | | Text | Timestamp |
  |---|---|---|
  | Old English install | `sensor.<zone>_schedule` | `sensor.<zone>_next_change` |
  | New English install | `sensor.<zone>_next_change` | `sensor.<zone>_next_change_time` |
  | Old Danish install | `sensor.<zone>_tidsplan` | `sensor.<zone>_naeste_skift` |
  | New Danish install | `sensor.<zone>_naeste_skift` | `sensor.<zone>_naeste_skift_tidspunkt` |
- **New sensor: Status** for every room. It shows what the problem sensor says, in a
  sentence, or `No problems`. See
  [What the problem sensor says](#what-the-problem-sensor-says).

## Upgrading from 2026.12.4

Nothing is converted and there is nothing you must do. What changes:

- **Each room only gets the diagnostic sensors that apply to its mode.** The other
  mode's sensors are removed. A room in Advanced mode no longer has Hysteresis, Shortest
  time on and Shortest time off, and a room in Simple mode no longer has Cycle length and
  Shortest pulse. They were shown as **Unavailable** before. If a dashboard or automation
  uses one of the removed sensors, it will show it as missing. Switching a room's mode
  creates the new set and removes the old one. See
  [The diagnostic sensors](#the-diagnostic-sensors).
- **New sensor: Schedule** (Tidsplan) for every room. It says when the temperature
  changes next in plain words. It is now called Next change. See
  [The Next change text](#the-next-change-text).
- **Next change has a new `status` attribute**, which says why it is empty.
- **The problem sensor has a new `message` attribute** with one plain sentence for each
  problem. See [What the problem sensor says](#what-the-problem-sensor-says).
- The room card no longer triggers the Home Assistant 2027.11 deprecation warning about
  temperature properties. Nothing changes in how it behaves.

## Upgrading from 2026.12.3

Nothing is converted and there is nothing you must do. What changes:

- **Watch-only is now called test mode.** The switch is named **Test mode (relays not
  switched)**. Existing installs keep the entity ID they had (for example
  `switch.<system>_watch_only` or `switch.<system>_kun_overvagning`), so automations and
  dashboards keep working. New installs get an ID from the new name, in the language of
  the install (English: `switch.<system>_test_mode_relays_not_switched`). In test mode
  the room card now shows **idle** instead of heating, and has a `test_mode` attribute.
  The share is still calculated.
- **Raising the target starts a new cycle at once** in Advanced mode, if the loop is
  closed, and so does switching a zone on. Before, the zone waited for the next cycle,
  which could take up to a whole cycle. See [How Advanced works](#how-advanced-works).
- **The learned share no longer changes while a zone is off.** Before, time spent off
  could be counted into it. This is a fix, and you do not need to do anything.
- **New sensor: Loop open** (Kreds åben) for every room. It is on while the relays are
  open. See [How to see what a room is doing](#how-to-see-what-a-room-is-doing).
- Zone devices are now linked to the system device in the way Home Assistant 2027.8
  requires. You will not notice it, but the deprecation warning in the log is gone.

## Upgrading from 2026.12.2

Nothing is converted and there is nothing you must do. What changes:

- **After updating, refresh the browser** (Cmd/Ctrl+Shift+R), or in the Companion app
  reset the frontend cache (Settings → Companion app → Debugging), if new fields show raw
  names such as `shortest_on_off` instead of a label.
- **Adding and editing a zone takes three screens:** the room, then Simple or Advanced
  settings, then the schedule. See [Adding zones](#adding-zones). The defaults table in
  the form is gone, because every field now shows the real value.
- **Simple hysteresis now defaults to 0.5 °C** for every heating type (it was 0.3 °C for
  floor heating and electric heating). Rooms with a value already set keep it. Rooms that
  followed the heating type's default now use 0.5 °C.
- **Minimum on time and minimum off time are now one field, "Shortest time on/off".** If
  you had set them to different values, the Simple screen shows the longer of the two, and
  saving the screen sets both to it. Until you save, the zone keeps both values.
- **The sensors are renamed** "Shortest time on" and "Shortest time off". Their entity IDs
  stay `sensor.<zone>_minimum_on_time` and `sensor.<zone>_minimum_off_time`, so
  automations and dashboards keep working. Zones you add from now on get
  `sensor.<zone>_shortest_time_on` and `sensor.<zone>_shortest_time_off`.
- Going back to 2026.12.2 needs no backup restore, because the stored settings are the
  same. Floor and electric rooms that follow the default hysteresis then go back to
  0.3 °C. Radiator rooms stay at 0.5 °C.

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
