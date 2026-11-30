"""Language servers: what an editor knows about the code, for the model.

After an edit, the language server for that file (pyright, typescript-language-server,
gopls, ...) says what's now wrong with it, and the errors go back to the model with the
edit's result, so it sees a misspelled name or a wrong argument at once instead of when the
tests fail. The `Lsp` tool asks the same servers where a name is defined, where it's used,
what type it has, and what a file defines.

Servers start the first time a file of theirs is edited or looked up, through the session's
executor, so they run in its sandbox, and the policy judges each one's command as it would
the same command run with Bash.
"""
