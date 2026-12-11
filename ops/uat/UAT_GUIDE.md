# OwnLobby owner rehearsal (UAT)

Everything here is synthetic and lives only on this laptop. Nothing touches production. You are the tester: nobody has
been registered for you. Automated browser runs were done by the developer; **you** confirm it on real devices.

## Start (once)
1. Double-click `ops\uat\UAT-Start.bat` (first run takes a few minutes). Nine browser windows open: one organizer and
   eight players, each with its own sign-in (separate profiles). A console opens at http://localhost:8765/__uat__/
2. Phones: join the same Wi-Fi, open the "Phone console" address shown in the start window, enter the access key
   (any user name). If Windows asks about the firewall, allow **Private** networks.
3. Sign-in codes are not emailed. Open **Sign-in codes (inbox)** on the console; it shows each code in big digits.
4. Logins and the access key: `CREDENTIALS.md` in this folder. Players 1-4 already have accounts, 5-8 are new.
5. Repeat the whole rehearsal any time with `UAT-Reset.bat` (empties everything, starts clean).

### Review the organizer workspace on Windows

From the checkout for this PR, start Docker Desktop and run the commands below in PowerShell. Create the virtual environment and install the project requirements if the checkout does not already have them.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -NoProfile -ExecutionPolicy Bypass -File .\ops\uat\uat.ps1 start -NoBrowser
```

Open [the local UAT console](http://localhost:8765/__uat__/). Use any username and the access key in `Documents\CommunityLaunch\uat\access_key.txt` as the password. Choose **Sign in as** next to Organizer, then open `http://localhost:8765/toc/uat-solo-cup/`. Use the sidebar to review Participants, Competition, Rewards, Communication and Settings. Open **Quick Operations** from Overview. The settings editor is under **Settings and reporting → Settings → Payment Methods**. The private note is under **Registration → Payments**. MVP and other awards are under **Rewards → Prize setup → Special awards**.

## A. Solo cup (8 players) - "UAT Solo Cup"
1. In the **player 5** window you are signed out. Enter `uat-player5@example.test`, Send code, type the code from the
   inbox. Expected: you land on "Your eFootball ID". Enter ID `UATP-000-000-005`, name `UAT Player 5`, tick the rules,
   Join. Expected: "Registered" (fresh signup, then Quick Join).
2. Player 1 (existing account): console > People > Sign in as Player 1, open the Solo cup join link. Expected: the same
   flow with no sign-up step. Join with ID `UATP-000-000-001`.
3. Try joining twice (reload or press Join again) and join with a second window. Expected: still one entry, "You're in".
4. Register players 2, 3, 4, 6, 7, 8 (IDs `UATP-000-000-00N`). Use phones for at least two of them.
5. Organizer window > Quick Ops (`/toc/uat-solo-cup/quick/`). Expected: "8 to approve". Tap **Approve all**, then
   **Close registration**. The tournament goes live because its start time is already past.
6. **Draw, pairs, results**. Setup: try Pools of 8 (one pool) and, before drawing, Pools of 4 (two pools and a final).
   Tap **Draw pools**. Expected: pools listed, recorded and frozen.
7. In the real game you would create each Custom Tournament and note the pairs. Here, type any ID/password in
   **Save room**, then **In-game pairs**: pick who plays whom and Save. Expected: matches appear below.
8. Enter results (scores; if level, the penalty score). Attach a screenshot on one. Open it again and Correct a result
   before the next round. Expected: later rounds fill in as winners are known.
9. Finish the final. Expected: a Champion banner in Quick Ops, the tournament shows Completed, and **Messenger posts**
   has a champion message to copy.
10. Open a player's profile (`/@uat_player1/`) and the leaderboard. Expected: matches, wins and history match what you
    entered.

## B. Duo cup (4 pairs) - "UAT Duo Cup"
1. Player 1 opens the Duo join link, fills the ID, chooses **I have a partner**, Continue. Expected: a link to send.
2. Open that link as Player 2 in another profile (signed out is fine: sign in by code, then add the ID). Expected: "UAT
   Player 1 & UAT Player 2" and one seat used (1/4 pairs).
3. Do the same for players 5 & 6 and 7 & 8 (partner links), and let players 3 and 4 each choose **I need a partner**.
4. Organizer > Draw, pairs, results > **Duo pairs**: pick 3 and 4, Make the pair. Then run the same steps as the Solo
   cup (approve, close, draw with pools of 4, pairs, results).
5. Expected: every pair shows as "A & B"; both partners see their match on their Play page; both get history and
   stats; a partner cannot also join alone.

## C. Other ways in and out
- **Standard form**: on the tournament page choose the OwnLobby form as another way to register.
- **Google Form**: Quick Ops > Import responses. Upload `google-form-responses.csv` (in this folder), review the
  preview, confirm. Expected: two new players, one flagged for a bad ID.
- **Admin Add player**: `/admin/players/add/` (signed in as the organizer).
- **Create and publish**: `/tournaments/create/`, then Quick Ops > Publish. Or use **UAT Draft Cup** (Draft).
- **Duplicate prevention**: register the same player through two different methods. Expected: only one entry.

## D. Tournament release candidate

1. Open the local UAT console as Organizer and select **OwnLobby Evening Cup**. Review Overview, Participants, Brackets, Matches, Schedule, Announcements, Prize setup and Settings. Use light and dark Windows appearance with OwnLobby set to follow the system, or open the existing review preview in Edge with the matching appearance preference.
2. Create an eFootball Solo draft. In **Details** and **Rules**, add a heading, a list and a link. Paste a paragraph with some formatting. In **Schedule & payment**, turn off **Require participant check-in** if rehearsing the no-check-in path.
3. Open **Settings** in the draft workspace. Edit the description and **Rules & Terms**, then save and reload. Use **Preview event** and verify that the formatting reads correctly at desktop and phone widths.
4. Use **Change stage** to publish only the synthetic draft in UAT. Open its public page as a signed-out visitor and confirm the platform, prizes, rulebook and registration action. Follow the solo rehearsal above to verify match setup, scoring and champion display.

## What this does NOT test
Real Google sign-in, real email delivery, real eFootball Custom Tournament and Friend Match behavior, and Messenger or
Instagram in-app browsers need a real phone and real accounts. Test those separately and tell the developer.

## If something looks wrong
Write down the page, what you did and what you expected. Reset (`UAT-Reset.bat`) and try again to see if it repeats.
