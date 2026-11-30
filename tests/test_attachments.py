import io
from pathlib import Path

import pytest

from zwans import attachments
from zwans.attachments import AttachmentError, blocks, clean_name, kind_of, listed, save
from zwans.loop import user_text
from zwans.messages import ImageBlock, ImageSource, Message, TextBlock

# A 2x3 PNG's signature and IHDR chunk: enough to be recognized as an image.
PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x03" + b"\x00" * 16


def blank_pdf() -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_each_kind_is_told_by_its_bytes_first_and_its_name_after() -> None:
    zip_bytes = b"PK\x03\x04" + b"\x00" * 40
    assert kind_of(PNG, "photo.txt") == "image"  # the bytes win over the name
    assert kind_of(b"%PDF-1.7\n", "scan") == "pdf"
    assert kind_of(b"a,b\n1,2\n", "table.csv") == "data"
    assert kind_of(zip_bytes, "book.xlsx") == "data"
    assert kind_of(b"\x00\x00\x00\x18ftypmp42", "talk.MP4") == "video"
    assert kind_of(b"ID3\x04", "song.mp3") == "audio"
    assert kind_of(zip_bytes, "letter.docx") == "document"
    assert kind_of(zip_bytes, "src.zip") == "archive"
    assert kind_of("def f():\n    return 'é'\n".encode(), "f.py") == "text"
    assert kind_of(b"\x7fELF\x02\x01\x00\x00", "tool") == "other"


def test_short_text_goes_inside_and_the_rest_is_named_by_its_path(tmp_path: Path) -> None:
    code = save(tmp_path, "calc.py", b"def add(a, b):\n    return a + b\n")
    table = save(tmp_path, "sales.csv", b"region,total\nnorth,3\n")
    long = save(tmp_path, "log.txt", b"line\n" * 30_000)
    pdf = save(tmp_path, "report.pdf", b"%PDF-1.4\n")

    assert (code.kind, code.how, code.path) == ("text", "inline", ".zwans/attachments/calc.py")
    assert (table.kind, table.how) == ("data", "inline")
    assert (long.kind, long.how) == ("text", "saved")
    assert (pdf.kind, pdf.how) == ("pdf", "saved")
    folder = tmp_path / ".zwans" / "attachments"
    assert (folder / ".gitignore").read_text().splitlines()[-1] == "*"  # git leaves them alone

    sent = blocks(tmp_path, [code.path, long.path, pdf.path])
    texts = [b.text for b in sent if isinstance(b, TextBlock)]
    assert "return a + b" in texts[0]
    assert "Read it in parts" in texts[1] and "line\nline" not in texts[1]
    assert "Saved in the workspace at .zwans/attachments/report.pdf" in texts[2]


def test_a_name_is_cleaned_and_never_overwrites_an_earlier_upload(tmp_path: Path) -> None:
    first = save(tmp_path, "../../etc/notes.md", b"one")
    second = save(tmp_path, "notes.md", b"two")

    assert clean_name("C:\\Users\\me\\a b$(x).txt") == "a b_(x).txt"
    assert clean_name("...") == "file"
    assert (first.path, second.path) == (
        ".zwans/attachments/notes.md",
        ".zwans/attachments/notes-2.md",
    )
    assert (tmp_path / first.path).read_bytes() == b"one"


def test_only_files_that_were_uploaded_can_be_sent(tmp_path: Path) -> None:
    (tmp_path / "secret.txt").write_text("hush")
    save(tmp_path, "a.txt", b"a")

    for path in (
        "secret.txt",
        ".zwans/attachments/../../secret.txt",
        ".zwans/attachments/.gitignore",
    ):
        with pytest.raises(AttachmentError, match="isn't an attached file"):
            blocks(tmp_path, [path])
    with pytest.raises(AttachmentError, match="at most 10 files"):
        blocks(tmp_path, [".zwans/attachments/a.txt"] * 11)


def test_limits_and_what_a_chat_cant_open_are_refused_clearly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(attachments, "MAX_FILE_BYTES", 10)
    with pytest.raises(AttachmentError, match=r"big\.bin is 1 KB; files can be at most 1 KB"):
        save(tmp_path, "big.bin", b"x" * 11)
    with pytest.raises(AttachmentError, match=r"empty\.txt is empty"):
        save(tmp_path, "empty.txt", b"")
    monkeypatch.undo()

    with pytest.raises(AttachmentError, match="A chat has no tools to open a video file"):
        save(tmp_path, "talk.mov", b"\x00\x00\x00\x14ftypqt  ", chat=True)
    pdf = save(tmp_path, "blank.pdf", blank_pdf(), chat=True)
    assert pdf.how == "inline"
    [block] = blocks(tmp_path, [pdf.path], chat=True)
    assert isinstance(block, TextBlock) and "a PDF of 1 page" in block.text  # its text, read here


def test_the_files_on_a_message_are_listed_back_and_left_out_of_what_was_said(
    tmp_path: Path,
) -> None:
    saved = save(tmp_path, 'say "hi".txt', b"hello")
    image = ImageBlock(source=ImageSource(media_type="image/png", data=""))
    message = Message(
        role="user",
        content=[image, TextBlock(text="Look."), *blocks(tmp_path, [saved.path]), image],
    )

    assert listed(message) == [
        {"name": "say _hi_.txt", "kind": "text", "size": 5, "path": saved.path}
    ]
    assert user_text(message) == "Look."
    assert attachments.count_images(message) == 1  # not a picture from an attached PDF
