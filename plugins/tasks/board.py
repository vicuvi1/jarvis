"""The report board: cards the background worker puts up with its own add_card tool, checked
here before they are kept, and what Jarvis says about each card when he presents it."""
import re

MAX_CARDS = 16
MAX_BARS = 8
MAX_POINTS = 6
CARD_KINDS = ("text", "number", "bars", "list", "picture", "video")
SOURCE_LINE = re.compile(r"^- (.+?) — (https?://\S+)$", re.MULTILINE)
ADD_CARD = {
    "name": "add_card",
    "description": (
        "Put one card on the report board the user sees on screen. kind text: title and "
        "text (one to three short sentences). kind number: value (short, like '≈20m' or "
        "'$499'), title, and text as a caption. kind bars: title and bars (up to 8 labels "
        "with numbers, same unit, unit in the title). kind list: title and points (up to 6 "
        "short ones). kind picture: title, page (the address of a source you read; its "
        "preview picture is shown) and text as a caption. kind video: title and page (a "
        "YouTube address from your results). say: one short spoken sentence for presenting "
        "this card out loud, in plain words. Give the board's title with the first card. "
        "Only facts you found."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": list(CARD_KINDS)},
            "title": {"type": "string"},
            "text": {"type": "string"},
            "value": {"type": "string"},
            "bars": {"type": "array", "items": {
                "type": "object", "required": ["label", "value"],
                "properties": {"label": {"type": "string"}, "value": {"type": "number"}}}},
            "points": {"type": "array", "items": {"type": "string"}},
            "page": {"type": "string"},
            "say": {"type": "string"},
            "board_title": {"type": "string"},
        },
        "required": ["kind", "title"],
    },
}


def make_card(args: dict) -> dict | str:
    """The card add_card asked for, or what is wrong with it. Picture and video cards still
    need their picture (the plugin fetches it)."""
    kind, title = args.get("kind"), str(args.get("title") or "").strip()
    if kind not in CARD_KINDS or not title:
        return f"A card needs a kind ({', '.join(CARD_KINDS)}) and a title."
    card = {"kind": kind, "title": title[:80], "text": str(args.get("text") or "").strip()[:400],
            "say": str(args.get("say") or "").strip()[:300]}
    if kind == "text" and not card["text"]:
        return "A text card needs text."
    if kind == "number":
        card["value"] = str(args.get("value") or "").strip()[:16]
        if not card["value"]:
            return "A number card needs a value."
    if kind == "bars":
        bars = [{"label": str(bar.get("label", ""))[:30], "value": bar.get("value")}
                for bar in args.get("bars") or [] if isinstance(bar, dict)]
        bars = [bar for bar in bars if isinstance(bar["value"], int | float)][:MAX_BARS]
        if len(bars) < 2:
            return "A bars card needs at least two bars with numbers."
        card["bars"] = bars
    if kind == "list":
        points = [str(point).strip()[:120] for point in args.get("points") or [] if str(point).strip()]
        if not points:
            return "A list card needs points."
        card["points"] = points[:MAX_POINTS]
    if kind in ("picture", "video"):
        card["page"] = str(args.get("page") or "").strip()
        if not card["page"].startswith("https://"):
            return f"A {kind} card needs page: an https address."
    return card


def spoken_card(card: dict) -> str:
    """What Jarvis says about a card: the worker's own sentence, or one made from the card."""
    if card.get("say"):
        return card["say"]
    if card["kind"] == "number":
        return f"{card['title']}: {card['value']}. {card['text']}".strip()
    if card["kind"] == "bars":
        top = sorted(card["bars"], key=lambda bar: -bar["value"])[:3]
        return f"{card['title']}: " + ", ".join(f"{bar['label']} {bar['value']:g}" for bar in top) + "."
    if card["kind"] == "list":
        return f"{card['title']}: " + ", ".join(card["points"][:3]) + "."
    return f"{card['title']}. {card['text']}".strip()
