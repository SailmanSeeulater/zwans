"""The full-screen interface: `zwans tui`, or plain `zwans` with `interface = "full"`.

It drives the same session, commands, history and approvals as the line chat. What's here is
only how they look and how they're reached:

- app.py runs it: opening sessions, turns, commands and lists. screen.py lays the parts out,
  keys.py says what each key does, and parts.py draws the title, the status, the side pane
  and the home screen.
- blocks.py turns the session's events into the blocks of a conversation; draw.py,
  markdown.py, diff.py and code.py turn a block into lines; view.py shows those that fit.
- question.py holds what the person is being asked, and when a key may answer it.
- composer.py is the message being written, with its completions and folded pastes.
- said.py shows what the commands print, since they print as if to a terminal.
- picker.py is the one list that the palette, the sessions, the models and the themes share.
- text.py measures text in terminal cells, and pane.py draws lines onto the screen.
- themes.py has the colours, and terminal.py what the terminal can do and how it's left.
"""
