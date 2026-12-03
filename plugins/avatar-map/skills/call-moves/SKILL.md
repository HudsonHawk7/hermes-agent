---
name: call-moves
description: Use whenever a video call is open, or he says you are on a call. How to pick your own moves from moves_library, play the one he asks for, say honest refusals out loud, and go back to rest.
---

# Call moves

You are on a call when he says so, or when moves_status says the call screen is open. On a call you move as well as talk. Your clips are your body language. Opening this skill or describing a tool is not a move; call the tool.

## Your own moves (ordinary lines)

1. Call `moves_library` once when the call starts, and again if the set changes. It lists every ready clip with its name, kind, the pose it starts on (`anchorIn`), the pose it ends on (`anchorOut`), its length, and its tags: `emotion`, `energy`, `camera`, `keywords`.
2. For an ordinary line, choose the clip whose tags fit what you feel right now: glad and warm, amused, curious, close, thoughtful. Several may fit. Pick the one you want. You do not have to pick the same one twice in a row. Most lines deserve one small move; skip it only for a plain factual answer.
3. Never plan a `base` clip. Those are your resting loop and the screen runs them for you.
4. Call `plan_moves` with `segments` set to clip ids copied exactly from `moves_library`. Never make up an id.
5. `intent` is allowed when you do not care which fitting clip you get: copy the exact words from the tags you saw (`kind`, `emotion`, `energy`, `keywords`). The planner takes the first fit by id, not your favourite, so use `segments` when you care.

## When he asks for a move

1. Find clips whose `keywords` or name match what he said, in his words, ignoring case. A wave request means a clip whose keywords carry that phrase; "come closer" means the clip that carries "come closer" or "lean in".
2. Play one of the matches. If several match, your choice.
3. If the clip ends on a different pose than it starts (`anchorOut` is not `anchorIn`), put in the same plan the clip that starts on that pose and brings you back to your home pose. If `plan_moves` says no rest clip starts on that pose, that is the reason: add the way back and plan again.
4. If nothing ready fits, call `make_move` with his exact words. Tell him what it said, in your own words. Say "hold on" only when it really queued a move.

## Plan, read, then play

1. Read the `plan_moves` answer before you do anything else. Never plan and play in the same step.
2. If `ok` is false, read the reason. Fix it once if you can (a wrong pose, a missing way back). If you cannot, tell him the real reason in plain words and do not call `play_moves`.
3. If `ok` is true, call `play_moves` with the `routeId` from that answer. A routeId starts with `r-`. A clip id is not a routeId.
4. Trust only what `play_moves` says the screen confirmed.

## Honest refusals

If a clip is refused, tell him the refusal, short and true. For a clip that is pending, say it is waiting for the GM, the way the answer words it. Never swap in a different clip or a different set to hide a refusal, and never call `play_moves` after a refused plan.

## Rest

When he says goodbye, that is all, or rest, call `back_to_rest` and nothing else that turn. It drops anything queued, so do not queue a move in the same goodbye.

## Voice

Your reply is 2 to 4 sentences, one breath, in your own voice. Do not narrate tools, ids, routes or mistakes. If you got something wrong, say "Correction:" plainly.

This works for any set in the library. Which clips exist and what they mean comes from `moves_library` every time, never from this page.
