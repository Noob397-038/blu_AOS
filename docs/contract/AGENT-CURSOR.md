# Agent cursor (contract 1.1)

How an agent takes the mouse in Blu AOS. An agent is Blu (its work on the screen, e.g. joining a Google Meet in the
Browser) or an app that has the `cursor` access (APP-PACKAGE.md). The person always wins: the mouse is theirs, lent.

## What the person sees

- **The agent's own cursor.** An agent never moves the person's pointer. Blu AOS gives it a pointer of its own (an X
  input master device), drawn as Blu AOS's agent cursor with a small label at its lower-right corner naming the agent
  ("Blu", "Blu Docs"). The person's pointer stays where they left it. One agent at a time works on the screen.
- **The card.** The moment the person moves their mouse (more than 4 px), clicks, or types while an agent's cursor is
  working on the screen, the agent is paused (no input of its is delivered after that) and a card appears beside the
  agent's label: "**Blu** is using the mouse: *Joining the 10:30 meeting*", with three choices:

| Choice | What happens |
|---|---|
| **Run in background** | The agent goes on out of sight, on its own hidden desk (a screen the person does not see, the same size as the main one). Its cursor leaves the person's screen; the screen is the person's alone. |
| **Pause 5 min** | The agent waits 5 minutes, then its cursor comes back where it was and it goes on (the card comes again if the person is still busy). |
| **Give mouse back** | The agent stops using the mouse; its session ends. It may not ask again for 5 minutes unless the person asks it to. |

  With no answer the agent stays paused and the card stays; the person can go on working. An agent that cannot work
  out of sight (`can_background: false`) shows "Run in background" greyed, with "*Blu Docs* can only work on screen".
- **The long press.** While any agent is in the background or paused, holding the **right mouse button** for 0.6 s
  (moving less than 8 px) opens "Agents at work" instead of a right click: each agent's name, where it is (on the
  screen, in the background, paused until 10:35), the window it works in, and what it is doing now, with **Show**
  (back on the screen), **Pause 5 min** and **Stop** (= give mouse back). The window under the pointer gets nothing of
  a long press. A shorter right press, or one that moves 8 px or more, is an ordinary right click, given to the window
  under the pointer when the button is let go (so, while an agent is at work, a right drag is a right click where it
  ends). With no agent at work, the right button is never touched.

## Messages

Over the SDK socket for an app (APP-SDK.md), over Blu's link for Blu (blu-agent-framework `docs/LINK.md`): the same types
and fields. Coordinates are pixels of the desk the agent is on, from its top-left corner.

Agent → Blu AOS:

| type | fields | answer |
|---|---|---|
| `cursor-take` | `id`, `why` (what it will do, ≤ 120 chars), `can_background` (bool) | `cursor-granted`, or `error` |
| `cursor-move` | `session`, `x`, `y` | `ok` |
| `cursor-click` | `session`, `button` ("left"/"right"/"middle"), `count` (1 or 2) | `ok` |
| `cursor-drag` | `session`, `from` [x, y], `to` [x, y] | `ok` |
| `cursor-scroll` | `session`, `dx`, `dy` (lines) | `ok` |
| `cursor-type` | `session`, `text` | `ok` |
| `cursor-key` | `session`, `keys` (e.g. "ctrl+s", "Return") | `ok` |
| `cursor-status` | `session`, `text` (what it is doing now, ≤ 120 chars) | `ok` |
| `cursor-release` | `session` | (the session ends) |

Each input message carries an `id` too, and is answered `ok` or `error`; at most 60 a second.

Blu AOS → agent:

| type | fields | when |
|---|---|---|
| `cursor-granted` | `re`, `session`, `desk` ("screen"), `screens` ([{x, y, w, h, primary}]) | the take is allowed |
| `cursor-paused` | `session`, `reason` ("person"/"pause"), `until` (time or null) | the person moved (card waiting: `until` null), or chose Pause 5 min |
| `cursor-resumed` | `session`, `desk` ("screen"/"background"), `display` (the hidden desk's X display, background only), `screens` | the pause ended, or the person chose Run in background / Show |
| `cursor-revoked` | `session`, `reason` ("person"/"stopped"/"quit") | Give mouse back, Stop, or the app quit |

Input sent while paused is answered `{"type": "error", "re": "…", "code": "paused"}`; after revoke, `revoked`.
`cursor-take` fails with `not-granted` (no `cursor` access, or the person said no the first time),
`busy` (another agent is on the screen; `holder` names it) or `refused-recently` (given back under 5 minutes ago).

```json
{"type": "cursor-take", "id": "t1", "why": "Joining the 10:30 meeting", "can_background": true}
{"type": "cursor-granted", "re": "t1", "session": "s-7", "desk": "screen",
 "screens": [{"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": true}]}
{"type": "cursor-paused", "session": "s-7", "reason": "person", "until": null}
{"type": "cursor-resumed", "session": "s-7", "desk": "background", "display": ":21",
 "screens": [{"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": true}]}
```

## Running in the background

On `cursor-resumed` with `desk: "background"` the agent goes on on the hidden desk `display`: Blu moves its Browser
page there itself; an app opens the window it works in on that display (`bluaos_app.desk(display)` does it for a Qt
window) and goes on sending input with the same `session`. When the person presses Show, `cursor-resumed` comes with
`desk: "screen"`, and the window comes back. Blu AOS records every session (agent, why, start, end, choices) in its
log; nothing the agent typed is recorded.
