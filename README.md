# Detroit: Become Human relay co-op

A vibecoded Coop "MOD" for Detroit: Become Human Each player owns characters
(by default Player 1 plays Markus and Kara, Player 2 plays Connor). Only the players controller inputs 
whose character is on screen gets through to the game.

Works with two Xbox controllers, two PlayStation controllers, or one of each.

![The app window](docs/screenshot.png)

This is an unofficial fan-made tool. It is not affiliated with or endorsed by Quantic
Dream. You need your own copy of the game (Steam version, Windows 10 or 11).

## How it works

1. The tool reads both real controllers.
2. HidHide hides the real controllers from the game.
3. The game sees a virtual controller instead (ViGEmBus). The tool forwards the
   input of whoever is in control, plus rumble back to that player.
4. The tool reads the game's own "who is being played" flags from the running game and
   hands control to that character's owner as soon as they change.
5. As a fallback it also watches the game's save folder.

Nothing is injected into the game, nothing is written to it and no game file is changed.
The game's memory is only read.

## One-time setup

Both players sit at one PC. That PC needs two free drivers by Nefarius:

- **ViGEmBus** (the virtual controller): https://github.com/nefarius/ViGEmBus/releases
- **HidHide** (hides the real controllers from the game): https://github.com/nefarius/HidHide/releases

Install both and restart Windows once. Then get the tool in one of two ways.

**The packaged app (no Python needed).** Unpack the `Relay Co-op` folder anywhere and
start `Relay Co-op.exe`. Keep the whole folder together. Settings, the log and your
character pictures live in that same folder, so it can be moved or copied as it is.
Windows may ask whether to run an app from an unknown publisher the first time.

**From source.** Install Python 3.10 or newer, then double-click `setup.bat`.
To make the packaged app yourself, double-click `build.bat`; the result is the folder
`dist\Relay Co-op`.

## Playing

1. Close DSX. It uses the same drivers and would get in the way.
2. Connect both controllers.
3. Start `Relay Co-op.exe` (from source: double-click `Relay Co-op.bat`). The app
   window opens.
4. Set who plays whom on the three character cards, then press START (with the mouse,
   or the Menu / Options button on a controller).
5. Each player presses A (Xbox) or Cross (PlayStation) when their panel asks for it.
6. The game starts through Steam and the app window minimises itself. If the game is
   running already, nothing is started. Switch **Start the game too** off to start it
   yourself.
7. When you are done, press STOP or close the window. It puts HidHide back the way it was.

At the start both controllers work (shared control), so either of you can use the menus.
Once a chapter is loaded the tool hands control over automatically.

### The app window

The window and the overlays are drawn in the style of the game's own menus: a pale
faceted background, thin and bold type, blue bars that end in a strip of triangles, and
corner brackets around whatever is selected. The status is under the title, top left.

- **Characters:** each card has three choices: Player 1, ASK, Player 2. Changes apply at
  once, also in the middle of a game. The character on screen is marked ON SCREEN.
- **Players:** name and colour. The colour is used in the overlays and on a DualSense
  light bar.
- **New playthrough:** sets all three characters to ASK.
- **Overlay: top right:** the screen corner the overlays appear in. Each press moves
  them to the next corner and shows a preview there.
- **Preview handover / Preview choice:** shows the overlays without the game.

### Using a controller in the app window

Any connected controller steers the window while it is in front. The marked item sits in
corner brackets, and the button hints at the bottom right show the symbols of the
controller you used last (Cross and Circle, or A and B):

| Button | Does |
|---|---|
| D-pad or left stick | Move the marker |
| A / Cross | Change the marked item: a character goes Player 1, ASK, Player 2; a player gets the next colour; a switch flips; a button is pressed |
| B / Circle | Jump to START |
| Menu / Options | START or STOP. While controllers are being chosen it cancels. |

Player names need the keyboard. While the engine runs and the app window is in front,
the controllers steer the window and nothing reaches the game; click into the game (or
let the app minimise itself) and they play again.

### Character pictures

No pictures come with the tool; each character gets a drawn stand-in. To add your own,
put one picture per character into the `portraits` folder: `connor`, `kara` and `markus`
(`.png`, `.jpg`, `.jpeg` or `.bmp`). A picture is picked up within a few seconds and
appears on the character cards and in the overlays. It is cut to fill its space around
the upper middle, so the face should be there; a square picture works best.

Quantic Dream publishes official screenshots on its media page (quanticdream.com). Those
pictures belong to Quantic Dream; use them for yourself only.

### Overlays

Both are small cards in one corner of the screen (top right unless you change it).

They look like the game's objective prompts: a white plate, dark rows under it, and the
character's picture in brackets.

- **Handover card:** appears whenever control changes hands and shows the character's
  picture and name ("NOW PLAYING KARA") and the player who takes over.
- **New character:** when a character set to ASK appears, a card asks who plays them.
  Hold A or Cross until your row is full. The choice is saved, so the question comes
  once per playthrough. While the card is open neither controller reaches the game. The
  game does not pause. The card counts down ("SHARED IN 00:14"); if nobody chooses within
  20 seconds, both players share that character and the question comes back at their next
  appearance.

