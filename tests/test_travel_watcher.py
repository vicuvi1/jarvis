from datetime import datetime

from tests.test_first_plugins import INBOX, jarvis, watchers_with  # noqa: F401


def mail(email_id: str, sender: str, subject: str) -> str:
    return f"[id {email_id}]\nFrom: {sender}\nSubject: {subject}\nDate: x\nPreview: -"


def test_travel_news_needs_a_known_sender_domain_and_a_clear_status():
    from plugins.watchers.plugin import travel_news

    said = {
        ("DHL Express <noreply@dhl.com>", "Your parcel is out for delivery"):
            "Your package from DHL is out for delivery.",
        ("Amazon.de <shipment-tracking@amazon.de>", "Delivered: Your Amazon.de order #302"):
            "Your package from Amazon was delivered.",
        ("Sameday <notificari@sameday.ro>", "Your package arrives today"):
            "Your package from Sameday arrives today.",
        ("Wizz Air <noreply@notifications.wizzair.com>",
         "Online check-in is now open for your flight to Bucharest"):
            "Check-in is open for your flight to Bucharest.",
        ("Ryanair <itinerary@ryanair.com>", "Your boarding pass: flight to Rome"):
            "Your boarding pass for the flight to Rome has arrived.",
        ("Lufthansa <info@lufthansa.com>", "Flight LH1653 to Munich delayed"):
            "Your flight to Munich is delayed.",
        ("Booking.com <noreply@booking.com>", "Your booking is confirmed at Hotel Ambasador"):
            "Your booking with Booking.com is confirmed.",
        ("CFR <bilete@cfrcalatori.ro>", "Your e-ticket for the train to Brasov"):
            "Your train ticket to Brasov has arrived.",
    }
    for (sender, subject), news in said.items():
        assert travel_news(sender, subject) == news

    for sender, subject in [
        ("Wizz Air <deals@wizzair.com>", "Your flight to Paris from 19 euros!"),
        ("Ryanair <news@ryanair.com>", "Fly to Rome this winter"),
        ("Amazon <store-news@amazon.com>", "Get it delivered tomorrow with Prime"),
        ("DHL <fake@dhl-parcel-help.top>", "Your parcel is out for delivery"),
        ("DHL Express <ana@example.com>", "Your parcel is out for delivery"),
        ("Google Groups <x@groups.google.com>", "Delivered: weekly digest"),
        ("Ana Pop <ana@example.com>", "Check-in is open for my flight to Cluj"),
    ]:
        assert travel_news(sender, subject) is None, subject


async def test_travel_news_replaces_the_new_email_line_only_when_turned_on(jarvis):  # noqa: F811
    replies = {"google__gmail_search": mail("old", "a@example.com", "old")}
    plugin, _ = watchers_with(jarvis, replies)
    monday = datetime(2026, 12, 14, 12, 0)
    await plugin.check(monday)
    parcel = mail("p1", "DHL <noreply@dhl.com>", "Your parcel is out for delivery")
    replies["google__gmail_search"] = parcel + "\n\n" + INBOX
    plugin.checks = 0
    await plugin.check(monday)
    assert jarvis.announced == ["3 new emails, from DHL, Ana Pop and bank@example.com."]

    await jarvis.manager.update_setting("watchers", "travel", True)
    flight = mail("f1", "Wizz Air <noreply@wizzair.com>", "Check-in now open | Your flight to Bucharest")
    replies["google__gmail_search"] = flight + "\n\n" + mail("m3", "Ana <ana@example.com>", "Hi")
    plugin.checks = 0
    await plugin.check(monday)
    assert jarvis.announced[1:] == ["Check-in is open for your flight to Bucharest.",
                                    "New email from Ana: Hi."]

    await jarvis.manager.update_setting("watchers", "email", False)
    replies["google__gmail_search"] = (mail("p2", "<track@ups.com>", "Your UPS package was delivered")
                                       + "\n\n" + mail("m4", "Bob <bob@example.com>", "Lunch"))
    plugin.checks = 0
    await plugin.check(datetime(2026, 12, 14, 23, 0))
    assert len(jarvis.announced) == 3
    assert plugin.take_missed() == ["Your package from UPS was delivered."]
