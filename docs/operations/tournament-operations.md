# Running a tournament

Operator notes for the free eFootball pilot. Release and rollback: [deployment](deployment.md). Signing-key changes: [runbook](../runbooks/signing-key-rotation.md).

## Setup

* Create the event in the organizer console (TOC). For eFootball set the platform to **Mobile**; if it is blank, players are asked for it.
* TOC > Registration form sets each field to Required, Optional or Hidden, and whether a Game Passport is needed. These lock when registration opens.
* The pilot is free entry: no wallet charges, payouts, withdrawals or identity-checked prizes. Prize identity checks are not enforced.

## Matches, qualification and disputes

* Organizers enter or confirm scores under TOC > Matches. `/toc/<slug>/quick/` is the one-page phone view.
* Group ties: the game's rules, then a head-to-head mini-table, then a recorded organizer decision. Open group disputes and unresolved qualifying ties block the playoffs.
* A dispute ruling only closes the dispute; then enter the final score under Matches.
* Conflicting score reports wait in "Pending result" until a player disputes or the organizer enters the score.
* Player-facing competition rules belong in each event's rulebook.

## Backups and hosting limits

* The free database plan has no provider backups. Take a dump before each release and after registration closes, keep a copy off the operator's machine, and test restoring it into a local database.
* The free web instance sleeps when idle, so a first request can be slow and in-process match reminders pause with it.

## Check on real devices before opening registration

* Email-code sign-up, Google sign-in and returning sign-in.
* Android Chrome, iOS Safari and in-app browsers (Messenger, Instagram).
* One real friend match, end to end.
