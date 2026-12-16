# Telegram

Tells you on your phone when a lead needs you or a member has answered, through a Telegram bot of your own, each team in a topic of its own,
and takes what you write in a team's topic to that team's lead. Off until you switch it on on the Plugins page.

**What that means:** whoever holds your unlocked phone, or gets into your Telegram account, can give your team leads orders, and leads run
commands on this computer as you. Telegram can read what you write and what is sent to you. Lock the phone and turn on Telegram's two-step
verification.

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

## Writing to a lead

Write in a team's topic and the team's lead gets your words, as if you had typed them in the lead's chat on the page, marked as come from
Telegram. Its answer comes back into the topic.

- **👀 on your message** means coteam has it. Not that the lead has read it: a busy lead takes it next, and a team over its spend cap keeps it
  until the cap is raised. **No 👀 doesn't always mean it wasn't sent** (the mark is tried once): look in the lead's chat before you send it
  again.
- **It always goes to the lead**, also when you reply to another member's message. A reply takes nothing of the quoted message along, so
  say what you mean: `merge rita's branch`, not `yes`.
- **Plain text only.** For a photo, voice, sticker, file or a message with formatting only Telegram's rich editor makes, the bot answers
  `Only plain text can be sent to coteam for now.`; a caption is not sent either. What a bot or a channel wrote, forwarded by you or made through
  a bot, is not sent.
- **What you forward from a person goes to the lead as your own words**, with nothing saying who wrote it. A word with a hidden link arrives
  without its address. Telegram's apps split a text over 4096 characters into several messages, and each is a separate order.
- Outside a team's topic, in a topic you made yourself, and for `/start`, the bot answers `Write in a team's topic; a team's topic appears with
  its first message.` Other slash commands go to the lead as from the page. An edited message changes nothing.
- **Over an hour old** when coteam gets to it (the Mac slept): not sent, and the bot replies `Too old, so it was not sent to the lead.` Telegram
  keeps what nobody read for 24 hours only: after a longer break it is gone without a word. What waited when coteam first began to read the
  bot is passed over.
- Where coteam won't take it (the team is archived or gone), the bot replies `Not sent:` and coteam's reason. A team in **Leave out teams** is
  not written to.
- **Only you:** a message counts only from your id, in your private chat with the bot. Anyone else gets no answer and nothing of theirs is kept;
  the Plugins page shows how many were refused.
- Routing is by the topic, not its name: renaming a topic in Telegram changes nothing. A new team with the id of a deleted one takes over its topic.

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

Once the id is set, what is written to the bot is read as under [Writing to a lead](#writing-to-a-lead). To see your id again, empty the field.

## The token

**A team's sandbox is off by default, and members of a team with it off can read the token**, as any program running as you can. It is not
encrypted: coteam keeps it in `plugin-secrets.json` in the data folder (`~/coteam`), readable by your user only; the page is only told that it
is set, and the program gets it on its standard input, not on its command line. Sandboxed members are denied reading the file: checked with a
real Claude run and a real sandboxed Codex on macOS (`cat`, `cp`, `python` and `nvim` were refused), not with a Codex member escalating, nor on
Linux. Whoever has the token can write to you as your bot and read what you write to it, also taking it away before coteam gets it. Telegram
lets no bot send in your name, but they can trick you into it: show you a button that sends its text as yours when you tap it, or swap the
topics' names so that you write to another team than you mean. (An unsandboxed agent can write to a lead on this computer without any token.)
If the token gets out, send `/revoke` to @BotFather and save the new one.

## When something is wrong

The Plugins page shows the program's last lines: a setting that is missing, a token Telegram doesn't know, a bot you haven't pressed Start in,
no connection. It waits and tries again, longer each time (as long as Telegram says when it says so); with a token Telegram doesn't know it
stops trying until a setting is saved. "Something else reads this bot's messages" means a second coteam or another program uses the same
bot: give each its own. "Certificate can't be checked" with python.org's Python means running "Install Certificates.command" in
its folder.

After the Mac has slept or coteam was closed, what is over an hour old comes as one line, `N older messages not sent`.

Limits: stopped between sending a message and noting it, that one is sent again, as is one that Telegram took but whose answer was lost; after a very long break with a lot of news the oldest may be
gone without being counted; while coteam is closed nothing is sent. A topic that Telegram made but whose answer was lost is made again, leaving
an empty one behind.

Writing: a message can reach the lead twice. Stopped in the moment after coteam took it and before
that was noted, or the connection to coteam lost just then, it is sent again (over an hour later, you get `Too old` for one the lead already
has). A team you renamed and
then left out by its new name can be written to until it has news again.
