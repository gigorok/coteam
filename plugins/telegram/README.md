# Telegram

Brings your [personal assistant](../../README.md#personal-assistant) to your phone, through a Telegram bot of your own: what it answers and
what it needs from you comes there, as does what any other team needs from you, and what you write to the bot goes to it. It needs the assistant set
up. Off until you switch it on on the Plugins page.

**What that means:** whoever holds your unlocked phone, or gets into your Telegram account, can give your assistant orders, and the assistant
can hand orders to every team. Teams run commands on this computer as you. Telegram can read what you write and what is sent to you. Lock the
phone and turn on Telegram's two-step verification.

**This code runs with full rights**, as you. Only turn on code you trust. This one ships with coteam.

## Set up

1. In coteam press **Set up assistant**, if you have none.
2. In Telegram, open **@BotFather**, send `/newbot` and answer its two questions. It gives you a token.
3. On the Plugins page, turn Telegram on, paste the token into **Bot token** and save it.
4. In Telegram, open your new bot, press **Start** and write anything to it.
5. The Plugins page shows `Id <number> wrote to the bot: "<your name>"`. Put that number into **Your Telegram id** and save. Anyone who finds a
   bot can write to it, so take the line with your own name; if two ids show your name, don't guess: make a new bot. Messages go to a private
   chat only: a group's negative id is refused.

Once the id is set, what is written to the bot is read as below. To see your id again, empty the field.

## What is sent, and who can read it

- `Needs you: <line>`: the assistant's `Needs you:` line, as it is written.
- `<team> needs you: <line>`: another team's lead's `Needs you:` line, when a turn changes it; it takes no model turn and no tokens. **So the
  words of every team's "Needs you" go to Telegram.** Nothing else of those teams is sent.
- **A short summary of each of the assistant's answers** (up to 1,000 characters), which it writes for the phone. An answer to a message you
  sent with [Spoken summaries](../spoken-summaries/README.md) reading aloud has the spoken one instead.
- Where an answer has no summary, **the beginning of the answer**, as one plain line of about 200 characters: its first prose, passing over a
  report's lines (`Branch:`, `Tests:`, …), code blocks, tables, quotes and images. With neither (only code, say) it is `answered`.

A team the assistant sends your order to answers in its own chat: of that only its `Needs you:` reaches the phone, unless the assistant tells you.

**It costs some tokens:** each of the assistant's turns that answers you gets a note asking for the summary (about 90 tokens), and the summary
is a few dozen words of output. Both stay in its session; the chat doesn't show them. No other team is asked, and no extra model call is made.

What is sent goes to Telegram's servers, and **Telegram can read it**: chats with a bot are not end-to-end encrypted. It is plain text with link
previews off, so Telegram opens no link in it; a message is cut at Telegram's 4096 characters. Files and pictures are not sent.

## Writing to the assistant

Write to the bot and the assistant gets your words, as if you had typed them in its chat on the page, marked as come from Telegram. Its answer
comes back as a normal message.

- **👀 on your message** means coteam has it. Not that the assistant has read it: a busy one takes it next, and over its spend cap keeps it
  until the cap is raised. **No 👀 doesn't always mean it wasn't sent** (the mark is tried once): look in the assistant's chat before you send
  it again.
- **To answer a team's question, just write** (`yes, merge`). With your next message the assistant gets, as data beside your words, what
  teams needed from you since you last wrote: the latest of each team, of at most 5 teams, and only what reached your phone before you
  wrote. If you use Telegram's Reply on one of the bot's messages, that message goes too. The
  assistant sends your answer to that team's lead without asking again, and asks first where it isn't clear which question you mean. Any other task
  it sends at once too, and says afterwards which team got what. After a restart of coteam the list of earlier
  questions is gone, so it has the teams' status files to go by; a message you Reply to still goes along.
- **Plain text only.** For a photo, voice, sticker, file or a message with formatting only Telegram's rich editor makes, the bot answers
  `Only plain text can be sent to coteam for now.`; a caption is not sent either. What a bot or a channel wrote, forwarded by you or made through
  a bot, is not sent.
- **What you forward from a person goes to the assistant as your own words**, with nothing saying who wrote it. A word with a hidden link arrives
  without its address. Telegram's apps split a text over 4096 characters into several messages, and each is a separate order.
- `/start` is answered with a short hello. Other slash commands go to the assistant as from the page. An edited message changes nothing.
- **Over an hour old** when coteam gets to it (the Mac slept): not sent, and the bot replies `Too old, so it was not sent to the assistant.`
  Telegram keeps what nobody read for 24 hours only: after a longer break it is gone without a word. What waited when coteam first began to
  read the bot is passed over.
- Where coteam won't take it, the bot replies `Not sent:` and why: with no assistant, or one turned off, what to press in coteam.
- **Only you:** a message counts only from your id, in your private chat with the bot. Anyone else gets no answer and nothing of theirs is kept;
  the Plugins page shows how many were refused.

Earlier versions kept a topic per team. The program now switches the bot's **topics in private chats** off when it starts, its one change to the
bot; old topics may stay in your chat, and what you write in one goes to the assistant too.

## The token

**A team's sandbox is off by default, and members of a team with it off can read the token**, as any program running as you can. It is not
encrypted: coteam keeps it in `plugin-secrets.json` in the data folder (`~/coteam`), readable by your user only; the page is only told that it
is set, and the program gets it on its standard input, not on its command line. Sandboxed members are denied reading the file: checked with a
real Claude run and a real sandboxed Codex on macOS (`cat`, `cp`, `python` and `nvim` were refused), not with a Codex member escalating, nor on
Linux. Whoever has the token can write to you as your bot and read what you write to it, also taking it away before coteam gets it. Telegram
lets no bot send in your name, but they can trick you into it: show you a button that sends its text as yours when you tap it. (An unsandboxed
agent can write to the assistant on this computer without any token.) If the token gets out, send `/revoke` to @BotFather and save the new one.

## When something is wrong

The Plugins page shows the program's last lines: a setting that is missing, a token Telegram doesn't know, a bot you haven't pressed Start in,
no connection. It waits and tries again, longer each time (as long as Telegram says when it says so); with a token Telegram doesn't know it
stops trying until a setting is saved. "Something else reads this bot's messages" means a second coteam or another program uses the same
bot: give each its own. "Certificate can't be checked" with python.org's Python means running "Install Certificates.command" in
its folder.

After the Mac has slept or coteam was closed, what is over an hour old comes as one line, `N older messages not sent`.

Limits: stopped between sending a message and noting it, that one is sent again, as is one that Telegram took but whose answer was lost; after a
very long break with a lot of news the oldest may be gone without being counted; while coteam is closed nothing is sent. A message you write can
reach the assistant twice: stopped in the moment after coteam took it and before that was noted, or the connection to coteam lost just then, it
is sent again (over an hour later, you get `Too old` for one the assistant already has).
