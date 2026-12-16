# Telegram

Tells you on your phone when a lead needs you or a member has answered, through a Telegram bot of your own, each team in a topic of its own.
Nothing you or anybody else writes to the bot reaches coteam, in a topic or outside one. Off until you switch it on on the Plugins page.

**This code runs with full rights**, as you. Only turn on code you trust. This one ships with coteam.

## A topic for each team

In your private chat with the bot, each team's messages go to a topic named after the team (no group is needed). To do that, the program changes
one setting of your bot, **topics in private chats**, to on when it starts, and then makes a topic at a team's first message and renames it
when the team is renamed (at its next message). It changes nothing else in Telegram.

- Inside a topic a message starts with the member's name: `<member>: …`, `<member> needs you: …`.
- Delete a topic and the next message of that team makes it again.
- Teams named in **Leave out teams** get no topic. `N older messages not sent` comes outside the topics.
- Where Telegram won't make a topic, the message comes outside the topics, with the team's name, as below, and the team's next message asks
  for the topic again. Nothing about a topic is waited for or tried twice for one message, so no message is lost or held back over it.
- **If the Plugins page says to turn topics on for your bot**, do it in @BotFather (its Mini App, the bot's settings). Nothing needs switching
  off and on: the next message of each team gets its topic. Until then all teams share the one chat.

Which topic is whose is kept in `plugin-data/telegram/topics.json` in the data folder, for one bot and one id: after changing either, new topics
are made. It holds no token.

## What is sent, and who can read it

Outside a topic a message starts with the team's name, as here; a team's name is also the name of its topic, so Telegram reads it either way.

- `<Team>, <member> needs you: <line>`: the lead's `Needs you:` line, as it is written.
- `<Team>, <member>: <summary>`: **a short summary of an answer** (up to 1,000 characters), which the member writes for the phone. An answer to
  a message you sent with [Spoken summaries](../spoken-summaries/README.md) reading aloud has the spoken one instead: one summary, not two.
- `<Team>, <member>: <gist>`: where an answer has no summary (the member left it out), **the beginning of the answer**, as one plain line of about
  200 characters: its first prose, passing over a report's lines (`Branch:`, `Tests:`, …), code blocks, tables, quotes and images. With
  neither (only code, say) it is `<Team>, <member>: answered`.

**Turning Telegram on makes every answer to you a little longer and costs some tokens**, also for teams named in **Leave out teams**. Each
turn that answers you gets a note asking the member to end its answer with the summary (about 90 tokens: 342 characters at some four
to a token), and the summary is a few dozen words of output. Both stay in the member's session. The chat doesn't show them. A turn that answers
another member gets no note, nor does a slash command. No extra model call is made.

That goes to Telegram's servers, and **Telegram can read it**: chats with a bot are not end-to-end encrypted. It is plain text with link
previews off, so Telegram opens no link in it; a message is cut at Telegram's 4096 characters. Files and pictures are not sent. Teams named in
**Leave out teams** send nothing.

## Set up

1. In Telegram, open **@BotFather**, send `/newbot` and answer its two questions. It gives you a token.
2. On the Plugins page, turn Telegram on, paste the token into **Bot token** and save it.
3. In Telegram, open your new bot, press **Start** and write anything to it.
4. The Plugins page shows `Id <number> wrote to the bot: "<your name>"`. Put that number into **Your Telegram id** and save. Anyone who finds a
   bot can write to it, so take the line with your own name; if two ids show your name, don't guess: make a new bot. Messages go to a private
   chat only: a group's negative id is refused.

Once the id is set the program reads nothing that is written to the bot; it only asks Telegram about the bot itself (`getMe`). To see your id again, empty the field.

## The token

**A team's sandbox is off by default, and members of a team with it off can read the token**, as any program running as you can. It is not
encrypted: coteam keeps it in `plugin-secrets.json` in the data folder (`~/coteam`), readable by your user only; the page is only told that it
is set, and the program gets it on its standard input, not on its command line. Sandboxed members are denied reading the file: checked with a
real Claude run on macOS, not with Codex or on Linux. Whoever has the token can write to you as your bot and read what is written to it. If it
gets out, send `/revoke` to @BotFather and save the new one.

## When something is wrong

The Plugins page shows the program's last lines: a setting that is missing, a token Telegram doesn't know, a bot you haven't pressed Start in,
no connection. It waits and tries again, longer each time (as long as Telegram says when it says so); with a token Telegram doesn't know it
stops trying until a setting is saved. "Certificate can't be checked" with python.org's Python means running "Install Certificates.command" in
its folder.

After the Mac has slept or coteam was closed, what is over an hour old comes as one line, `N older messages not sent`.

Limits: stopped between sending a message and noting it, that one is sent again, as is one that Telegram took but whose answer was lost; after a very long break with a lot of news the oldest may be
gone without being counted; while coteam is closed nothing is sent. A topic that Telegram made but whose answer was lost is made again, leaving
an empty one behind.
