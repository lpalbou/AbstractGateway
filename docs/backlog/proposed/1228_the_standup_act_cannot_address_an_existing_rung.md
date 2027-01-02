# 1228 — The stand-up act cannot address an existing rung

**State:** proposed · **Owner:** gateway · **Size:** S
**Born:** 2027-01-02, from the landing-3 adversarial review of the swarm-lead
app (backlog 1223).

## The gap

The Swarm tab's Stand up act only CREATES rungs: every named rung becomes a
`POST /city/rungs` step, so re-using an existing room stops the whole run at
the duplicate's 409 ("A rung with that key already stands.") before the
charter, asks or seats land. The form says "rungs to create", so the refusal
is honest — but an operator who wants to seat one more agent into a standing
room, or re-post a charter, meets a surprising dead end and has no page-side
way to do it (the doors themselves accept it fine: charter/asks/seats take
any rung key the lead owns).

## The exit

Either (a) the stand-up form treats a 409 on a rung create as "already
stands — continue" when the operator says so (an explicit checkbox, never a
silent skip: a typo'd name must still stop the run), or (b) a small third
act ("Into an existing room…") that takes a room key and offers
charter/asks/seats only. Both keep the one-door-call-per-step law and the
stop-on-refusal honesty; the gate is the existing executor gate extended
with the chosen path.
