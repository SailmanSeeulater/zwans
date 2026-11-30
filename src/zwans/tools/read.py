"""The Read tool: show a text file with line numbers, or an image to the model. A PDF
and a Jupyter notebook come as their text (tools/documents.py), and a zip or tar archive as
the list of files in it (tools/archives.py)."""

from pydantic import BaseModel, Field

from zwans.images import ImageError, describe, image_block, media_type
from zwans.tools.archives import is_archive, read_archive
from zwans.tools.base import ToolContext, ToolError, ToolOutput
from zwans.tools.calendars import is_calendar, read_calendar
from zwans.tools.documents import is_notebook, is_pdf, read_notebook, read_pdf
from zwans.tools.hints import only_file_named
from zwans.tools.text import TextFile


class ReadInput(BaseModel):
    path: str = Field(description="Path to the file, relative to the workspace root.")
    # 0 is taken as 1: models that count from 0 ask for it to mean "from the start".
    offset: int = Field(default=1, ge=0, description="Line to start from. The first line is 1.")
    limit: int = Field(default=2000, ge=1, description="Maximum number of lines to return.")
    pages: str = Field(
        default="",
        description='For a PDF, the pages to read, as "3" or "2-5". Leave it empty for the first '
        "20.",
    )


class ReadTool:
    name = "Read"
    description = (
        "Read a text file in the workspace. Each line comes back prefixed with its line "
        "number. For a large file, use offset and limit to read one part at a time. A PNG, "
        "JPEG, GIF or WebP image comes back as the image itself, for you to look at. A PDF "
        "comes back as its text, page by page (choose them with pages), and a Jupyter "
        "notebook as its numbered cells and their outputs. A zip or tar archive comes back as "
        "the list of files in it."
    )
    input_model = ReadInput
    read_only = True

    async def run(self, args: ReadInput, ctx: ToolContext) -> ToolOutput:
        try:
            data = await ctx.executor.read_bytes(args.path)
        except FileNotFoundError:
            # A guessed path to a file whose name is unique: reading that file instead
            # changes nothing, and saves a model that ignores the hint a round of retries.
            found = only_file_named(ctx, args.path)
            if found is None:
                raise
            output = await self.run(args.model_copy(update={"path": found}), ctx)
            note = (
                f"(There is no {args.path}. This is {found}, the only file of that name: "
                f"use that path from now on.)\n"
            )
            return ToolOutput(content=note + output.content, images=output.images)
        if media_type(data) is not None:
            try:
                image = image_block(data, args.path)
            except ImageError as exc:
                raise ToolError(str(exc)) from exc
            return ToolOutput(content=f"{args.path}: {describe(data)}", images=(image,))
        if is_pdf(data):
            return read_pdf(data, args.path, args.pages)
        if is_notebook(args.path, data):
            return read_notebook(data, args.path)
        if is_archive(data, args.path):
            return read_archive(data, args.path)
        if is_calendar(args.path, data):
            return read_calendar(data, args.path)
        if b"\x00" in data[:8192]:
            raise ToolError(f"{args.path} looks like a binary file, so it isn't shown.")
        text = TextFile.decode(data).text
        if not text:
            return ToolOutput(content=f"{args.path} is empty.")

        lines = text.removesuffix("\n").split("\n")
        offset = max(args.offset, 1)
        start = offset - 1
        if start >= len(lines):
            raise ToolError(f"{args.path} has only {len(lines)} lines.")
        end = min(start + args.limit, len(lines))
        shown = [f"{n:>6}\t{line}" for n, line in enumerate(lines[start:end], start=offset)]
        if end < len(lines):
            shown.append(f"(Showing lines {offset}-{end} of {len(lines)}. Use offset to see more.)")
        return ToolOutput(content="\n".join(shown))
