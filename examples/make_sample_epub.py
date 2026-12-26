"""Write examples/sample.epub, a short original story with a small cast."""

import subprocess
import tempfile
from pathlib import Path

from ebooklib import epub

CHAPTERS = [
    ("The Lantern", [
        "The storm reached Saltmarsh a little after dusk, and by nine o'clock the only light on the quay burned in "
        "the window of the harbour office.",
        "“The ferry is late,” said Mara Quill. She pressed her forehead to the glass and watched the black water "
        "heave against the steps.",
        "“Late is not lost,” Tobias Fenn replied. He was an old man with careful hands, and he went on trimming the "
        "wick of the signal lantern as though nothing in the world could hurry him. “Your brother knows this "
        "channel better than I do.”",
        "“He knows it in daylight,” said Mara.",
        "“Then we will give him some.”",
        "Tobias lifted the lantern and held it out to her. Mara hesitated, then took it by the iron ring.",
        "“You want me to carry it out to the point?” she asked.",
        "“I want you to carry it because my knees will not,” said Tobias cheerfully. “Keep it high, and do not let "
        "the wind talk you into coming back.”",
    ]),
    ("The Point", [
        "The path to the point was a ribbon of mud. Halfway along it a small figure stepped out from behind the "
        "net sheds, wrapped in a coat three sizes too large.",
        "“You’re going the wrong way!” shouted Pip.",
        "Mara nearly dropped the lantern. “Pip! What are you doing out here? Does your mother know?”",
        "“She thinks I’m asleep,” Pip said proudly. “I saw the ferry from the loft. It isn’t coming to the quay. "
        "It’s drifting toward the Teeth.”",
        "“Are you certain?” asked Mara.",
        "“I counted the lamps. Three green and one red, and the red one is on the wrong side.”",
        "Mara looked out into the dark. For a long moment there was nothing but rain, and then she saw it too, a "
        "red spark sliding slowly toward the rocks.",
        "“Run back and tell Mr. Fenn to ring the bell,” she said. “Run, Pip, and don’t stop for anything.”",
    ]),
    ("The Bell", [
        "The bell of Saltmarsh had not been rung in eleven years, but it had not forgotten how. Its voice rolled "
        "over the roofs and brought the whole town stumbling into the street.",
        "Captain Elias Quill heard it from the wheel of the crippled ferry. He saw the lantern on the point, high "
        "and steady, and he put the helm hard over.",
        "“Hold on!” he roared. “Every one of you, hold on to something!”",
        "The keel groaned. The rocks slid past close enough to touch, and then they were behind him.",
        "An hour later he climbed the quay steps, soaked to the skin, and found his sister still clutching the "
        "iron ring.",
        "“That was you on the point,” said Elias.",
        "“That was Pip’s eyes and Tobias’s lantern,” Mara answered. “I only held it.”",
        "“You held it in the right place,” Elias said quietly. “That is most of the work, Mara.”",
        "Behind them Tobias Fenn coughed and pointed at the office door. “There is tea,” said Tobias. “It has been "
        "waiting longer than any of you, and it is not improving.”",
    ]),
]


def build(target: Path) -> None:
    book = epub.EpubBook()
    book.set_identifier("urn:uuid:5f1c8a52-7d0e-4a5b-9a3e-1b7c2f4d9e10")
    book.set_title("The Lantern at Saltmarsh")
    book.set_language("en-US")
    book.add_author("Lyarr Samples")
    book.add_metadata("DC", "description", "A storm, a late ferry, and a lantern. An original sample story.")
    book.add_metadata("DC", "publisher", "Lyarr")
    book.add_metadata("DC", "date", "2025-01-01")
    book.add_metadata("DC", "subject", "Fiction")
    book.add_metadata("OPF", "meta", "", {"name": "calibre:series", "content": "Saltmarsh Stories"})
    book.add_metadata("OPF", "meta", "", {"name": "calibre:series_index", "content": "1"})
    with tempfile.TemporaryDirectory() as directory:
        cover = Path(directory) / "cover.jpg"
        harp = "drawbox=x=170:y=150:w=22:h=300:color=0xe8b84a:t=fill," + ",".join(
            f"drawbox=x={220 + i * 45}:y=190:w=5:h={250 - i * 35}:color=0xf6e7b4:t=fill" for i in range(5))
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x1f2a44:s=600x600", "-vf", harp,
             "-frames:v", "1", str(cover)], check=True)
        book.set_cover("cover.jpg", cover.read_bytes(), create_page=False)

    documents = []
    for number, (title, paragraphs) in enumerate(CHAPTERS, 1):
        document = epub.EpubHtml(title=title, file_name=f"chapter{number}.xhtml", lang="en-US")
        document.content = f"<h1>{title}</h1>" + "".join(f"<p>{p}</p>" for p in paragraphs)
        book.add_item(document)
        documents.append(document)
    book.toc = documents
    book.spine = documents
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    epub.write_epub(str(target), book)


if __name__ == "__main__":
    build(Path(__file__).with_name("sample.epub"))
