"""Names Jarvis may mishear: people the user wrote to, who is in their calendar, and words that keep
coming back in their file names. Plain rules find them; words it already heard right are left out.
They are only added after a yes for the whole batch."""
import re

SHORTEST = 4
AT_ONCE = 8
IN_FILES = 3
WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
TO_LINE = re.compile(r"^To: (.+)$", re.MULTILINE)
WITH = re.compile(r"\b(?:with|and|cu|și|si)\s+((?:[A-ZĂÂÎȘȚ][\w'’-]+\s?){1,3})")


def people_written_to(sent: str) -> list[str]:
    """The names in the To lines of sent emails; an address without a name gives nothing."""
    names = []
    for line in TO_LINE.findall(sent):
        for person in line.split(","):
            if "<" in person:
                names += WORD.findall(person.split("<")[0])
    return names


def people_in_calendar(events: str) -> list[str]:
    return [word for found in WITH.findall(events) for word in WORD.findall(found)]


def words_in_files(names: list[str]) -> list[str]:
    """Capitalised words in at least IN_FILES different file names."""
    counts: dict[str, int] = {}
    for name in names:
        for word in {one for one in WORD.findall(name.replace("_", " ")) if one.istitle()}:
            counts[word] = counts.get(word, 0) + 1
    return [word for word, count in counts.items() if count >= IN_FILES]


def new_names(found: list[str], heard: list[str], known: set[str]) -> list[str]:
    """Names worth learning: long enough, not learned or refused before (known, lower case), and not
    a word the recogniser already wrote in the user's own sentences (heard)."""
    already = {word.lower() for sentence in heard for word in WORD.findall(sentence)} | known
    names = []
    for word in found:
        if len(word) >= SHORTEST and word[0].isupper() and word.lower() not in already:
            already.add(word.lower())
            names.append(word)
    return names[:AT_ONCE]
