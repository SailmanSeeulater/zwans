"""What each key does. A key goes to the first of these that wants it: a list that's open, the
question being asked, the conversation when the arrows are in it, and then the message."""

from prompt_toolkit.filters import Condition
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.keys import Keys

from zwans.cli.tui.blocks import Call
from zwans.cli.tui.picker import Picker
from zwans.cli.tui.screen import Interface

QUIT_AGAIN = 2.0  # seconds a second Ctrl+C quits within


def bindings(ui: Interface) -> KeyBindings:
    keys = KeyBindings()
    picking = Condition(lambda: ui.picker is not None)
    finding = Condition(lambda: ui.finding)
    listing = picking | finding
    offering = Condition(lambda: bool(ui.composer.offered) and not ui.reading) & ~listing
    asked = Condition(lambda: ui.questions.now is not None) & ~listing
    answering = Condition(lambda: ui.takes_keys)
    choosing = answering & Condition(
        lambda: ui.questions.now is not None and ui.questions.now.words
    )
    reading = Condition(lambda: ui.reading) & ~listing
    at_home = Condition(lambda: ui.at_home)
    empty = Condition(lambda: not ui.composer.buffer.text) & ~listing
    writing = ~listing & ~reading

    # -- everywhere

    @keys.add("c-c")
    @keys.add(Keys.SIGINT)
    def _stop(event: KeyPressEvent) -> None:
        """Closes what's open, stops the turn, clears the message, and then quits."""
        if ui.close_tray():
            return
        if ui.actions.stop():
            return
        if ui.reading:
            ui.write()
        elif ui.composer.buffer.text:
            ui.composer.clear()
        elif ui.clock() - ui.quitting < QUIT_AGAIN:
            ui.actions.leave()
        else:
            ui.say("Ctrl+C again quits")
            ui.quitting = ui.clock()

    @keys.add("c-d")
    def _quit(event: KeyPressEvent) -> None:
        if ui.composer.buffer.text and not ui.reading and ui.picker is None:
            ui.composer.buffer.delete()
        elif ui.conversation.running and ui.clock() - ui.quitting >= QUIT_AGAIN:
            ui.say("A turn is running: Ctrl+D again stops it and quits")
            ui.quitting = ui.clock()
        else:
            ui.actions.leave()

    @keys.add("c-k")
    def _palette(event: KeyPressEvent) -> None:
        if ui.picker is not None:
            ui.close_tray()
        else:
            ui.pick(Picker("Actions", ui.actions.palette()))

    @keys.add("c-s")
    def _sessions(event: KeyPressEvent) -> None:
        ui.actions.sessions()

    @keys.add("c-f")
    def _find(event: KeyPressEvent) -> None:
        if ui.finding:
            ui.view.next_match(-1)
        else:
            ui.find()

    @keys.add("c-b")
    def _side(event: KeyPressEvent) -> None:
        ui.toggle_side()

    @keys.add("c-l")
    def _again(event: KeyPressEvent) -> None:
        event.app.renderer.clear()

    @keys.add("c-z")
    def _suspend(event: KeyPressEvent) -> None:
        event.app.suspend_to_background()

    @keys.add("pageup")
    def _up(event: KeyPressEvent) -> None:
        ui.view.page(-1)

    @keys.add("pagedown")
    def _down(event: KeyPressEvent) -> None:
        ui.view.page(1)

    @keys.add("c-home")
    def _first(event: KeyPressEvent) -> None:
        ui.view.to_start()

    @keys.add("c-end")
    @keys.add("end", filter=empty | reading)
    def _last(event: KeyPressEvent) -> None:
        ui.view.to_end()

    # -- a list, or finding

    @keys.add("escape", filter=listing, eager=True)
    def _close(event: KeyPressEvent) -> None:
        ui.close_tray()

    @keys.add("up", filter=picking)
    @keys.add("c-p", filter=picking)
    def _before(event: KeyPressEvent) -> None:
        assert ui.picker is not None
        ui.picker.move(-1)

    @keys.add("down", filter=picking)
    @keys.add("c-n", filter=picking)
    @keys.add("tab", filter=picking)
    def _after(event: KeyPressEvent) -> None:
        assert ui.picker is not None
        ui.picker.move(1)

    @keys.add("enter", filter=picking)
    def _choose(event: KeyPressEvent) -> None:
        assert ui.picker is not None
        if ui.picker.shown:
            ui.choose(ui.picker.shown[ui.picker.at])

    @keys.add("up", filter=finding)
    @keys.add("s-tab", filter=finding)
    @keys.add("enter", filter=finding)
    def _earlier(event: KeyPressEvent) -> None:
        ui.view.next_match(-1)

    @keys.add("down", filter=finding)
    @keys.add("tab", filter=finding)
    def _later(event: KeyPressEvent) -> None:
        ui.view.next_match(1)

    # -- a question

    @keys.add("tab", filter=asked & ~answering & ~offering)
    def _turn_to(event: KeyPressEvent) -> None:
        """Turn to the question with a message begun: the keys are its own from here."""
        ui.questions.turned = not ui.questions.turned
        ui.app.invalidate()

    leaving = Condition(
        lambda: (
            ui.questions.turned
            or (ui.questions.now is not None and ui.questions.now.left is not None)
        )
    )

    @keys.add("escape", filter=asked & leaving & writing & ~offering, eager=True)
    def _leave_it(event: KeyPressEvent) -> None:
        question = ui.questions.now
        if ui.questions.turned:
            ui.questions.turned = False
        elif question is not None and question.left is not None:
            question.left()

    for key in "yan123456789":

        def _is_answer(key: str = key) -> bool:
            now = ui.questions.now
            return now is not None and any(choice.key == key for choice in now.choices)

        @keys.add(key, filter=answering & Condition(_is_answer), eager=True)
        def _answer(event: KeyPressEvent, key: str = key) -> None:
            if event.key_processor.input_queue:  # the start of something pasted, not a key
                ui.composer.buffer.insert_text(key)
            else:
                ui.answer(key)

    @keys.add("up", filter=answering & ~choosing & ~reading)
    def _question_up(event: KeyPressEvent) -> None:
        ui._scroll_question(-1)

    @keys.add("down", filter=answering & ~choosing & ~reading)
    def _question_down(event: KeyPressEvent) -> None:
        ui._scroll_question(1)

    @keys.add("pageup", filter=answering & ~reading)
    def _question_page_up(event: KeyPressEvent) -> None:
        ui._scroll_question(-10)

    @keys.add("pagedown", filter=answering & ~reading)
    def _question_page_down(event: KeyPressEvent) -> None:
        ui._scroll_question(10)

    @keys.add("up", filter=choosing & ~reading)
    @keys.add("down", filter=choosing & ~reading)
    def _option(event: KeyPressEvent) -> None:
        question = ui.questions.now
        if question is not None and question.choices:
            by = -1 if event.key_sequence[0].key == Keys.Up else 1
            question.at = (question.at + by) % len(question.choices)

    @keys.add("enter", filter=choosing & empty & ~reading)
    def _take_option(event: KeyPressEvent) -> None:
        question = ui.questions.now
        if question is not None and question.choices:
            question.answer(question.choices[question.at].value)

    # -- in the conversation

    @keys.add("tab", filter=writing & empty & ~offering & ~(asked & ~answering))
    @keys.add("s-tab", filter=writing & ~offering)
    def _read(event: KeyPressEvent) -> None:
        ui.read()

    @keys.add("down", filter=writing & empty & at_home & ~asked)
    def _home_list(event: KeyPressEvent) -> None:
        ui.read()

    @keys.add("escape", filter=reading, eager=True)
    @keys.add("tab", filter=reading)
    @keys.add("s-tab", filter=reading)
    def _write(event: KeyPressEvent) -> None:
        ui.write()

    @keys.add("up", filter=reading)
    @keys.add("k", filter=reading & ~at_home)
    def _previous(event: KeyPressEvent) -> None:
        if ui.at_home:
            if not ui.home.move(-1):
                ui.write()
        else:
            ui.view.select(-1)

    @keys.add("down", filter=reading)
    @keys.add("j", filter=reading & ~at_home)
    def _next(event: KeyPressEvent) -> None:
        if ui.at_home:
            ui.home.move(1)
        else:
            ui.view.select(1)

    @keys.add("enter", filter=reading)
    @keys.add("space", filter=reading)
    def _open(event: KeyPressEvent) -> None:
        if ui.at_home:
            if ui.home.at is not None:
                item = ui.home.items[ui.home.at]
                ui.write()
                item.choose()
        elif ui.view.selected is not None:
            ui.toggle(ui.view.selected)

    @keys.add("right", filter=reading & ~at_home)
    def _open_more(event: KeyPressEvent) -> None:
        block = ui.view.selected
        if block is not None and (not block.open or (block.clipped and not block.full)):
            ui.toggle(block)

    @keys.add("left", filter=reading & ~at_home)
    def _fold(event: KeyPressEvent) -> None:
        """Close it, or go to the call it's inside."""
        block = ui.view.selected
        if block is None:
            return
        if block.open:
            block.full = True  # so this closes it rather than opens the rest
            ui.toggle(block)
        elif block.depth:
            for call in ui.conversation.calls.values():
                if isinstance(call, Call) and block in call.inside:
                    ui.view.selected = call
                    ui.view.show(call)

    @keys.add("c", filter=reading & ~at_home)
    def _copy(event: KeyPressEvent) -> None:
        ui.copy_selected()

    @keys.add("g", filter=reading & ~at_home)
    @keys.add("home", filter=reading & ~at_home)
    def _start(event: KeyPressEvent) -> None:
        ui.view.to_start()
        ui.view.selected = None
        ui.view.select(-1)

    @keys.add("G", filter=reading & ~at_home)
    def _end(event: KeyPressEvent) -> None:
        ui.view.to_end()
        ui.view.selected = None
        ui.app.invalidate()

    @keys.add("/", filter=reading & ~at_home)
    def _find_here(event: KeyPressEvent) -> None:
        ui.find()

    @keys.add(Keys.Any, filter=reading)
    def _type(event: KeyPressEvent) -> None:
        """Anything else is the start of a message."""
        ui.write()
        if event.data.isprintable():
            ui.composer.buffer.insert_text(event.data)

    # -- the message

    @keys.add("enter", filter=offering)
    def _enter_offered(event: KeyPressEvent) -> None:
        """A command's name cut short is the one that's chosen, and runs when there's nothing
        to add to it. A file's name is only filled in."""
        before = ui.composer.buffer.text
        chosen = ui.composer.offered[ui.composer.at]
        ui.composer.accept()
        takes = any(
            command.argument
            for command in (ui.composer.completer.commands if ui.composer.completer else ())
            if f"/{command.name}" == chosen.text
        )
        if before.startswith("/") and (not takes or before == chosen.text):
            ui.submit()

    @keys.add("tab", filter=offering)
    def _accept(event: KeyPressEvent) -> None:
        ui.composer.accept()

    @keys.add("up", filter=offering)
    def _offered_up(event: KeyPressEvent) -> None:
        ui.composer.move(-1)

    @keys.add("down", filter=offering)
    def _offered_down(event: KeyPressEvent) -> None:
        ui.composer.move(1)

    @keys.add("escape", filter=offering, eager=True)
    @keys.add("escape", filter=Condition(lambda: ui.showing_keys), eager=True)
    def _dismiss(event: KeyPressEvent) -> None:
        ui.close_tray()

    @keys.add("enter", filter=writing & ~offering & ~(choosing & empty))
    def _send(event: KeyPressEvent) -> None:
        ui.submit()

    suggested = Condition(lambda: bool(ui.conversation.suggestions) and not ui.at_home)

    @keys.add("right", filter=writing & empty & suggested & ~asked)
    def _take_step(event: KeyPressEvent) -> None:
        """Take the next step the last turn suggests, to send or to change."""
        ui.composer.set(ui.conversation.suggestions[0])

    @Condition
    def grey() -> bool:  # words ahead of the cursor, which finish what's typed
        buffer = ui.composer.buffer
        ahead = buffer.suggestion is not None and bool(buffer.suggestion.text)
        return ahead and buffer.document.is_cursor_at_the_end

    @keys.add("right", filter=writing & ~empty & grey)
    def _take_rest(event: KeyPressEvent) -> None:
        buffer = ui.composer.buffer
        if buffer.suggestion is not None:
            buffer.insert_text(buffer.suggestion.text)

    @keys.add("escape", "enter", filter=writing)
    @keys.add("c-j", filter=writing)
    def _new_line(event: KeyPressEvent) -> None:
        event.current_buffer.insert_text("\n")

    @keys.add("backspace", filter=writing)
    def _backspace(event: KeyPressEvent) -> None:
        if not ui.composer.delete_marker():
            event.current_buffer.delete_before_cursor()

    @keys.add("?", filter=writing & empty)
    def _keys(event: KeyPressEvent) -> None:
        ui.showing_keys = not ui.showing_keys

    @keys.add(Keys.BracketedPaste)
    def _paste(event: KeyPressEvent) -> None:
        if ui.picker is not None or ui.finding:
            event.current_buffer.insert_text(event.data.split("\n")[0].split("\r")[0])
            return
        if ui.reading:
            ui.write()
        ui.composer.paste(event.data)

    return keys