The overlays are ordinary always-on-top windows. They need the game to run in a
borderless or windowed display mode; a game in exclusive fullscreen covers them.

### Without the app window

`start-coop.bat` runs the same engine in a console window, without overlays. Characters
set to ASK are then chosen the same way, announced by a rumble instead of a panel.

| Action | How |
|---|---|
| Take control | Hold both stick clicks (L3 + R3) for half a second |
| Give control back to both | The player in control holds L3 + R3 again |
| Cycle Player 1 / Player 2 / shared | F9 on the keyboard |

A handover is announced with a short rumble on the controller that gets control.
A DualSense also shows it with its light bar: bright when in control, dim when not.

## Settings (`config.json`)

| Setting | Meaning |
|---|---|
| `players` | Name, characters and light bar colour of each player. |
| `virtual_pad` | `auto`: an Xbox pad appears to the game as an Xbox 360 pad, a PlayStation pad as a PS4 pad (with touchpad and motion). `x360` or `ds4` forces one type for both players. |
| `hide_controllers` | Hide the real controllers with HidHide while the tool runs. |
| `switch_hotkey` | Keyboard key that cycles control (`F1`..`F24`, or `none`). |
| `switch_combo` | Controller buttons that take or release control. |
| `handoff_rumble_ms` | Length of the handover rumble; `0` turns it off. |
| `lightbar` | `player`: player colour. `game`: the colour the game asks for. |
| `ask_new_characters` | Ask on screen who plays a character that belongs to nobody. Off: both share it. |
| `claim_hold_ms` | How long A or Cross must be held to take a new character. |
| `claim_timeout_s` | How long the question stays before both players share the character. |
| `overlay.enabled`, `overlay.seconds` | Show the overlays, and how long the handover card stays. |
| `overlay.corner` | `top-right`, `top-left`, `bottom-right` or `bottom-left`. |
| `overlay.size` | Size of the overlays; `1.0` is normal, `1.3` is 30 % larger. |
| `launch_game` | START in the app window also starts the game through Steam. |
| `live_detection` | Automatic switching by reading the active character from the running game. |
| `save_watcher.enabled` | Automatic switching from the game's saves (fallback). |
| `save_watcher.chapter_start_hint` | Also switch when a new chapter starts. |

## Other commands

Run these from this folder with `.venv\Scripts\python.exe -m detroit_coop <command>`
(packaged app: `relay-coop-cli.exe <command>` in the app's folder):

| Command | What it does |
|---|---|
| `app` | Opens the app window (what `Relay Co-op.bat` does). |
| `run` | Runs the engine in a console window (what `start-coop.bat` does). |
| `selftest` | Tests everything that can be tested without the game and real controllers. |
| `list` | Shows the controllers the tool can read and what HidHide is hiding. |
| `live` | Shows the active character as the running game reports it, updating on every change. |
| `saves` | Shows, for every checkpoint on disk, who plays next and how that was decided. |
| `unhide` | Puts HidHide back after a crash. The tool also does this by itself on its next start. |

## How the character is detected

The game has three flags of its own: `GM PlayerIsConnor`, `GM PlayerIsKara` and
`GM PlayerIsMarkus`. Exactly one of them is set.

**Live (main method).** A helper process finds these three flags in the running game's
memory and checks them ten times a second. The flags move when the game loads a new
part, so the helper keeps verifying them and searches again when they are gone; the
log then says "The game is loading". While the flags are being read, saves are ignored.

**Saves (fallback).** Used when the live reading is not available. The game only
writes checkpoints when a chapter is played with saving switched on.
The game saves at the moment one section ends and the next begins. At that moment the
flags in the save still describe the section that just ended, while the name of the
checkpoint describes the one that starts. So the tool decides in this order:

1. A character in the checkpoint name ("04A MARKUS WAR HORROR") wins.
2. Otherwise the flag, if the save was made during gameplay.
3. Otherwise the chapter's character ("05K ..." is a Kara chapter).
4. Otherwise the flag as a guess, which is only used while control is still shared.

Limits of the save method: the tool only learns about a change when the game saves.
The live method does not have this limit.

## If something does not work

- **The game does not react to an Xbox controller.** The hidden real pads still occupy
  the first controller slots. Set `"virtual_pad": "ds4"`; the View button then acts as
  the touchpad click.
- **Both players can still control the game.** Hiding did not work. Run `list` while the
  tool is running and check that your controllers are marked hidden. Start the game after the tool.
- **The game behaves oddly with one Xbox and one PlayStation pad.** In `auto` mode it sees
  two virtual pads at once. Set `"virtual_pad": "x360"` or `"ds4"` so it sees one.
- **Controllers stay invisible to everything after a crash.** Run `unhide`.
- **The app says CONTROLLERS NOT HIDDEN FROM THE GAME.** HidHide could not be used, so the
  game also sees the real controllers and may take every press twice. The reason is in
  `coop.log`. The usual one is that HidHide's own configuration window is open: only one
  program can talk to HidHide at a time. Close it, then press STOP and START.
